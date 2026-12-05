#!/usr/bin/env python3
"""
Verse Medical — Fresh Lead Finder (recreation)
================================================

A faithful recreation of the lead-generation tool Matthew Nuss built at
Verse Medical in 2026.

WHAT IT DOES
------------
Verse's Salesforce already held a lot of leads, so the valuable work was
finding FRESH ones. This tool searches the internet for clinics of a chosen
type near a chosen town/city, within a chosen radius, removes anything
already known (dedupe) and anything on a blocklist, and writes the survivors
to a readable .txt file — one lead per block: name, clinic type, location,
phone number, website.

Only two clinic types are targeted, the two Verse focused on:
  1. Skilled home health agencies — agencies that send nurses to patients'
     homes for nursing care such as wound treatment.
     (keywords: skilled nursing, home health, wound care)
  2. Wound care clinics.

Salesforce WAS integrated into the original somehow — Matthew's resume
claim of "Salesforce integration" is accurate — but it was a read-side
integration: the tool never WROTE into Salesforce (Verse's Salesforce was
unrefined); it exported a .txt file, and Salesforce's role was the dedupe
check — finding leads not already held. Matthew can't recall the exact
mechanism after time away. In this recreation, ``existing_leads.csv`` is
the explicit stand-in for that Salesforce read/dedupe integration, and
``fetch_existing_leads_from_salesforce`` (below) marks exactly where a
real Salesforce REST/SOQL read would plug in.

DATA SOURCES (free, no API key)
-------------------------------
The original searched Google. Scraping Google directly is brittle and
against its terms, so this recreation uses free, keyless sources behind a
small "provider" boundary (see ``search_places``):

  * Nominatim (OpenStreetMap) — geocodes the town/city to lat/lon.
  * Overpass API (OpenStreetMap) — finds places within the radius.
    Implementation detail: Overpass is asked for *candidate* healthcare
    places by tag (clinics, doctors, anything with a healthcare tag), and
    the clinic-type keyword matching happens locally. Asking Overpass to
    regex-scan every name in a wide radius times out on the public
    instances; tag queries use its index and complete.

To use Google Places / Serper later, implement one function with the same
signature as ``search_places_osm`` and point ``search_places`` at it.

No LLM is required to run this. An optional, disabled-by-default hook for an
LLM cleanup pass (e.g. Groq's free tier) is stubbed at ``llm_cleanup_hook``.

Run it:
    python lead_finder.py
It asks three questions (clinic type, town/city, radius) and does the rest.
"""

from __future__ import annotations

import re
import sys
import time
import unicodedata
from datetime import date
from pathlib import Path

import pandas as pd
import requests

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

HERE = Path(__file__).resolve().parent
EXISTING_LEADS_CSV = HERE / "existing_leads.csv"
BLOCKLIST_TXT = HERE / "blocklist.txt"

USER_AGENT = "VerseLeadFinder/1.0 (portfolio recreation; contact: local user)"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
REQUEST_TIMEOUT = 30          # seconds, per HTTP request
OVERPASS_TIMEOUT = 75         # seconds per attempt; retries use backoff
API_DELAY = 1.0               # seconds between calls — be a polite client
METERS_PER_MILE = 1609.34

# The two clinic types Verse targeted. ``name_patterns`` are case-insensitive
# regular expressions matched locally against candidate place names;
# ``implied_tags`` are OSM tag values that mark the type even when the name
# doesn't contain a keyword.
CLINIC_TYPES = {
    "1": {
        "label": "Skilled Home Health Agency",
        "plural": "Skilled Home Health Agencies",
        "short": "home_health",
        "name_patterns": [r"home\s*health", r"skilled\s*nursing", r"home\s*care"],
        "implied_tags": {"healthcare": {"home_health"}},
    },
    "2": {
        "label": "Wound Care Clinic",
        "plural": "Wound Care Clinics",
        "short": "wound_care",
        "name_patterns": [r"wound"],
        "implied_tags": {},
    },
}

# Candidate retrieval: Overpass tag selectors for healthcare-ish places.
# Deliberately node-only — in OSM, clinics and agencies are overwhelmingly
# mapped as nodes, and node queries are far cheaper than node+way scans.
CANDIDATE_SELECTORS = [
    '["amenity"="clinic"]',
    '["amenity"="doctors"]',
    '["healthcare"]',
    '["office"="healthcare"]',
    '["amenity"="social_facility"]',
]

# Sample stand-ins, written on first run if the real files are missing so the
# tool works out of the box. In real use, existing_leads.csv is what the
# Salesforce read integration (see fetch_existing_leads_from_salesforce)
# would return, and blocklist.txt is the team's do-not-contact list.
SAMPLE_EXISTING_LEADS = [
    {"name": "Amedisys Home Health", "phone": "", "city": "Charlotte", "state": "NC"},
    {"name": "Enhabit Home Health", "phone": "", "city": "Greenville", "state": "SC"},
    {"name": "Bayada Home Health Care", "phone": "", "city": "Charlotte", "state": "NC"},
    {"name": "CenterWell Home Health", "phone": "", "city": "Greenville", "state": "SC"},
]
SAMPLE_BLOCKLIST = ["Pruitt Health at Home"]


# --------------------------------------------------------------------------
# Auth stub
# --------------------------------------------------------------------------

def login_gate() -> bool:
    """Placeholder for the username/password gate the original never built.

    Deliberately NOT implemented: there is nothing to log in *to*. The tool
    reads only public map data and writes local files, so inventing a login
    would be fake security theatre. If this ever writes into a real CRM,
    this is where a proper credential check (env vars / OAuth, never a
    hard-coded password) would go, and ``main`` would call it first.

    Returns True so the tool runs.
    """
    return True


# --------------------------------------------------------------------------
# First-run setup: sample dedupe / blocklist files
# --------------------------------------------------------------------------

def ensure_support_files() -> None:
    """Create sample existing_leads.csv and blocklist.txt if missing."""
    if not EXISTING_LEADS_CSV.exists():
        pd.DataFrame(SAMPLE_EXISTING_LEADS).to_csv(EXISTING_LEADS_CSV, index=False)
        print(f"(Created sample {EXISTING_LEADS_CSV.name} — this file stands in "
              "for the Salesforce read integration; replace it with real "
              "Salesforce-held leads when you have them.)")
    if not BLOCKLIST_TXT.exists():
        BLOCKLIST_TXT.write_text(
            "# Do-not-contact agencies, one per line. Lines starting with # are ignored.\n"
            + "\n".join(SAMPLE_BLOCKLIST) + "\n",
            encoding="utf-8",
        )
        print(f"(Created sample {BLOCKLIST_TXT.name} — edit it to add blocked agencies.)")


# --------------------------------------------------------------------------
# Normalisation helpers (shared by dedupe and blocklist matching)
# --------------------------------------------------------------------------

def normalize_name(name: str) -> str:
    """Lowercase, strip accents/punctuation and common company suffixes."""
    if not isinstance(name, str):
        return ""
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = name.lower()
    name = re.sub(r"[^a-z0-9 ]", " ", name)
    name = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|company|the)\b", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def normalize_phone(phone: str) -> str:
    """Reduce a phone number to its last 10 digits (US), or '' if unusable."""
    if not isinstance(phone, str):
        return ""
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) == 10 else ""


# --------------------------------------------------------------------------
# Geocoding (Nominatim)
# --------------------------------------------------------------------------

def geocode_place(place: str) -> tuple[float, float, str] | None:
    """Return (lat, lon, display_name) for a town/city, or None if not found."""
    try:
        resp = requests.get(
            NOMINATIM_URL,
            params={"q": place, "format": "json", "limit": 1, "countrycodes": "us"},
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        results = resp.json()
    except requests.RequestException as exc:
        print(f"Sorry — the geocoding service couldn't be reached ({exc}). "
              "Check your connection and try again.")
        return None
    if not results:
        return None
    top = results[0]
    return float(top["lat"]), float(top["lon"]), top.get("display_name", place)


# --------------------------------------------------------------------------
# Place search — the provider boundary
# --------------------------------------------------------------------------

def search_places(lat: float, lon: float, radius_m: int, clinic_type: dict) -> list[dict]:
    """Find candidate places for a clinic type around a point.

    This is the provider boundary: today it is backed by OpenStreetMap via
    ``search_places_osm``. To switch to Google Places or Serper, write a
    function with this same signature returning the same dict shape
    (keys: name, phone, website, address) and call it here instead.
    """
    return search_places_osm(lat, lon, radius_m, clinic_type)


def _overpass_query(lat: float, lon: float, radius_m: int) -> str:
    """Build the Overpass QL query: candidate healthcare places by tag.

    Keyword/type matching is NOT done here — regex name scans across a wide
    radius time out on the public Overpass instances. Tag selectors use the
    index and finish; classification happens locally in ``_matches_type``.
    """
    around = f"(around:{radius_m},{lat},{lon})"
    clauses = "\n  ".join(f"node{sel}{around};" for sel in CANDIDATE_SELECTORS)
    return f"[out:json][timeout:55];\n(\n  {clauses}\n);\nout tags;"


def _matches_type(tags: dict, clinic_type: dict) -> bool:
    """Local classification: does this candidate belong to the clinic type?

    True when the place name matches one of the type's keyword patterns, or
    when a tag value implies the type (e.g. healthcare=home_health).
    """
    name = tags.get("name", "")
    if any(re.search(p, name, re.IGNORECASE) for p in clinic_type["name_patterns"]):
        return True
    for key, values in clinic_type["implied_tags"].items():
        if tags.get(key, "").lower() in values:
            return True
    return False


def _element_to_lead(el: dict, clinic_label: str) -> dict | None:
    """Convert one Overpass element to a lead dict, or None if it has no name."""
    tags = el.get("tags", {})
    name = tags.get("name", "").strip()
    if not name:
        return None
    phone = tags.get("contact:phone") or tags.get("phone") or ""
    website = tags.get("contact:website") or tags.get("website") or ""
    address_parts = [
        " ".join(p for p in [tags.get("addr:housenumber", ""), tags.get("addr:street", "")] if p).strip(),
        tags.get("addr:city", ""),
        " ".join(p for p in [tags.get("addr:state", ""), tags.get("addr:postcode", "")] if p).strip(),
    ]
    address = ", ".join(p for p in address_parts if p)
    return {
        "name": name,
        "clinic_type": clinic_label,
        "location": address if address else "Not listed",
        "phone": phone.strip() if phone else "Not listed",
        "website": website.strip() if website else "Not listed",
    }


def search_places_osm(lat: float, lon: float, radius_m: int, clinic_type: dict) -> list[dict]:
    """Query Overpass for candidates, retrying with backoff, then classify.

    The public Overpass instances are shared and sometimes return 429/502
    "at capacity" responses or time out under load, so a failed attempt is
    retried on the next endpoint after a short wait (the servers' own error
    pages recommend exponential backoff). A response only counts as success
    when it parses as JSON and carries no Overpass runtime-error remark.
    """
    query = _overpass_query(lat, lon, radius_m)
    backoff = [5, 15]  # seconds to wait before the 2nd and 3rd attempts
    last_error: Exception | str | None = None
    for attempt in range(3):
        url = OVERPASS_URLS[attempt % len(OVERPASS_URLS)]
        try:
            resp = requests.post(
                url,
                data={"data": query},
                headers={"User-Agent": USER_AGENT},
                timeout=OVERPASS_TIMEOUT,
            )
            resp.raise_for_status()
            data = resp.json()  # error pages are XML/text -> this raises
            if data.get("remark"):
                raise ValueError(f"Overpass reported: {data['remark']}")
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(backoff[attempt])
            continue
        leads = []
        for el in data.get("elements", []):
            tags = el.get("tags", {})
            if not _matches_type(tags, clinic_type):
                continue
            lead = _element_to_lead(el, clinic_type["label"])
            if lead:
                leads.append(lead)
        return leads
    print(f"Sorry — the map search service didn't respond ({last_error}). "
          "It may be busy; try again in a minute or with a smaller radius.")
    return []


# --------------------------------------------------------------------------
# Optional LLM cleanup hook (disabled by default — no key needed to run)
# --------------------------------------------------------------------------

def llm_cleanup_hook(df: pd.DataFrame) -> pd.DataFrame:
    """OPTIONAL: tidy names/classifications with an LLM (e.g. Groq free tier).

    The original tool may have used ChatGPT or Groq somewhere in the pipeline;
    Matthew's hard constraint was that it be FREE. This recreation runs fully
    deterministically without any LLM. To enable a cleanup pass later:
    read an API key from an environment variable, batch the names, and ask
    the model to standardise them — never send anything but public business
    names. Until then this is an intentional no-op.
    """
    return df


# --------------------------------------------------------------------------
# Salesforce read integration (the original's dedupe source)
# --------------------------------------------------------------------------

def fetch_existing_leads_from_salesforce() -> pd.DataFrame | None:
    """STUB — where the original's Salesforce integration would plug in.

    Matthew's resume credits the original tool with "Salesforce integration",
    and his firm memories pin down its shape: no WRITES into Salesforce ever
    happened, results were exported as .txt, and Salesforce's role was the
    dedupe check — knowing which leads were already held so the tool could
    surface only fresh ones. The exact mechanism isn't recalled, but the
    natural implementation is a read like this one:

        1. Authenticate to the Salesforce REST API (OAuth 2.0 connected app;
           credentials from environment variables — never hard-coded).
        2. SOQL query, e.g.:
               SELECT Name, Phone, City, State
               FROM Lead
               WHERE IsConverted = false
           (and/or the equivalent Account query).
        3. Return the rows as a DataFrame with columns name/phone/city/state.

    This stub is intentionally NOT called by default and holds no
    credentials. Until it's wired up, ``load_existing_leads`` reads
    ``existing_leads.csv`` — an exported snapshot with the same columns —
    which is the stand-in for this integration throughout the tool.
    """
    raise NotImplementedError(
        "Salesforce read not wired up — existing_leads.csv is the stand-in. "
        "See this function's docstring for how the real read would work."
    )


def load_existing_leads() -> pd.DataFrame:
    """Load the already-known leads used for dedupe.

    Today: from ``existing_leads.csv`` (the stand-in snapshot). With a real
    Salesforce connection, this would call
    ``fetch_existing_leads_from_salesforce()`` instead and return its
    DataFrame — nothing downstream would need to change.
    """
    if not EXISTING_LEADS_CSV.exists():
        return pd.DataFrame(columns=["name", "phone", "city", "state"])
    return pd.read_csv(EXISTING_LEADS_CSV, dtype=str).fillna("")


# --------------------------------------------------------------------------
# Dedupe + blocklist
# --------------------------------------------------------------------------

def load_blocklist() -> list[str]:
    """Read blocklist.txt into a list of normalised names."""
    if not BLOCKLIST_TXT.exists():
        return []
    names = []
    for line in BLOCKLIST_TXT.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            names.append(normalize_name(line))
    return names


def filter_fresh_leads(df: pd.DataFrame) -> tuple[pd.DataFrame, int, int]:
    """Remove duplicates (within results), already-known leads, and blocked ones.

    Returns (fresh_df, n_known_removed, n_blocked_removed).
    Matching rule vs. existing leads: same normalised name OR same phone.
    Blocklist rule: a blocked normalised name appearing anywhere in the
    lead's normalised name counts as a match.
    """
    if df.empty:
        return df, 0, 0

    df = df.copy()
    df["_norm_name"] = df["name"].map(normalize_name)
    df["_norm_phone"] = df["phone"].map(normalize_phone)

    # Duplicates inside the result set itself (same place listed twice in OSM).
    df = df.drop_duplicates(subset=["_norm_name", "_norm_phone"]).reset_index(drop=True)

    # Already-known leads (sourced from the Salesforce read integration —
    # today, its existing_leads.csv stand-in; see load_existing_leads).
    n_known = 0
    existing = load_existing_leads()
    if not existing.empty:
        known_names = set(existing["name"].map(normalize_name)) if "name" in existing else set()
        known_phones = (
            {p for p in existing["phone"].map(normalize_phone) if p}
            if "phone" in existing else set()
        )
        is_known = df["_norm_name"].isin(known_names) | (
            (df["_norm_phone"] != "") & df["_norm_phone"].isin(known_phones)
        )
        n_known = int(is_known.sum())
        df = df[~is_known]

    # Blocklist.
    blocked = load_blocklist()
    n_blocked = 0
    if blocked and not df.empty:
        is_blocked = df["_norm_name"].map(
            lambda n: any(b and b in n for b in blocked)
        )
        n_blocked = int(is_blocked.sum())
        df = df[~is_blocked]

    return df.drop(columns=["_norm_name", "_norm_phone"]).reset_index(drop=True), n_known, n_blocked


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

def write_outputs(df: pd.DataFrame, clinic_type: dict, place_label: str,
                  radius_miles: float, n_known: int, n_blocked: int) -> tuple[Path, Path]:
    """Write the primary readable .txt (the original's format) plus a bonus .csv."""
    stamp = date.today().isoformat()
    safe_place = re.sub(r"[^A-Za-z0-9]+", "_", place_label).strip("_")[:40] or "search"
    base = HERE / f"leads_{clinic_type['short']}_{safe_place}_{stamp}"
    txt_path, csv_path = base.with_suffix(".txt"), base.with_suffix(".csv")

    lines = [
        "=" * 64,
        "VERSE MEDICAL — FRESH LEAD FINDER",
        f"Search: {clinic_type['plural']} near {place_label} "
        f"({radius_miles:g} mile radius)",
        f"Date: {stamp}",
        f"Fresh leads: {len(df)} "
        f"(removed {n_known} already known, {n_blocked} blocked)",
        "=" * 64,
        "",
    ]
    if df.empty:
        lines.append("No fresh leads found for this search.")
        lines.append("Try a larger radius, or check whether the area is already")
        lines.append("fully covered by your existing leads.")
    for i, row in df.iterrows():
        lines += [
            f"{i + 1}. Name: {row['name']}",
            f"   Clinic Type: {row['clinic_type']}",
            f"   Location: {row['location']}",
            f"   Phone: {row['phone']}",
            f"   Website: {row['website']}",
            "",
            "-" * 64,
            "",
        ]
    txt_path.write_text("\n".join(lines), encoding="utf-8")
    df.to_csv(csv_path, index=False)
    return txt_path, csv_path


# --------------------------------------------------------------------------
# Interactive prompts
# --------------------------------------------------------------------------

def ask_clinic_type() -> dict:
    print("\nWhat kind of clinic are you looking for?")
    print("  1. Skilled home health agency (nurses visit patients at home)")
    print("  2. Wound care clinic")
    while True:
        choice = input("Enter 1 or 2: ").strip()
        if choice in CLINIC_TYPES:
            return CLINIC_TYPES[choice]
        print("Please enter 1 or 2.")


def ask_place() -> str:
    while True:
        place = input("\nWhat town or city? (e.g. Charlotte, NC): ").strip()
        if place:
            return place
        print("Please enter a town or city.")


def ask_radius() -> float:
    while True:
        raw = input("\nSearch radius in miles (e.g. 25): ").strip()
        try:
            radius = float(raw)
            if 0 < radius <= 100:
                return radius
            print("Please pick a radius between 1 and 100 miles.")
        except ValueError:
            print("Please enter a number, like 25.")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main() -> int:
    if not login_gate():  # stub — always True today; see login_gate()
        print("Login failed.")
        return 1

    print("=" * 64)
    print("VERSE MEDICAL — FRESH LEAD FINDER")
    print("Find clinics that are NOT already in your lead list.")
    print("=" * 64)

    ensure_support_files()

    clinic_type = ask_clinic_type()
    place = ask_place()
    radius_miles = ask_radius()
    radius_m = int(radius_miles * METERS_PER_MILE)

    print(f"\nLooking up {place}…")
    geo = geocode_place(place)
    if geo is None:
        print(f"Sorry — I couldn't find a US place called '{place}'. "
              "Try adding the state, e.g. 'Greenville, SC'.")
        return 1
    lat, lon, display_name = geo
    print(f"Found: {display_name}")

    time.sleep(API_DELAY)  # polite pause between services
    print(f"Searching for {clinic_type['plural']} within {radius_miles:g} miles… "
          "(the shared map service can take a minute or two)")
    raw_leads = search_places(lat, lon, radius_m, clinic_type)
    if not raw_leads:
        print("No matching places came back from the map search for that area.")
        # Still write an (empty) report so the search is on record.
        empty = pd.DataFrame(columns=["name", "clinic_type", "location", "phone", "website"])
        txt_path, _ = write_outputs(empty, clinic_type, place, radius_miles, 0, 0)
        print(f"Empty report saved to: {txt_path.name}")
        return 0

    df = pd.DataFrame(raw_leads)
    df = llm_cleanup_hook(df)  # no-op unless an LLM pass is wired in later
    fresh, n_known, n_blocked = filter_fresh_leads(df)

    txt_path, csv_path = write_outputs(fresh, clinic_type, place, radius_miles,
                                       n_known, n_blocked)
    print(f"\nDone. {len(raw_leads)} place(s) found, "
          f"{n_known} already known, {n_blocked} blocked.")
    print(f"Fresh leads written to: {txt_path.name}")
    print(f"Same leads as a spreadsheet: {csv_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
