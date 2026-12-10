"""
GNSS interference grid from one day of adsb.lol readsb traces.

Each aircraft reports in ADS-B how accurate its GNSS position is (NACp). When GNSS is jammed, the value drops.
For every 0.5° square of the globe we count the aircraft that flew through it that day, and how many of them
reported a degraded NACp there. The same method as gpsjam.org and the Stanford GPS Lab, done on open data.

Rules (kept simple and explained in the README):
  - only airborne ADS-B positions (MLAT and TIS-B carry no accuracy of their own; positions on the ground are skipped);
  - an aircraft counts only if it reported a good NACp (>= GOOD_NACP) at some time that day, so equipment that never
    reports a good value (old GPS, no GPS) is not mistaken for jamming;
  - "bad" in a square means NACp < GOOD_NACP there; one aircraft counts once per square (good wins only if it never
    reported bad in that square);
  - the share is (bad - 1) / total, like gpsjam, so a single odd aircraft in a quiet square does not light it up.
"""
from __future__ import annotations

import gzip
import io
import math
import tarfile
from dataclasses import dataclass, field
from typing import BinaryIO, Iterable, Iterator

from . import routes

try:  # orjson is several times faster on the runner; plain json keeps the tests dependency-free
    import orjson as _json

    def loads(b: bytes):
        return _json.loads(b)
except ImportError:  # pragma: no cover
    import json as _json  # type: ignore

    def loads(b: bytes):
        return _json.loads(b)

BIN_DEG = 0.5
GOOD_NACP = 8  # NACp 8: estimated position uncertainty below 92.6 m (RTCA DO-260B)
MIN_ALT_FT = 1000
NON_ADSB = ("mlat", "tisb", "adsr", "mode_s", "other", "unknown")


def bin_of(lat: float, lon: float) -> tuple[int, int]:
    """Index of the 0.5° square: row from -90, column from -180."""
    r = int(math.floor((lat + 90.0) / BIN_DEG))
    c = int(math.floor((((lon + 180.0) % 360.0)) / BIN_DEG))
    return min(r, int(180 / BIN_DEG) - 1), min(c, int(360 / BIN_DEG) - 1)


@dataclass
class Aircraft:
    """What one aircraft did that day: its best NACp, and per square whether it was seen good or bad there."""
    best: int = -1
    seen: dict[tuple[int, int], bool] = field(default_factory=dict)  # square -> True if bad there


def read_trace(doc: dict) -> Aircraft:
    """Walk one readsb trace file (trace_full_<hex>.json). NACp is in the detail object, sent every so often:
    it is carried forward until the next one."""
    ac = Aircraft()
    nacp: int | None = None
    for p in doc.get("trace") or ():
        if not isinstance(p, list) or len(p) < 4:
            continue
        det = p[8] if len(p) > 8 else None
        if isinstance(det, dict):
            v = det.get("nac_p")
            if isinstance(v, int):
                nacp = v
                if v > ac.best:
                    ac.best = v
        kind = p[9] if len(p) > 9 else None
        if isinstance(kind, str) and kind.startswith(NON_ADSB):
            continue
        alt = p[3]
        if not isinstance(alt, (int, float)) or alt < MIN_ALT_FT:  # "ground" or low
            continue
        if nacp is None:
            continue
        lat, lon = p[1], p[2]
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            continue
        sq = bin_of(lat, lon)
        bad = nacp < GOOD_NACP
        ac.seen[sq] = ac.seen.get(sq, False) or bad
    return ac


@dataclass
class Grid:
    good: dict[tuple[int, int], int] = field(default_factory=dict)
    bad: dict[tuple[int, int], int] = field(default_factory=dict)
    aircraft: int = 0
    counted: int = 0
    files: int = 0
    # typical routes: "DEP-ARR" -> up to routes.KEEP_PER_PAIR simplified tracks, and how many whole flights were seen
    legs: dict[str, list] = field(default_factory=dict)
    flights: dict[str, int] = field(default_factory=dict)
    # airline flights seen whole, for the Logbook (routes.flights_of)
    flt: list = field(default_factory=list)

    def add_legs(self, legs) -> None:
        for dep, arr, track in legs:
            k = f"{dep}-{arr}"
            self.flights[k] = self.flights.get(k, 0) + 1
            lst = self.legs.setdefault(k, [])
            if len(lst) < routes.KEEP_PER_PAIR:
                lst.append(track)

    def add(self, ac: Aircraft) -> None:
        self.aircraft += 1
        if ac.best < GOOD_NACP or not ac.seen:
            return
        self.counted += 1
        for sq, bad in ac.seen.items():
            d = self.bad if bad else self.good
            d[sq] = d.get(sq, 0) + 1

    def merge(self, other: "Grid") -> None:
        for src, dst in ((other.good, self.good), (other.bad, self.bad)):
            for k, v in src.items():
                dst[k] = dst.get(k, 0) + v
        self.aircraft += other.aircraft
        self.counted += other.counted
        self.files += other.files
        for k, v in other.flights.items():
            self.flights[k] = self.flights.get(k, 0) + v
        self.flt.extend(other.flt)
        for k, v in other.legs.items():
            lst = self.legs.setdefault(k, [])
            lst.extend(v[: max(0, routes.KEEP_PER_PAIR - len(lst))])

    def cells(self, min_aircraft: int = 3) -> list[list[int]]:
        """[row, col, good, bad] for every square with at least `min_aircraft` aircraft."""
        out = []
        for k in set(self.good) | set(self.bad):
            g, b = self.good.get(k, 0), self.bad.get(k, 0)
            if g + b >= min_aircraft:
                out.append([k[0], k[1], g, b])
        out.sort()
        return out


def share(good: int, bad: int) -> float:
    """gpsjam's share of aircraft with degraded accuracy, with one 'bad' forgiven."""
    n = good + bad
    return 0.0 if n == 0 else max(0, bad - 1) / n


def is_trace(name: str) -> bool:
    base = name.rsplit("/", 1)[-1]
    return "/traces/" in f"/{name}" and base.startswith("trace_full_") and base.endswith(".json")


def decode(raw: bytes) -> dict | None:
    try:
        data = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
        doc = loads(data)
    except Exception:
        return None
    return doc if isinstance(doc, dict) else None


def parse_member(raw: bytes) -> Aircraft | None:
    doc = decode(raw)
    return read_trace(doc) if doc is not None else None


def trace_blobs(stream: BinaryIO) -> Iterator[bytes]:
    """The trace files of a tar read as a stream (no seeking, nothing written to disk)."""
    with tarfile.open(fileobj=stream, mode="r|*") as tar:
        for m in tar:
            if not m.isfile() or not is_trace(m.name):
                continue
            f = tar.extractfile(m)
            if f is not None:
                yield f.read()


def grid_of(blobs: Iterable[bytes]) -> Grid:
    g = Grid()
    for b in blobs:
        g.files += 1
        doc = decode(b)
        if doc is None:
            continue
        g.add(read_trace(doc))
        if routes.AIRPORTS:  # typical routes only when the airports were loaded
            try:
                g.add_legs(routes.legs_of(doc))
                g.flt.extend(routes.flights_of(doc))
            except Exception:  # one odd trace never stops the day
                pass
    return g


def _work(chunk: list[bytes]) -> Grid:
    return grid_of(chunk)


def grid_parallel(stream: BinaryIO, workers: int, chunk: int = 400) -> Grid:
    """Read the tar in this process, parse the traces in `workers` processes."""
    if workers <= 1:
        return grid_of(trace_blobs(stream))
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor

    total = Grid()
    pending = []
    buf: list[bytes] = []
    # fork, so the workers inherit the airports loaded for the typical routes
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("fork")) as ex:
        for b in trace_blobs(stream):
            buf.append(b)
            if len(buf) >= chunk:
                pending.append(ex.submit(_work, buf))
                buf = []
                if len(pending) >= workers * 3:  # keep memory bounded
                    total.merge(pending.pop(0).result())
        if buf:
            pending.append(ex.submit(_work, buf))
        for f in pending:
            total.merge(f.result())
    return total


def bytes_stream(chunks: Iterable[bytes]) -> io.RawIOBase:
    """A read-only stream over an iterator of byte chunks (the downloaded parts, one after the other)."""
    it = iter(chunks)

    class S(io.RawIOBase):
        def __init__(self):
            self.left = b""

        def readable(self):
            return True

        def readinto(self, b):
            while not self.left:
                try:
                    self.left = next(it)
                except StopIteration:
                    return 0
            n = min(len(b), len(self.left))
            b[:n] = self.left[:n]
            self.left = self.left[n:]
            return n

    return io.BufferedReader(S(), buffer_size=1 << 20)
