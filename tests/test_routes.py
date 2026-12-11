"""Typical routes from synthetic readsb traces: Lisbon to Munich flown two ways, plus flights that must be left out."""
import gzip
import io
import json
import os
import sys
import tarfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from gnss import grid, routes, routes_build  # noqa: E402

CSV = """id,ident,type,name,latitude_deg,longitude_deg,elevation_ft,continent,iso_country,iso_region,municipality,scheduled_service,icao_code,iata_code,gps_code,local_code,home_link,wikipedia_link,keywords
1,LPPT,large_airport,Lisbon,38.7813,-9.1359,374,EU,PT,PT-11,Lisbon,yes,LPPT,LIS,LPPT,,,,
2,EDDM,large_airport,Munich,48.3538,11.7861,1487,EU,DE,DE-BY,Munich,yes,EDDM,MUC,EDDM,,,,
3,LPCS,small_airport,Cascais,38.7256,-9.3552,325,EU,PT,PT-11,Cascais,no,LPCS,,LPCS,,,,
4,LFLL,large_airport,Lyon,45.7256,5.0811,821,EU,FR,FR-ARA,Lyon,yes,LFLL,LYS,LFLL,,,,
"""


def line(a, b, n):
    return [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]


def flight(via, top=36000, t0=0.0, ground=True):
    """A trace from Lisbon to Munich through `via`: ground at both ends, climb, cruise, descent."""
    pts = line((38.78, -9.13), via, 40) + line(via, (48.35, 11.78), 40)[1:]
    out, t = [], t0
    if ground:
        out.append([t, 38.78, -9.13, "ground", 10, 0, 0, None, None, "adsb_icao"])
    for i, (la, lo) in enumerate(pts):
        t += 60
        f = i / (len(pts) - 1)
        alt = int(min(top, 1500 + f * 2 * top, 1500 + (1 - f) * 2 * top))
        out.append([t, la, lo, alt, 450, 60, 0, 0, None, "adsb_icao"])
    if ground:
        out.append([t + 60, 48.35, 11.78, "ground", 10, 0, 0, None, None, "adsb_icao"])
    return out


def setup_module():
    routes.load_airports(CSV)


def test_airports():
    assert routes.nearest(38.79, -9.12, 6) == "LPPT"
    assert routes.nearest(38.72, -9.35, 6) is None  # Cascais is small: not a route end
    assert routes.nearest(40.0, -9.0, 12) is None


def test_legs_and_filters():
    north = flight((45.5, -1.0))
    legs = routes.legs_of({"trace": north})
    assert len(legs) == 1 and legs[0][0] == "LPPT" and legs[0][1] == "EDDM"
    assert len(legs[0][2]) < 15  # two straight lines simplify to a few points
    # a second flight in the same trace, after a new-leg flag
    two = north + [[p[0] + 20000, *p[1:6], 2 if i == 0 else 0, *p[7:]] for i, p in enumerate(flight((44.0, 2.0)))]
    assert [(d, a) for d, a, _ in routes.legs_of({"trace": two})] == [("LPPT", "EDDM"), ("LPPT", "EDDM")]
    # seen only from cruise: no ends, no leg
    assert routes.legs_of({"trace": [p for p in north if isinstance(p[3], int) and p[3] > 20000]}) == []
    # never above 10,000 ft
    assert routes.legs_of({"trace": flight((45.5, -1.0), top=8000)}) == []
    # a long gap at cruise level over the sea stays one flight
    gap = [list(p) for p in north]
    for p in gap[40:]:
        p[0] += 7200
    assert len(routes.legs_of({"trace": gap})) == 1


def test_simplify_and_resample():
    pts = line((38.78, -9.13), (48.35, 11.78), 200)
    s = routes.simplify(pts)
    assert len(s) == 2 or routes.length(s) / routes.length(pts) > 0.999
    r = routes.resample(s, 32)
    assert len(r) == 32 and abs(r[0][0] - 38.78) < 1e-6 and abs(r[-1][1] - 11.78) < 1e-6


def tar_of(docs):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for i, doc in enumerate(docs):
            raw = gzip.compress(json.dumps(doc).encode())
            info = tarfile.TarInfo(f"./traces/{i:02d}/trace_full_{doc['icao']}.json")
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
    return buf.getvalue()


def test_day_and_build(tmp_path):
    # seven flights via Bordeaux, two via Lyon: the typical one goes via Bordeaux
    docs = [{"icao": f"a{i:05x}", "trace": flight((44.8 + i * 0.02, -0.7))} for i in range(7)]
    docs += [{"icao": f"b{i:05x}", "trace": flight((45.7, 5.1))} for i in range(2)]
    g = grid.grid_parallel(grid.bytes_stream([tar_of(docs)]), workers=2, chunk=3)
    assert g.flights == {"LPPT-EDDM": 9}
    d1 = routes.day_doc("2026-12-01", g.legs, g.flights)
    pts = routes.unflat(d1["pairs"]["LPPT-EDDM"]["p"])
    assert any(abs(la - 44.8) < 0.2 and abs(lo + 0.7) < 0.2 for la, lo in pts)
    # a second day with only the Lyon routing, one flight: the 30-day medoid still goes via Bordeaux
    d2 = {"v": 1, "day": "2026-12-02", "pairs": {"LPPT-EDDM": {"n": 1, "p": routes.flat(routes.simplify(line((38.78, -9.13), (45.7, 5.1), 40) + line((45.7, 5.1), (48.35, 11.78), 40)))}, "LFLL-EDDM": {"n": 1, "p": [45.7, 5.1, 48.3, 11.7]}}}
    days = tmp_path / "days"
    days.mkdir()
    for d in (d1, d2):
        (days / f"routes-{d['day']}.json.gz").write_bytes(gzip.compress(json.dumps(d).encode()))
    out = tmp_path / "site"
    assert routes_build.main(["--days", str(days), "--out", str(out), "--show", "LPPT-EDDM"]) == 0
    doc = json.loads((out / "r" / "LPPT.json").read_text())
    r = doc["routes"]["EDDM"]
    assert r["n"] == 10 and r["d"] == 2
    assert any(abs(la - 44.8) < 0.2 for la in r["p"][0::2])
    assert not (out / "r" / "LFLL.json").exists()  # one flight is not a typical route
    assert "ODbL" in (out / "README.md").read_text()


def with_callsign(trace, cs, base_gs=10):
    out = [list(p) for p in trace]
    out[1][8] = {"flight": cs + "  "}
    return out


def test_flights_for_the_logbook():
    t = with_callsign(flight((45.5, -1.0), t0=0.0), "TAP1234")
    doc = {"icao": "4952CC", "r": "CS-TNV", "t": "A320", "timestamp": 1_796_860_800, "trace": t}
    rows = routes.flights_of(doc)
    assert len(rows) == 1
    cs, reg, typ, dep, arr, off, on, out, inn, hexa = rows[0]
    assert hexa == "4952cc"
    assert (cs, reg, typ, dep, arr) == ("TAP1234", "CS-TNV", "A320", "LPPT", "EDDM")
    assert off == 1_796_860_800 and on == 1_796_860_800 + t[-1][0]
    assert out == off and inn == 0  # seen moving on the ground at 10 kt, never seen stopped: no IN
    # a push-back at 2 kt, a stop for engine start, then taxi: OUT is the push; landed, taxi in, stop: IN is the stop
    pushed = [[-300.0, 48.35, 11.78, "ground", 2.2, 0, 2, None, None, "adsb_icao"],
              [-200.0, 48.35, 11.78, "ground", 0, 0, 0, None, None, "adsb_icao"]] + [list(p) for p in t]
    pushed[2][6] = 0
    last = pushed[-1][0]
    pushed += [[last + 120, 48.35, 11.78, "ground", 8, 0, 0, None, None, "adsb_icao"],
               [last + 180, 48.35, 11.78, "ground", 0, 0, 0, None, None, "adsb_icao"],
               [last + 600, 48.35, 11.78, "ground", 0, 0, 0, None, None, "adsb_icao"]]
    rows = routes.flights_of({**doc, "trace": pushed})
    assert rows[0][7] == 1_796_860_800 - 300 and rows[0][8] == 1_796_860_800 + last + 180
    # a private aircraft under its registration is left out
    assert routes.flights_of({**doc, "trace": with_callsign(flight((45.5, -1.0)), "CSDXA")}) == []
    # first and last seen low in the air, never on the ground: OUT and IN unknown, OFF and ON the ends seen
    air = with_callsign(flight((45.5, -1.0), ground=False), "TAP1234")
    rows = routes.flights_of({**doc, "trace": air})
    assert len(rows) == 1 and rows[0][7] == 0 and rows[0][8] == 0


def test_flights_build(tmp_path):
    from gnss import flights_build
    d = tmp_path / "daily"
    d.mkdir()
    for day in ("2026-12-08", "2026-12-09"):
        doc = {"v": 1, "day": day, "f": [["TAP1234", "CS-TNV", "A320", "LPPT", "EDDM", 1, 2, 0, 0], ["DLH1789", "D-AINA", "A20N", "EDDM", "LPPT", 3, 4, 0, 0]]}
        (d / f"flights-{day}.json.gz").write_bytes(gzip.compress(json.dumps(doc).encode()))
    s = flights_build.build(str(d), str(tmp_path / "site"), window=1)
    assert s == {"days": 1, "rows": 2}
    lp = json.loads((tmp_path / "site" / "f" / "2026-12-09" / "LP.json").read_text())
    assert lp["f"][0][0] == "TAP1234" and not (tmp_path / "site" / "f" / "2026-12-08").exists()
    assert "ODbL" in (tmp_path / "site" / "README.md").read_text()
