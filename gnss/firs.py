"""
FIR outlines, to tell which FIRs a route crosses. From the VAT-Spy Data Project (VATSIM), CC BY-SA 4.0:
the community's outlines, close to the official ones but not official. Only the main four-letter FIRs are kept
(sectors like "LTAA-7" and non-ICAO ids are dropped), merged per code and simplified to about 3 km.
The simplified file we publish is under the same licence, CC BY-SA 4.0.
"""
from __future__ import annotations

import re

URL = "https://raw.githubusercontent.com/vatsimnetwork/vatspy-data-project/master/Boundaries.geojson"
ICAO = re.compile(r"^[A-Z]{4}$")
TOL = 0.03  # degrees


def _perp(p, a, b) -> float:
    (x, y), (x1, y1), (x2, y2) = p, a, b
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
    return ((x - x1 - t * dx) ** 2 + (y - y1 - t * dy) ** 2) ** 0.5


def simplify(pts: list, tol: float = TOL) -> list:
    """Ramer-Douglas-Peucker, iterative."""
    if len(pts) < 4:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        best, k = 0.0, -1
        for m in range(i + 1, j):
            d = _perp(pts[m], pts[i], pts[j])
            if d > best:
                best, k = d, m
        if best > tol and k > 0:
            keep[k] = True
            stack += [(i, k), (k, j)]
    return [p for p, f in zip(pts, keep) if f]


def build(geojson: dict) -> list:
    """[[icao, [ring, ...]], ...] with each ring a flat list [lon, lat, lon, lat, ...] rounded to 0.01°."""
    by: dict[str, list] = {}
    for ft in geojson.get("features", []):
        code = (ft.get("properties") or {}).get("id", "")
        if not ICAO.match(code or ""):
            continue
        g = ft.get("geometry") or {}
        polys = g.get("coordinates") or []
        if g.get("type") == "Polygon":
            polys = [polys]
        for poly in polys:
            if not poly:
                continue
            ring = simplify([(float(x), float(y)) for x, y, *_ in poly[0]])
            if len(ring) >= 4:
                by.setdefault(code, []).append([v for xy in ring for v in (round(xy[0], 2), round(xy[1], 2))])
    return [[k, v] for k, v in sorted(by.items())]
