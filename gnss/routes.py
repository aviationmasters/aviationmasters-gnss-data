"""
Typical routes: the track aircraft actually flew between two airports, from the same adsb.lol traces as the grid.

For every trace of the day we cut the aircraft's day into flights (legs), keep the ones we saw from take-off to
landing, put each end on the nearest airport, and simplify the track to about 2 NM. For each pair of airports
(direction matters: LPPT-EDDM is not EDDM-LPPT) the day keeps its most typical flight: the medoid, the flight
whose track is on average closest to all the others that day. `routes_build.py` then picks, across the last 30 days,
the medoid of those daily medoids, weighted by how many flights each day had.

Rules (kept simple, explained in the README):
  - a leg starts at readsb's "new leg" flag, or after more than 30 minutes without a position when the aircraft was
    low (below 10,000 ft) on either side of the gap; over an ocean, a long gap at cruise level stays one flight;
  - both ends must be seen low (on the ground, or at or below 4,000 ft) and close to an airport (6 NM on the ground,
    12 NM in the air); the nearest large or medium airport with an ICAO code wins;
  - the flight must climb above 10,000 ft, the airports must be at least 100 NM apart, and the track no longer than
    1.8 times the great circle (anything else is a training flight, a hold gone wrong or bad data).
"""
from __future__ import annotations

import csv
import io
import math
import re
from typing import Iterable

R_NM = 3440.065
NEW_LEG = 2          # readsb trace flag: start of a new leg
GAP_S = 1800         # a gap longer than this splits the day when the aircraft was low on either side
LOW_GAP_FT = 10_000
END_FT = 4_000       # an end of the flight is seen at or below this, or on the ground
NEAR_GROUND_NM = 6.0
NEAR_AIR_NM = 12.0
MIN_TOP_FT = 10_000
MIN_DIST_NM = 100.0
MAX_STRETCH = 1.8
SIMPLIFY_NM = 2.0
RESAMPLE = 32        # points of the track used to compare two flights
KEEP_PER_PAIR = 12   # flights of one pair kept in one day (enough for the medoid of a busy route)
TYPES = ("large_airport", "medium_airport")

AIRPORTS: dict[tuple[int, int], list[tuple[str, float, float]]] = {}
AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"


# ---------------------------------------------------------------- airports

def load_airports(text: str) -> int:
    """OurAirports' airports.csv (public domain): large and medium airports with a four-letter ICAO code."""
    AIRPORTS.clear()
    n = 0
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("type") not in TYPES:
            continue
        code = ""
        for k in ("icao_code", "gps_code", "ident"):
            v = (row.get(k) or "").strip().upper()
            if len(v) == 4 and v.isalpha():
                code = v
                break
        if not code:
            continue
        try:
            lat, lon = float(row["latitude_deg"]), float(row["longitude_deg"])
        except (KeyError, ValueError):
            continue
        AIRPORTS.setdefault(_cell(lat, lon), []).append((code, lat, lon))
        n += 1
    return n


def _cell(lat: float, lon: float) -> tuple[int, int]:
    return int(math.floor(lat)), int(math.floor(lon)) % 360


def nearest(lat: float, lon: float, max_nm: float) -> str | None:
    best, dist = None, max_nm
    c0, c1 = _cell(lat, lon)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            for code, la, lo in AIRPORTS.get((c0 + dr, (c1 + dc) % 360), ()):
                d = nm(lat, lon, la, lo)
                if d <= dist:
                    best, dist = code, d
    return best


# ---------------------------------------------------------------- geometry

def nm(la1: float, lo1: float, la2: float, lo2: float) -> float:
    p1, p2 = math.radians(la1), math.radians(la2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return 2 * R_NM * math.asin(min(1.0, math.sqrt(h)))


def slerp(a: tuple[float, float], b: tuple[float, float], f: float) -> tuple[float, float]:
    d = nm(a[0], a[1], b[0], b[1]) / R_NM
    if d < 1e-9:
        return a
    A, B = math.sin((1 - f) * d) / math.sin(d), math.sin(f * d) / math.sin(d)
    p1, l1, p2, l2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    x = A * math.cos(p1) * math.cos(l1) + B * math.cos(p2) * math.cos(l2)
    y = A * math.cos(p1) * math.sin(l1) + B * math.cos(p2) * math.sin(l2)
    z = A * math.sin(p1) + B * math.sin(p2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def length(pts: list[tuple[float, float]]) -> float:
    return sum(nm(*pts[i - 1], *pts[i]) for i in range(1, len(pts)))


def resample(pts: list[tuple[float, float]], n: int = RESAMPLE) -> list[tuple[float, float]]:
    """n points at equal distances along the track (great circle between its points)."""
    cum = [0.0]
    for i in range(1, len(pts)):
        cum.append(cum[-1] + nm(*pts[i - 1], *pts[i]))
    total = cum[-1]
    if total <= 0:
        return [pts[0]] * n
    out, j = [], 1
    for k in range(n):
        s = total * k / (n - 1)
        while j < len(pts) - 1 and cum[j] < s:
            j += 1
        seg = cum[j] - cum[j - 1]
        out.append(slerp(pts[j - 1], pts[j], 0 if seg <= 0 else (s - cum[j - 1]) / seg))
    return out


def simplify(pts: list[tuple[float, float]], tol_nm: float = SIMPLIFY_NM) -> list[tuple[float, float]]:
    """Ramer-Douglas-Peucker in NM on a flat map around each segment (fine at 2 NM), longitudes unwrapped."""
    if len(pts) < 3:
        return list(pts)
    lons = [pts[0][1]]
    for _, lo in pts[1:]:
        lo2 = lo
        while lo2 - lons[-1] > 180:
            lo2 -= 360
        while lo2 - lons[-1] < -180:
            lo2 += 360
        lons.append(lo2)
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        k = math.cos(math.radians((pts[a][0] + pts[b][0]) / 2)) * 60
        x1, y1, x2, y2 = lons[a] * k, pts[a][0] * 60, lons[b] * k, pts[b][0] * 60
        dx, dy = x2 - x1, y2 - y1
        L = dx * dx + dy * dy
        far, idx = -1.0, -1
        for i in range(a + 1, b):
            x, y = lons[i] * k, pts[i][0] * 60
            t = 0 if L == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / L))
            d = math.hypot(x - x1 - t * dx, y - y1 - t * dy)
            if d > far:
                far, idx = d, i
        if far > tol_nm:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(pts, keep) if k]


def apart(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    """Mean distance in NM between two resampled tracks, point by point."""
    return sum(nm(*p, *q) for p, q in zip(a, b)) / max(1, len(a))


# ---------------------------------------------------------------- legs

AIRLINE_CS = re.compile(r"^[A-Z]{3}[0-9][0-9A-Z]{0,4}$")
MOVING_KT = 1        # on the ground at or above this speed the aircraft moves, the push-back (about 2 kt) included


def _cut(doc: dict) -> list[list[tuple]]:
    """One readsb trace cut into legs of (t, lat, lon, alt|None on the ground, gs, callsign|None)."""
    trace = doc.get("trace") or ()
    base = doc.get("timestamp") if isinstance(doc.get("timestamp"), (int, float)) else 0
    legs: list[list[tuple]] = []
    cur: list[tuple] = []
    prev_t, prev_alt = None, None
    for p in trace:
        if not isinstance(p, list) or len(p) < 4:
            continue
        t, lat, lon, alt = p[0], p[1], p[2], p[3]
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or not isinstance(t, (int, float)):
            continue
        a = None if alt == "ground" else (float(alt) if isinstance(alt, (int, float)) else -1.0)
        flags = p[6] if len(p) > 6 and isinstance(p[6], int) else 0
        gs = p[4] if len(p) > 4 and isinstance(p[4], (int, float)) else None
        det = p[8] if len(p) > 8 and isinstance(p[8], dict) else None
        cs = det.get("flight").strip().upper() if det and isinstance(det.get("flight"), str) and det.get("flight").strip() else None
        low = lambda x: x is None or (0 <= x < LOW_GAP_FT)  # noqa: E731
        split = bool(flags & NEW_LEG)
        if prev_t is not None and t - prev_t > GAP_S and (low(a) or low(prev_alt)):
            split = True
        if split and cur:
            legs.append(cur)
            cur = []
        if a is None or a >= 0:
            cur.append((base + t, lat, lon, a, gs, cs))
        prev_t, prev_alt = t, a
    if cur:
        legs.append(cur)
    return legs


def legs_of(doc: dict) -> list[tuple[str, str, list[tuple[float, float]]]]:
    """The flights seen whole in one readsb trace: (departure, arrival, simplified track)."""
    out = []
    for leg in _cut(doc):
        r = _leg([(p[1], p[2], p[3]) for p in leg])
        if r:
            out.append(r[:3])
    return out


def flights_of(doc: dict) -> list[list]:
    """The airline flights seen whole in one trace, for the Logbook (2026-12-10):
    [callsign, registration, type, dep, arr, off, on, out, in, hex], times in Unix seconds, OUT and IN 0 when the aircraft
    was not seen moving on the ground, hex the 24-bit ICAO address (2026-12-10: the site asks adsb.lol for the trace of
    a known aircraft by it). Only callsigns of an airline flight (three letters and a number): a private
    aircraft flying under its registration is left out."""
    reg = doc.get("r") if isinstance(doc.get("r"), str) else ""
    typ = doc.get("t") if isinstance(doc.get("t"), str) else ""
    hexa = doc.get("icao") if isinstance(doc.get("icao"), str) and re.match(r"^[0-9a-fA-F]{6}$", doc.get("icao")) else ""
    out = []
    for leg in _cut(doc):
        r = _leg([(p[1], p[2], p[3]) for p in leg])
        if not r:
            continue
        dep, arr, _track, i, j = r
        names: dict[str, int] = {}
        for p in leg:
            if p[5]:
                names[p[5]] = names.get(p[5], 0) + 1
        cs = max(names, key=names.get) if names else ""
        if not AIRLINE_CS.match(cs):
            continue
        off, on = leg[i][0], leg[j][0]
        # OFF: the last point on the ground before the climb (or the first point seen); ON: the first one after landing
        # OUT: the first movement on the ground before take-off, the push-back included (taking the first taxi speed
        # gave the end of the push and engine start: 16:45 for a 16:40 chocks off, TP555 10/12/2026). IN: the first stop
        # after the last movement once landed; an aircraft still moving at the end of the trace has none.
        moving_out = [p[0] for p in leg[:i + 1] if p[3] is None and (p[4] or 0) >= MOVING_KT]
        tail = leg[j:]
        last = max((k for k, p in enumerate(tail) if p[3] is None and (p[4] or 0) >= MOVING_KT), default=-1)
        stop = next((p[0] for p in tail[last + 1:] if p[3] is None and p[4] is not None and p[4] < MOVING_KT), 0) if last >= 0 else 0
        out.append([cs, reg.upper(), typ.upper(), dep, arr, int(off), int(on),
                    int(moving_out[0]) if moving_out else 0, int(stop), hexa.lower()])
    return out


def _end(p: tuple[float, float, float | None]) -> str | None:
    lat, lon, alt = p
    if alt is None:
        return nearest(lat, lon, NEAR_GROUND_NM)
    if alt <= END_FT:
        return nearest(lat, lon, NEAR_AIR_NM)
    return None


def _leg(leg):
    """(dep, arr, simplified track, index of take-off, index of landing) of one leg, or None."""
    if len(leg) < 10:
        return None
    # the ends: the last point on the ground before take-off and the first one after landing, or the lowest seen
    i = 0
    while i + 1 < len(leg) and leg[i + 1][2] is None:
        i += 1
    j = len(leg) - 1
    while j - 1 > i and leg[j - 1][2] is None:
        j -= 1
    air = leg[i:j + 1]
    top = max((p[2] for p in air if p[2] is not None), default=0)
    if top < MIN_TOP_FT:
        return None
    dep, arr = _end(air[0]), _end(air[-1])
    if not dep or not arr or dep == arr:
        return None
    pts = [(round(p[0], 4), round(p[1], 4)) for p in air]
    gc = nm(*pts[0], *pts[-1])
    if gc < MIN_DIST_NM or length(pts) > MAX_STRETCH * gc:
        return None
    return dep, arr, simplify(pts), i, j


# ---------------------------------------------------------------- the day and the window

def medoid(tracks: list[list[tuple[float, float]]], weights: list[int] | None = None) -> int:
    """Index of the track closest on average to all the others (each counted `weights[i]` times)."""
    if len(tracks) == 1:
        return 0
    w = weights or [1] * len(tracks)
    rs = [resample(t) for t in tracks]
    best, score = 0, float("inf")
    for i, a in enumerate(rs):
        s = sum(w[k] * apart(a, b) for k, b in enumerate(rs) if k != i)
        if s < score:
            best, score = i, s
    return best


def day_doc(day: str, legs: dict[str, list[list[tuple[float, float]]]], counts: dict[str, int]) -> dict:
    """One day: per pair "DEP-ARR", the medoid track and how many whole flights were seen."""
    pairs = {}
    for key, tracks in legs.items():
        m = tracks[medoid(tracks)]
        pairs[key] = {"n": counts.get(key, len(tracks)), "p": flat(m)}
    return {"v": 1, "day": day, "simplify_nm": SIMPLIFY_NM, "pairs": pairs}


def flat(track: Iterable[tuple[float, float]], nd: int = 3) -> list[float]:
    out: list[float] = []
    for la, lo in track:
        out += [round(la, nd), round(lo, nd)]
    return out


def unflat(p: list[float]) -> list[tuple[float, float]]:
    return [(p[i], p[i + 1]) for i in range(0, len(p) - 1, 2)]
