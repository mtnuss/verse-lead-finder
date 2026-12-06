# Changelog

All notable changes to this project, in the order they happened. New entries are added as changes are made.

## 2026-12-05

- Repository published on GitHub (public): https://github.com/mtnuss/verse-lead-finder
- `README.md` added, written in the format of the author's thesis repository (cryogenic-composite-tank-thesis): project overview, repository structure, how to use, project background, license.
- NYC verification tests run (New York, NY, 10 mi radius):
  - Home health search returned **30 fresh leads** (0 already known, 0 blocked); output `.txt` and `.csv` files added to the repository.
  - Wound care search returned an empty report. An independent check with a wider net than the tool (buildings and areas as well as points, specialty tags as well as names) confirmed OpenStreetMap has no wound-care places mapped in that area — a data coverage gap, not a code fault.
- `README.md` updated with the NYC test results and the new output files in the structure tree.
- This changelog started, so changes from here on are documented as they happen.

## 2026-11-29 – 2026-11-30

- `lead_finder.py` built: a from-scratch recreation of the 2026 Verse Medical tool. OpenStreetMap (Nominatim geocoding, Overpass place search) instead of Google scraping, local keyword classification, pandas dedupe against `existing_leads.csv` and `blocklist.txt`, `.txt` + `.csv` output.
- `DESCRIPTION.md` written: the original tool as recalled, the recreation's design decisions, and the first test results.
- First test runs: wound care near Charlotte, NC (15 mi) and home health near Greenville, SC (25 mi) both returned zero fresh leads from large raw candidate sets (241 and 354 healthcare nodes) — OpenStreetMap coverage of these business types in the US Southeast is thin. Dedupe and blocklist mechanics verified separately with a labelled synthetic test.
