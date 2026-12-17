# aviationmasters-gnss-data

[![On GitHub's Eye View](https://img.shields.io/badge/on-GitHub's_Eye_View-39d0ff)](https://johnnythetank.github.io/githubs-eye-view/#layers=easa-gnss-regions)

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
| `routes-YYYY-MM-DD.json.gz` | One day's typical track per pair of airports | release `d-YYYY-MM-DD` (last 30 days) |
| `r/<DEP>.json` | Typical routes of the last 30 days, one file per departure airport | branch [`routes`](../../tree/routes) |
| `flights-YYYY-MM-DD.json.gz` | One day's airline flights seen whole (callsign, registration, type, airports, times) | release `d-YYYY-MM-DD` (last 30 days) |
| `f/<day>/<XY>.json` | The same, one file per day and first two letters of the departure airport | branch [`flights`](../../tree/flights) |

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

## Typical routes

The same archive also gives the tracks aircraft actually flew between two airports, used by the Briefing Room in place
of the great circle:

1. Each aircraft's day is cut into flights at readsb's "new leg" flag, or at a gap of more than 30 minutes when the
   aircraft was below 10,000 ft on either side (a long gap at cruise level, over an ocean, stays one flight).
2. A flight counts when both ends are seen low (on the ground, or at or below 4,000 ft) and close to a large or medium
   airport with an ICAO code ([OurAirports](https://ourairports.com/data/), public domain): 6 NM on the ground, 12 NM
   in the air. It must climb above 10,000 ft, the airports must be at least 100 NM apart, and the track no longer than
   1.8 times the great circle.
3. The track is simplified to about 2 NM. For each pair (direction matters), the day keeps its medoid: the flight
   closest on average to all the others that day, compared at 32 points spaced evenly along the track.
4. Every day the branch `routes` is rebuilt from the last 30 days: per pair, the medoid of the daily medoids, each day
   weighted by its number of flights. A pair needs at least two flights. One file per departure,
   `r/<DEP>.json`: `{"routes": {"<ARR>": {"n": flights, "d": days, "p": [lat, lon, lat, lon, ...]}}}`.

A typical route is what was flown, not a flight plan or a clearance: routes change with the winds (oceanic tracks every
day), with airspace closures and with the runway in use.

## Licences

- **The grids (`gnss-*.json.gz`) and the typical routes (`routes-*.json.gz`, branch `routes`)** are a database derived from adsb.lol data and are made available under the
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

### Airline flights (`flights-*.json.gz`, branch `flights`)

Each flight seen whole (from the ground, or low near an airport, to the ground at another) with a callsign of an
airline flight (three letters and a number; aircraft flying under their registration are left out):
`[callsign, registration, type, departure, arrival, off, on, out, in]`, times in Unix seconds (UTC). `off` is the last
position on the ground before the climb and `on` the first after landing (or the first and last seen low, when the
aircraft was not seen on the ground). `out` and `in` are the first and last movement on the ground at 5 kt or more,
0 when not seen: estimates. The AviationMasters Logbook uses them to fill a pilot's draft flight (registration, type and
times) for the pilot to check. Code: `gnss/routes.py` (`flights_of`) and `gnss/flights_build.py`.
