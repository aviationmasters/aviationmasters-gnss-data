"""
Daily job: one day of adsb.lol history -> GNSS interference grid, EASA's FIR list and the FIR outlines.

    python -m gnss.run --day 2026-12-06 --out out/ [--workers 4] [--tar local.tar] [--previous prev.json.gz]

Writes out/gnss-<day>.json.gz (the day), out/gnss-latest.json.gz (same file), out/firs.json.gz and
out/routes-<day>.json.gz (the day's typical track of every pair of airports, see routes.py).
Nothing is written to disk but those: the day's archive (several GB) is read as a stream while it downloads.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import os
import sys
import time
import urllib.request

from . import easa, firs, grid, routes

UA = "aviationmasters-gnss-data/1 (+https://github.com/aviationmasters/aviationmasters-gnss-data)"
API = "https://api.github.com/repos/adsblol/globe_history_{y}/releases/tags/v{y}.{m:02d}.{d:02d}-planes-readsb-{pod}"
PODS = ("prod-0", "staging-0")
MIN_AIRCRAFT = 2000  # a day with fewer counted aircraft is a broken archive: publish nothing


def _get(url: str, accept: str = "application/json", timeout: int = 60):
    h = {"User-Agent": UA, "Accept": accept}
    tok = os.environ.get("GITHUB_TOKEN")
    if tok and url.startswith("https://api.github.com/"):
        h["Authorization"] = f"Bearer {tok}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout)


def release_assets(day: dt.date) -> tuple[str, list[str], int]:
    """The day's split tar from adsb.lol: the pod with the larger archive (the README says to ignore a much smaller one)."""
    best: tuple[str, list[str], int] | None = None
    for pod in PODS:
        try:
            rel = json.load(_get(API.format(y=day.year, m=day.month, d=day.day, pod=pod)))
        except Exception as e:  # 404 when the pod has no release that day
            print(f"[release] {pod}: {e}", file=sys.stderr)
            continue
        assets = sorted(rel.get("assets", []), key=lambda a: a["name"])
        assets = [a for a in assets if ".tar" in a["name"]]
        size = sum(a["size"] for a in assets)
        if assets and (best is None or size > best[2]):
            best = (pod, [a["browser_download_url"] for a in assets], size)
    if not best:
        raise SystemExit(f"No adsb.lol release for {day} yet")
    return best


def download_chunks(urls: list[str], size: int = 1 << 20):
    for u in urls:
        r = _get(u, accept="application/octet-stream", timeout=300)
        while True:
            b = r.read(size)
            if not b:
                break
            yield b


def fetch_text(url: str) -> str:
    return _get(url, accept="text/html,application/json", timeout=60).read().decode("utf-8", "replace")


def summary(doc: dict, path: str | None) -> None:
    cells = doc["cells"]
    hot = sorted((c for c in cells if c[2] + c[3] >= 10), key=lambda c: -grid.share(c[2], c[3]))[:15]
    lines = [f"## GNSS grid {doc['day']}", "",
             f"Aircraft read {doc['stats']['aircraft']:,} · counted {doc['stats']['counted']:,} · squares {len(cells):,} · "
             f"degraded >10% {sum(1 for c in cells if grid.share(c[2], c[3]) > 0.10):,} · 2–10% {sum(1 for c in cells if 0.02 <= grid.share(c[2], c[3]) <= 0.10):,}",
             f"EASA list {doc['easa'].get('date')}: {len(doc['easa'].get('last7', []))} FIRs (7 days)", "",
             "| square (centre) | aircraft | degraded |", "|---|---|---|"]
    for r, c, g, b in hot:
        lat, lon = -90 + (r + 0.5) * grid.BIN_DEG, -180 + (c + 0.5) * grid.BIN_DEG
        lines.append(f"| {lat:.2f}, {lon:.2f} | {g + b} | {grid.share(g, b) * 100:.0f}% |")
    text = "\n".join(lines) + "\n"
    print(text)
    if path:
        with open(path, "a") as f:
            f.write(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", help="UTC day, default yesterday")
    ap.add_argument("--out", default="out")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--tar", help="read a local archive instead of downloading (tests)")
    ap.add_argument("--previous", help="last published gnss-latest.json.gz: its EASA list is kept if the page cannot be read")
    ap.add_argument("--easa-html", help="read the EASA page from a file (tests)")
    ap.add_argument("--firs-geojson", help="read the FIR outlines from a file (tests)")
    ap.add_argument("--min-aircraft", type=int, default=MIN_AIRCRAFT)
    ap.add_argument("--airports-csv", help="read OurAirports' airports.csv from a file (tests)")
    ap.add_argument("--no-routes", action="store_true", help="skip the typical routes")
    a = ap.parse_args(argv)
    day = dt.date.fromisoformat(a.day) if a.day else dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()

    if not a.no_routes:
        try:
            n = routes.load_airports(open(a.airports_csv).read() if a.airports_csv else fetch_text(routes.AIRPORTS_URL))
            print(f"[routes] {n:,} airports")
        except Exception as err:  # the grid goes out anyway
            print(f"[routes] no airports, no routes today: {err}", file=sys.stderr)

    if a.tar:
        src, pod = open(a.tar, "rb"), "local"
    else:
        pod, urls, size = release_assets(day)
        print(f"[release] {day} {pod}: {len(urls)} parts, {size / 1e9:.2f} GB")
        src = grid.bytes_stream(download_chunks(urls))
    g = grid.grid_parallel(src, a.workers)
    print(f"[grid] files {g.files:,} aircraft {g.aircraft:,} counted {g.counted:,} in {time.time() - t0:.0f} s")
    if g.counted < a.min_aircraft:
        raise SystemExit(f"Only {g.counted} aircraft counted: archive looks broken, nothing published")

    prev = {}
    if a.previous and os.path.exists(a.previous):
        try:
            prev = json.loads(gzip.decompress(open(a.previous, "rb").read()))
        except Exception:
            prev = {}
    try:
        e = easa.parse(open(a.easa_html).read() if a.easa_html else fetch_text(easa.URL))
        if not e["last7"]:
            raise ValueError("no FIR rows found")
        e["fetched"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    except Exception as err:
        print(f"[easa] kept the previous list: {err}", file=sys.stderr)
        e = prev.get("easa") or {"date": None, "last7": [], "last30": []}

    doc = {
        "v": 1,
        "day": day.isoformat(),
        "built": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "source": {"adsb": f"adsb.lol globe_history {pod}", "licence": "ODbL-1.0", "attribution": "Contains data from adsb.lol, available under the Open Database License (ODbL) 1.0"},
        "method": {"bin_deg": grid.BIN_DEG, "good_nacp": grid.GOOD_NACP, "min_alt_ft": grid.MIN_ALT_FT, "share": "(bad - 1) / (good + bad)"},
        "stats": {"aircraft": g.aircraft, "counted": g.counted, "files": g.files},
        "cells": g.cells(),
        "easa": {**e, "source": easa.URL},
    }
    blob = gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), 9)
    for name in (f"gnss-{day.isoformat()}.json.gz", "gnss-latest.json.gz"):
        with open(os.path.join(a.out, name), "wb") as f:
            f.write(blob)

    try:
        geo = json.load(open(a.firs_geojson)) if a.firs_geojson else json.loads(fetch_text(firs.URL))
        fdoc = {"v": 1, "built": doc["built"], "source": firs.URL, "licence": "CC-BY-SA-4.0", "attribution": "FIR outlines: VAT-Spy Data Project (VATSIM), CC BY-SA 4.0, simplified", "firs": firs.build(geo)}
        with open(os.path.join(a.out, "firs.json.gz"), "wb") as f:
            f.write(gzip.compress(json.dumps(fdoc, separators=(",", ":")).encode(), 9))
    except Exception as err:
        print(f"[firs] not rebuilt: {err}", file=sys.stderr)

    if routes.AIRPORTS:
        rdoc = routes.day_doc(day.isoformat(), g.legs, g.flights)
        rdoc["source"] = doc["source"]
        rblob = gzip.compress(json.dumps(rdoc, separators=(",", ":")).encode(), 9)
        with open(os.path.join(a.out, f"routes-{day.isoformat()}.json.gz"), "wb") as f:
            f.write(rblob)
        print(f"[routes] {len(rdoc['pairs']):,} pairs, {sum(g.flights.values()):,} whole flights, {len(rblob) / 1e6:.2f} MB")
        fdoc = {"v": 1, "day": day.isoformat(), "source": doc["source"], "fields": ["callsign", "registration", "type", "dep", "arr", "off", "on", "out", "in"], "f": sorted(g.flt, key=lambda r: (r[3], r[5]))}
        fblob = gzip.compress(json.dumps(fdoc, separators=(",", ":")).encode(), 9)
        with open(os.path.join(a.out, f"flights-{day.isoformat()}.json.gz"), "wb") as f:
            f.write(fblob)
        print(f"[flights] {len(g.flt):,} airline flights, {len(fblob) / 1e6:.2f} MB")

    summary(doc, os.environ.get("GITHUB_STEP_SUMMARY"))
    print(f"[done] {len(blob) / 1e6:.2f} MB in {time.time() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
