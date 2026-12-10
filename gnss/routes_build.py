"""
The typical routes of the last 30 days, one small file per departure airport, for the `routes` branch.

    python -m gnss.routes_build --days daily/ --out site/ [--window 30] [--show LPPT-EDDM]

Reads the daily files (routes-YYYY-MM-DD.json.gz, see routes.py) and, for each pair of airports, keeps the medoid of
the daily medoids, each day weighted by how many flights it saw. A pair needs at least two flights in the window.
Writes site/r/<DEP>.json, site/index.json and site/README.md. The site reads one departure file per briefing:
https://raw.githubusercontent.com/aviationmasters/aviationmasters-gnss-data/routes/r/<DEP>.json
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

from . import routes

MIN_FLIGHTS = 2
ATTRIBUTION = "Contains data from adsb.lol, available under the Open Database License (ODbL) 1.0"
README = """# Typical routes (generated)

One file per departure airport, rebuilt every day from the last {window} days of the adsb.lol archive: for each
destination, the track most typical of the flights actually flown (the medoid of each day's medoid, weighted by the
day's flights), simplified to about 2 NM, as `[lat, lon, lat, lon, ...]`. `n` is the number of whole flights seen,
`d` the number of days they were seen on. Built {built} from {first} to {last}.

For information only: not a flight plan, not a route clearance, not for navigation.

Database derived from adsb.lol data, under the Open Database License (ODbL) 1.0: "{attribution}".
Method and code: the `main` branch of this repository.
"""


def load_days(folder: str, window: int) -> list[dict]:
    files = sorted(glob.glob(os.path.join(folder, "routes-*.json.gz")))
    days = []
    for f in files:
        m = re.search(r"routes-(\d{4}-\d{2}-\d{2})\.json\.gz$", f)
        if not m:
            continue
        try:
            days.append(json.loads(gzip.decompress(open(f, "rb").read())))
        except Exception as e:
            print(f"[build] skipped {f}: {e}", file=sys.stderr)
    days.sort(key=lambda d: d["day"])
    if not days:
        return []
    last = dt.date.fromisoformat(days[-1]["day"])
    cut = (last - dt.timedelta(days=window - 1)).isoformat()
    return [d for d in days if d["day"] >= cut]


def build(days: list[dict]) -> dict[str, dict[str, dict]]:
    """dep -> arr -> {"n", "d", "p"}"""
    cands: dict[str, list[tuple[list[float], int]]] = {}
    for d in days:
        for key, v in d.get("pairs", {}).items():
            if v.get("p") and len(v["p"]) >= 4:
                cands.setdefault(key, []).append((v["p"], int(v.get("n", 1))))
    out: dict[str, dict[str, dict]] = {}
    for key, cs in cands.items():
        n = sum(c[1] for c in cs)
        if n < MIN_FLIGHTS:
            continue
        i = routes.medoid([routes.unflat(c[0]) for c in cs], [c[1] for c in cs])
        dep, arr = key.split("-", 1)
        out.setdefault(dep, {})[arr] = {"n": n, "d": len(cs), "p": [round(x, 2) for x in cs[i][0]]}
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--window", type=int, default=30)
    ap.add_argument("--show", action="append", default=[], help="print one pair, e.g. LPPT-EDDM")
    a = ap.parse_args(argv)
    days = load_days(a.days, a.window)
    if not days:
        print("[build] no daily files", file=sys.stderr)
        return 1
    table = build(days)
    built = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    first, last = days[0]["day"], days[-1]["day"]
    os.makedirs(os.path.join(a.out, "r"), exist_ok=True)
    meta = {"v": 1, "built": built, "from": first, "to": last, "days": len(days), "licence": "ODbL-1.0", "attribution": ATTRIBUTION}
    for dep, arrs in table.items():
        with open(os.path.join(a.out, "r", f"{dep}.json"), "w") as f:
            json.dump({**meta, "dep": dep, "routes": arrs}, f, separators=(",", ":"))
    with open(os.path.join(a.out, "index.json"), "w") as f:
        json.dump({**meta, "airports": {dep: len(arrs) for dep, arrs in sorted(table.items())}}, f, separators=(",", ":"))
    with open(os.path.join(a.out, "README.md"), "w") as f:
        f.write(README.format(window=a.window, built=built, first=first, last=last, attribution=ATTRIBUTION))
    pairs = sum(len(v) for v in table.values())
    print(f"[build] {len(days)} days ({first} to {last}): {len(table):,} departure airports, {pairs:,} routes")
    for key in a.show:
        dep, arr = key.split("-", 1)
        r = table.get(dep, {}).get(arr)
        if not r:
            print(f"[show] {key}: no typical route")
            continue
        pts = routes.unflat(r["p"])
        gc = routes.nm(*pts[0], *pts[-1])
        print(f"[show] {key}: {r['n']} flights on {r['d']} days, {len(pts)} points, {routes.length(pts):.0f} NM flown against {gc:.0f} NM great circle")
        print(f"[show] {key}: " + " ".join(f"{la:.2f},{lo:.2f}" for la, lo in pts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
