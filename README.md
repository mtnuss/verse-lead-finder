# Verse Lead Finder

This repository contains a Python tool I originally built while working as a Sales Development Representative & Solutions Associate at Verse Medical in 2026. Its purpose was finding fresh sales leads — skilled home health agencies and wound care clinics in a chosen town or city that were not already in our Salesforce — and exporting them as a clean, readable list instead of hours of manual prospect research, cutting that research time by roughly 70%.

The code here is a from-scratch recreation of that tool, rebuilt in November 2026 from my own notes and recollection. The original searched Google by keyword; this version uses OpenStreetMap (Nominatim for geocoding, the Overpass API for place search) because it is free, needs no API key, and does not scrape search results. The behavior is the same end to end: the script asks which clinic type, which town or city, and what radius, then searches, removes duplicates, removes anything already on the existing-leads list or the blocklist, and writes the surviving leads to a text file. The "existing leads" list stands in for the original's Salesforce connection, which was used to check which leads we already held (the tool never wrote into Salesforce). `DESCRIPTION.md` holds the full design notes, including how each piece of the original was reconstructed and what the test runs actually returned.

## Repository Structure

```plaintext
verse-lead-finder/
├── lead_finder.py                              # The tool itself — single file, run from the command line
├── DESCRIPTION.md                              # Full design notes: original tool, recreation choices, test results
├── blocklist.txt                               # Agencies to always exclude (one name per line)
├── existing_leads.csv                          # Stand-in for the Salesforce existing-lead list used for dedupe
├── sample_output_wound_care.txt                # Sample output format — wound care search
├── sample_output_home_health.txt               # Sample output format — home health search
├── leads_wound_care_Charlotte_NC_2026-11-30.txt    # Test run output (see Project Background)
├── leads_wound_care_Charlotte_NC_2026-11-30.csv    # Same run, CSV version
├── leads_home_health_Greenville_SC_2026-11-30.txt # Test run output (see Project Background)
├── leads_home_health_Greenville_SC_2026-11-30.csv # Same run, CSV version
└── README.md                                   # Main project overview
```

## How to Use

- **Software Requirements:**
  Python 3 with two libraries — **pandas** (dedupe and output handling) and **requests** (API calls). No API keys and no accounts: Nominatim and Overpass are free.
  - Install the libraries with `pip install pandas requests`
  - Run the tool with `python lead_finder.py` and answer the three prompts (clinic type, town/city, radius in miles)

- **Output:**
  Each run writes a `.txt` file (the primary output, matching the original: one lead per block with name, clinic type, location, phone, and website — "Not listed" where a field is missing) plus a bonus `.csv` of the same leads. Files are named for the search, e.g. `leads_wound_care_Charlotte_NC_2026-11-30.txt`.

- **The two list files:**
  `existing_leads.csv` is checked before results are written — anything already on it is removed, which is how the original stayed fresh against Salesforce. `blocklist.txt` holds agencies that must never appear (seeded with Pruitt Health at Home, the one exclusion I remember from the original). Both are plain text and meant to be edited by hand.

## Project Background

The recreation was built in three deliberate steps, each mirroring a decision in the original:

- **Search provider:** The original searched Google by keyword, but scraping Google is brittle and against its terms, so the recreation puts place search behind a provider boundary and uses OpenStreetMap. Nominatim turns the town/city into coordinates; Overpass returns candidate healthcare places within the radius; results are then classified locally into the two clinic types by keyword, so no LLM is required (an optional cleanup hook is stubbed in the code, disabled by default).
- **Dedupe:** Candidates are deduplicated against each other and against `existing_leads.csv` using pandas, matching on normalized name and phone number. This file is the stand-in for the original's read-side Salesforce integration; a marked stub in the code shows where a live Salesforce pull would slot in.
- **Output:** The `.txt` export is the deliverable, formatted the way I actually used it — readable at a glance, one lead per block, ready to work from.

One honest limitation, verified in testing: OpenStreetMap's coverage of these two business types in the US Southeast is thin. Test runs for wound care near Charlotte, NC (15 mi) and home health near Greenville, SC (25 mi) started from large raw candidate sets (241 and 354 healthcare nodes) but returned zero fresh leads after classification and dedupe, because so few of the mapped places are these clinic types. The dedupe and blocklist mechanics were proven separately with a labelled synthetic test (known lead removed, blocked agency removed, in-set duplicate dropped, one survivor kept). Against a data source with denser coverage of these businesses, the same pipeline produces the lead lists the original did.

## License

You may reuse or reference this work for educational and non-commercial purposes. If you use this code in your own work, please credit the original author.

---

Feel free to reach out via [LinkedIn](https://www.linkedin.com/in/matthewtnuss/) or [email](mailto:matthewtnuss@outlook.com)
