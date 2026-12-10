"""
The airline flights of the last 30 days, for the Logbook of AviationMasters (2026-12-10), for the `flights` branch.

    python -m gnss.flights_build --days daily/ --out site/ [--window 30]

Reads the daily files (flights-YYYY-MM-DD.json.gz, see routes.flights_of) and writes one small file per day and per
first two letters of the departure airport: site/f/<YYYY-MM-DD>/<XY>.json, so a logbook draft (date, departure) reads
a few kilobytes. Each row: [callsign, registration, type, dep, arr, off, on, out, in, hex], times in Unix seconds (UTC),
OUT and IN 0 when the aircraft was not seen moving on the ground. The day is the UTC day of take-off.
https://raw.githubusercontent.com/aviationmasters/aviationmasters-gnss-data/flights/f/<day>/<XY>.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import gzip
import json
import os
import re
import sys

ATTRIBUTION = "Contains data from adsb.lol, available under the Open Database License (ODbL) 1.0"
README = """# Airline flights (generated)

The airline flights seen whole by the adsb.lol network on each of the last {window} days, one file per day and per
first two letters of the departure airport: `f/<day>/<XY>.json`. Each row is
`[callsign, registration, type, departure, arrival, off, on, out, in, hex]`; times are Unix seconds (UTC); `out` and `in`
are 0 when the aircraft was not seen moving on the ground, and are estimates otherwise (first and last movement on the
ground); `hex` is the aircraft's 24-bit ICAO address (missing in files written before 2026-12-11). Only callsigns of an airline flight (three letters and a number) are kept. Built {built}, {first} to {last}.

For information only: ADS-B coverage has gaps, and these times are not the times of the flight's own records.

Database derived from adsb.lol data, under the Open Database License (ODbL) 1.0: "{attribution}".
Method and code: the `main` branch of this repository.
"""


def bucket(dep: str) -> str:
    return dep[:2].upper() if re.match(r"^[A-Z0-9]{2}", dep or "") else "__"


def build(folder: str, out: str, window: int = 30) -> dict:
    files = sorted(glob.glob(os.path.join(folder, "flights-*.json.gz")))
    days = []
    for f in files:
        try:
            days.append(json.loads(gzip.decompress(open(f, "rb").read())))
        except Exception as e:  # one broken day never stops the others
            print(f"[flights] skipped {f}: {e}", file=sys.stderr)
    days.sort(key=lambda d: d["day"])
    if not days:
        return {"days": 0, "rows": 0}
    cut = (dt.date.fromisoformat(days[-1]["day"]) - dt.timedelta(days=window - 1)).isoformat()
    days = [d for d in days if d["day"] >= cut]
    rows = 0
    for d in days:
        groups: dict[str, list] = {}
        for r in d.get("f") or ():
            if isinstance(r, list) and len(r) in (9, 10):
                groups.setdefault(bucket(r[3]), []).append(r)
        base = os.path.join(out, "f", d["day"])
        os.makedirs(base, exist_ok=True)
        for k, lst in groups.items():
            with open(os.path.join(base, f"{k}.json"), "w") as fh:
                json.dump({"v": 1, "day": d["day"], "f": lst}, fh, separators=(",", ":"))
            rows += len(lst)
    with open(os.path.join(out, "README.md"), "w") as fh:
        fh.write(README.format(window=window, built=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"), first=days[0]["day"], last=days[-1]["day"], attribution=ATTRIBUTION))
    return {"days": len(days), "rows": rows}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--window", type=int, default=30)
    a = ap.parse_args(argv)
    s = build(a.days, a.out, a.window)
    print(f"[flights] {s['days']} days, {s['rows']:,} flights")
    return 0 if s["days"] else 1


if __name__ == "__main__":
    sys.exit(main())
