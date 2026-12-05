# Verse Lead Finder — Recreation: Description for Review

*Hi — this document accompanies `lead_finder.py`. It was written so it can be
pasted directly to a reviewer (Google Antigravity). It describes the original
tool, what this recreation does and why it was built the way it was, how to
run it, what the test runs actually returned, and specific questions for the
reviewer at the end.*

---

## 1. The original tool (Verse Medical, 2026)

Matthew Nuss built the original while working as an SDR & Solutions Associate
at Verse Medical. Its purpose was finding **fresh sales leads** — clinics
**not already in Verse's Salesforce**, which already held a lot of leads.

From Matthew's own recollection (November 2026, some months after the fact):

- **Targets — only two clinic types**, the ones Verse focused on:
  1. **Skilled home health agencies** that send nurses to patients' homes for
     nursing care such as wound treatment (search keywords: *skilled nursing,
     home health, wound care*).
  2. **Wound care clinics**.
- **Method:** internet search by keyword — think Google searches for clinics
  of a type in a specific town/city within a chosen radius. Agency size was
  irrelevant; freshness was the point.
- **Interactive:** the script was launched manually from the command line and
  **asked questions at run time** — which clinic type, what town/city, what
  radius — then searched.
- **Output:** a readable **.txt file**, one lead per block: **name, clinic
  type, location, phone number, website**.
- **Salesforce:** Matthew's resume credits the tool with "Salesforce
  integration," and that claim is accurate — Salesforce *was* integrated
  somehow. The exact mechanism is **not recalled** after time away. His firm
  memories are: the tool **never wrote into Salesforce**, results were
  exported as .txt, and dedupe was about finding leads not already held. The
  integration was therefore most plausibly **read-side** (pulling or checking
  the existing-lead list for dedupe). It is described that way throughout —
  the original should **not** be described as having no Salesforce
  connection.
- **Blocklist:** certain agencies were not allowed. The only name Matthew
  remembers is **Pruitt Health at Home**.
- **Stack:** Python with **pandas** (the library he remembers). An LLM API
  (ChatGPT or Groq) *may* have been involved somewhere — not recalled. The
  hard constraint was that everything be **free**. Authentication was never
  built.

## 2. What this recreation does

`lead_finder.py` reproduces that behaviour end to end:

1. Asks the same three questions interactively (clinic type → town/city →
   radius in miles).
2. Geocodes the town/city with **Nominatim** (OpenStreetMap), free, no key.
3. Searches for candidate places within the radius via the **Overpass API**
   (OpenStreetMap), free, no key, and classifies them locally into the two
   clinic types (keyword match on the name; a `healthcare=home_health` tag
   also implies type 1).
4. Removes duplicates within the results, removes anything already in
   `existing_leads.csv` (the stand-in for the Salesforce read — see §4), and
   removes anything on `blocklist.txt`.
5. Writes the survivors to a readable **.txt** in the original's format
   (name, clinic type, location, phone, website; missing values print as
   "Not listed"), plus a bonus **.csv** of the same leads.
6. On first run it creates a small sample `existing_leads.csv` and
   `blocklist.txt` (seeded with Pruitt Health at Home) so it works out of
   the box.

## 3. Architecture and design decisions

**Single file, provider boundary.** Everything lives in `lead_finder.py`.
All place search goes through one function, `search_places()`; today's
backing implementation is `search_places_osm()`. Swapping in Google Places
or Serper later means writing one function with the same signature and
returning the same dict shape — the rest of the program doesn't change.

**No direct Google scraping.** The original effectively searched Google, but
scraping Google results is brittle and against its terms, so the recreation
uses OpenStreetMap's free, keyless APIs instead. This is the biggest
fidelity-vs-robustness trade-off in the project, made deliberately.

**Tag-first retrieval, local classification.** The first implementation
asked Overpass to regex-scan place names (`nwr["name"~"wound",i]`) across
the search radius. On the public Overpass instances those queries **timed
out server-side, repeatedly** (runtime-error remarks, 502 "at capacity"
responses). The shipped design instead asks Overpass only for *candidate*
healthcare places using indexed tag selectors (`amenity=clinic`,
`amenity=doctors`, any `healthcare` tag, `office=healthcare`,
`amenity=social_facility`, nodes only) and does the keyword classification
in Python. That query shape completes reliably (~350 candidates for a
25-mile radius around Greenville, SC). Retries with backoff across two
Overpass endpoints are built in, because the public instances still
intermittently reject requests under load — their own error pages recommend
exponential backoff.

**Deterministic core — no LLM required.** Whether or not the original used
ChatGPT/Groq somewhere, this recreation runs fully deterministically.
`llm_cleanup_hook()` is a clearly marked, disabled-by-default no-op stub
showing where an optional LLM cleanup pass (e.g. Groq's free tier) would
slot in. No API key is needed to run anything.

**No fake auth.** `login_gate()` is a commented stub that always returns
True. Rationale: there is nothing to log in *to* — the tool reads public map
data and writes local files — so inventing a username/password prompt would
be security theatre. The stub documents where a real credential check
(env vars / OAuth, never hard-coded) would go if the tool ever wrote into a
CRM.

**pandas** does the table work (dedupe frames, CSV in/out), as in the
original.

## 4. Dedupe and blocklist mechanics

- **Existing leads** are loaded by `load_existing_leads()` from
  `existing_leads.csv` — the explicit stand-in for the original's Salesforce
  read integration. `fetch_existing_leads_from_salesforce()` is a stub at
  the same boundary documenting exactly how the real read would plug in
  (OAuth connected app, SOQL `SELECT Name, Phone, City, State FROM Lead …`,
  same output columns). It is **not called by default** and contains no
  credentials. Swapping the CSV for the live read changes nothing
  downstream.
- **Matching:** names are normalised (lowercased, accents/punctuation
  stripped, `Inc`/`LLC`/`Corp`-style suffixes removed); phones are reduced
  to their last 10 digits. A candidate counts as already-known if its
  normalised name matches **or** its phone matches. Exact duplicates inside
  one result set are dropped first.
- **Blocklist:** `blocklist.txt`, one agency per line, editable. A candidate
  is blocked if a blocked normalised name appears anywhere in its normalised
  name. Seeded with **Pruitt Health at Home**, the one agency Matthew
  remembers being disallowed.

## 5. How to run it

```bash
# One-time setup (venv already created at this path):
~/workspace/tools/leadfinder-venv/bin/python -m pip install pandas requests
# (In this workspace the venv already exists: ~/workspace/tools/leadfinder-venv)

# Run:
cd verse-lead-finder/
~/workspace/tools/leadfinder-venv/bin/python lead_finder.py
```

Then answer the prompts, e.g.:

```
What kind of clinic are you looking for?
  1. Skilled home health agency (nurses visit patients at home)
  2. Wound care clinic
Enter 1 or 2: 1
What town or city? (e.g. Charlotte, NC): Greenville, SC
Search radius in miles (e.g. 25): 25
```

Outputs land in the same folder as `leads_<type>_<place>_<date>.txt` and
`.csv`. Expect a run to take one to three minutes: the shared Overpass
service is slow and the tool retries politely rather than hammering it.

## 6. Test runs — what actually happened (honest results)

All runs below were executed for real on 2026-11-30 with the shipped code.

**Live run A — wound care clinics, Charlotte, NC, 15-mile radius**
→ **0 fresh leads** (`sample_output_wound_care.txt`).

**Live run B — skilled home health agencies, Greenville, SC, 25-mile radius**
→ **0 fresh leads** (`sample_output_home_health.txt`). A 15-mile Greenville
run and a 25-mile Charlotte attempt during development behaved the same way.

**This was verified not to be a code bug.** Ground-truth checks pulled the
raw candidate sets the classifier sees: 241 healthcare-tagged nodes within
15 miles of Charlotte and 354 within 25 miles of Greenville, with plausible
names (urgent cares, dentists, pharmacies, Prisma Health facilities).
**Zero** of those candidates' names matched the wound-care or home-health
keywords, and none carried a `healthcare=home_health` tag. A Nominatim
free-text search for "home health agency in Greenville, SC" and "wound care
clinic in Charlotte, NC" also returned nothing.

**The honest limitation:** OpenStreetMap's coverage of *these two specific
business types* in the Southeast is very thin at node level. The agencies
and clinics exist in the real world, but in OSM they tend to be mapped as
building outlines (ways), as part of a parent hospital feature, with
non-standard tags, or not at all. A Google Places-backed provider (the
documented swap-in) would very likely return substantially more. Secondary
limitation: even where OSM does have a business, phone/website tags are
often missing — the tool prints "Not listed" rather than inventing data.

**Overpass reliability:** during development the public instances repeatedly
returned 502 "at capacity" responses and read timeouts, and name-regex
queries timed out server-side even at 50–90 seconds. The shipped
tag-retrieval design plus retry/backoff got every final test run through,
but run times vary from ~45 seconds to ~3 minutes depending on server load.

**Dedupe/blocklist logic test (synthetic, clearly labelled):** because the
live runs surfaced no candidates, the filter was additionally exercised
directly with a synthetic 4-row input: an exact-name match against the
sample `existing_leads.csv` (Enhabit Home Health), a blocklisted agency
(Pruitt Health at Home), one genuinely fresh lead, and an exact duplicate
of that fresh lead. Result: **1 known removed, 1 blocked removed, 1
in-set duplicate dropped, 1 fresh survivor** — exactly as designed. This
test validates the mechanics only; it is not a live search result.

## 7. Known limitations (summary)

- OSM coverage for home health agencies and wound care clinics is sparse
  (see §6) — the likeliest fix is a Google Places / Serper provider behind
  the existing boundary.
- Node-only retrieval: places mapped solely as building ways are missed.
- Phone/website fields depend entirely on OSM tags; expect "Not listed".
- No Salesforce connection is live — the CSV stand-in + stub mark the seam.
- No LLM pass and no auth, both deliberately stubbed (see §3).

## 8. Questions for the reviewer

1. **Code quality:** Is the single-file structure with a provider boundary
   the right call for a tool this size, or would you split it (providers /
   filters / IO) now rather than later?
2. **Classification:** Local keyword matching on names is simple and
   predictable, but it misses agencies whose names contain no keyword (e.g.
   "Maxim Healthcare"). Is name-keyword + implied-tag the right rule, or
   would you classify differently given the original's keyword-search
   design?
3. **Dedupe matching:** Name-OR-phone matching with aggressive name
   normalisation — where are the false-positive/false-negative risks?
   Should city/state factor into the match?
4. **Overpass strategy:** Tag-first candidate retrieval was chosen after
   regex queries timed out. Is there a better Overpass formulation (or a
   different free source) you'd use for these business types?
5. **Edge cases:** What breaks first — places with no name, Nominatim
   returning a same-named town in the wrong state, radius near a state
   line, Overpass returning partial data with a remark mid-stream?
6. **The stubs:** Are the Salesforce-read stub and the LLM hook stub placed
   at the right seams, and is the reasoning in their docstrings sound?
7. **What would you do differently overall**, knowing the original was a
   one-person sales-side tool built for speed, not a platform?
