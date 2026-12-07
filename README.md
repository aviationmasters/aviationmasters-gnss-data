# aviationmasters-gnss-data

A daily map of where aircraft reported degraded GNSS (GPS) accuracy, built from open ADS-B data. It feeds the
"Nav integrity" card of the [AviationMasters](https://aviationmasters.com) Briefing Room, and it is published here,
openly, as the licence of its source asks.

**For information only.** Not an official product and not for flight planning or navigation. A square with degraded
accuracy is a sign of possible interference, not proof of it. Use your company's documents, NOTAMs and the authorities'
bulletins.

## Files

Each release carries gzip-compressed JSON:

| File | What | Where |
|---|---|---|
| `gnss-latest.json.gz` | The newest day | release [`latest`](../../releases/tag/latest) |
| `firs.json.gz` | FIR outlines, simplified | release `latest` |
| `gnss-YYYY-MM-DD.json.gz` | One day | release `d-YYYY-MM-DD` (last 30 days) |

Stable address of the newest day:
`https://github.com/aviationmasters/aviationmasters-gnss-data/releases/download/latest/gnss-latest.json.gz`

### `gnss-*.json.gz`

```json
{
  "v": 1,
  "day": "2026-12-06",
  "cells": [[row, col, good, bad], ...],
  "easa": {"date": "2026-10-14", "last7": [{"icao": "LTAA", "name": "Ankara", "region": "EUR", "spoofing": true, "reported": true}], "last30": [...]},
  "method": {...}, "stats": {...}, "source": {...}
}
```

`cells`: one entry per 0.5° square with at least 3 aircraft that day. `row` counts from 90°S, `col` from 180°W, so the
square's south-west corner is `(-90 + row * 0.5, -180 + col * 0.5)`. `good` and `bad` count aircraft.

## Method

The same idea as [gpsjam.org](https://gpsjam.org) and the [Stanford GPS Lab](https://rfi.stanford.edu), on open data:

1. One day of the [adsb.lol](https://adsb.lol) archive (`globe_history`, readsb traces), read as a stream.
2. Each aircraft broadcasts the accuracy of its GNSS position (NACp). We keep airborne ADS-B positions above 1,000 ft
   (MLAT and TIS-B positions carry no accuracy of their own).
3. An aircraft counts only if it reported a good NACp (8 or more, better than about 93 m) at some point that day, so
   equipment that never does (older GPS, no GPS) is not taken for jamming.
4. In each 0.5° square an aircraft is "bad" if it reported NACp below 8 there, otherwise "good".
5. Share of degraded aircraft = `(bad − 1) / (good + bad)`, as gpsjam does, so one odd aircraft in a quiet square does
   not light it up. The Briefing Room reads more than 10% as interference, 2 to 10% as some.

Limits: ADS-B shows interference where aircraft fly and receivers hear them, so oceans, closed airspace and areas with
few receivers show nothing. Spoofing (false positions) is not detected yet. Low-level interference near the ground is
not seen.

EASA's weekly list of FIRs affected by jamming or spoofing is copied from the page
[GNSS Outages and Alterations](https://www.easa.europa.eu/en/domains/air-operations/global-navigation-satellite-system-outages-and-alterations)
(data powered by Data4Safety) with its date; that page is the reference.

## Licences

- **The grids (`gnss-*.json.gz`)** are a database derived from adsb.lol data and are made available under the
  [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Attribution: "Contains data from
  adsb.lol, available under the ODbL 1.0".
- **The FIR outlines (`firs.json.gz`)** are simplified from the [VAT-Spy Data Project](https://github.com/vatsimnetwork/vatspy-data-project)
  (VATSIM) and stay under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). They are the community's
  outlines, not official ones.
- **The EASA list** is EASA's information, reproduced with its source.
- **The code** in this repository is under the MIT licence (`LICENSE`).

## Running it

```
pip install -r requirements.txt
python -m pytest -q tests
python -m gnss.run --day 2026-12-06 --out out
```

The workflow in `.github/workflows/daily.yml` runs it every day on GitHub Actions.
