"""Synthetic day in the readsb trace format: a jammed area over the Baltic, clean traffic elsewhere."""
import gzip
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from gnss import easa, firs, grid  # noqa: E402


def trace(hex_, points):
    """points: (lat, lon, alt, nacp | None, kind)"""
    t = []
    for i, (lat, lon, alt, nacp, kind) in enumerate(points):
        det = {"nac_p": nacp, "nic": 8} if nacp is not None else None
        t.append([i * 30.0, lat, lon, alt, 450.0, 90.0, 0, 0, det, kind, alt, 0, 250, 0])
    return {"icao": hex_, "timestamp": 1765000000, "trace": t}


def make_tar(traces):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for i, doc in enumerate(traces):
            raw = gzip.compress(json.dumps(doc).encode())
            info = tarfile.TarInfo(f"./traces/{i % 100:02d}/trace_full_{doc['icao']}.json")
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
        hm = b"x" * 100
        info = tarfile.TarInfo("./heatmap/00.bin.ttf")
        info.size = len(hm)
        tar.addfile(info, io.BytesIO(hm))
    return buf.getvalue()


def day():
    out = []
    # 40 jets cross the Baltic: good over Sweden, degraded over the jammed square near Kaliningrad
    for i in range(40):
        out.append(trace(f"a{i:05x}", [(57.2, 15.2, 36000, 9, "adsb_icao"), (55.2, 19.7, 36000, 4 if i % 2 == 0 else 9, "adsb_icao"), (55.2, 19.8, 36000, None, "adsb_icao")]))
    # 30 jets over Portugal, all good
    for i in range(30):
        out.append(trace(f"b{i:05x}", [(38.7, -9.1, 3000, 10, "adsb_icao"), (39.2, -8.4, 30000, 10, "adsb_icao")]))
    # an old aircraft that never reports a good NACp: not counted anywhere
    out.append(trace("c00001", [(38.7, -9.1, 3000, 5, "adsb_icao"), (39.2, -8.4, 9000, 5, "adsb_icao")]))
    # MLAT and ground positions are ignored
    out.append(trace("d00001", [(38.7, -9.1, "ground", 3, "adsb_icao"), (39.2, -8.4, 30000, 3, "mlat"), (40.0, -8.0, 30000, 10, "adsb_icao")]))
    return out


def test_grid():
    g = grid.grid_of(grid.trace_blobs(io.BytesIO(make_tar(day()))))
    assert g.files == 72 and g.aircraft == 72
    assert g.counted == 71  # c00001 never good; d00001 counted once for its good square
    baltic = grid.bin_of(55.2, 19.7)
    assert g.bad[baltic] == 20 and g.good[baltic] == 20
    assert 0.47 < grid.share(g.good[baltic], g.bad[baltic]) < 0.48
    pt = grid.bin_of(39.2, -8.4)
    assert g.bad.get(pt, 0) == 0 and g.good[pt] == 30  # MLAT 3 ignored, the old aircraft ignored
    assert grid.share(0, 1) == 0.0


def test_parallel_and_stream():
    blob = make_tar(day())
    chunks = [blob[i:i + 7777] for i in range(0, len(blob), 7777)]
    g = grid.grid_parallel(grid.bytes_stream(chunks), workers=2, chunk=10)
    assert g.counted == 71 and g.bad[grid.bin_of(55.2, 19.7)] == 20


def test_bins():
    assert grid.bin_of(-90, -180) == (0, 0)
    assert grid.bin_of(89.99, 179.99) == (359, 719)
    assert grid.bin_of(90, 180) == (359, 0)


HTML = """<html><body><h2>impacted FIRs in the last 7 days on 14/10/2026</h2><h3>src: ads-b data and reports</h3>
<table><tr><th>rank</th><th>region</th><th>ICAO</th><th>name</th><th>spoofing</th><th>reported</th></tr>
<tr><td>1</td><td>EUR</td><td>LTAA</td><td>ANKARA</td><td>*</td><td>*</td></tr>
<tr><td>2</td><td>EUR</td><td>LRBB</td><td>BUCURESTI</td><td></td><td>*</td></tr></table>
<h2>impacted FIRs in the last 30 days on 14/10/2026</h2>
<table><tr><th>rank</th><th>region</th><th>ICAO</th><th>name</th><th>spoofing</th><th>reported</th></tr>
<tr><td>1</td><td>EUR</td><td>EETT</td><td>TALLINN</td><td></td><td>*</td></tr></table></body></html>"""


def test_easa():
    e = easa.parse(HTML)
    assert e["date"] == "2026-10-14"
    assert e["last7"] == [{"icao": "LTAA", "name": "Ankara", "region": "EUR", "spoofing": True, "reported": True},
                          {"icao": "LRBB", "name": "Bucuresti", "region": "EUR", "spoofing": False, "reported": True}]
    assert [x["icao"] for x in e["last30"]] == ["EETT"]


def test_firs():
    sq = [[0, 0], [0, 0.001], [0, 1], [1, 1], [1, 0], [0, 0]]
    geo = {"features": [{"properties": {"id": "LPPC"}, "geometry": {"type": "MultiPolygon", "coordinates": [[sq]]}},
                        {"properties": {"id": "LPPC-E"}, "geometry": {"type": "MultiPolygon", "coordinates": [[sq]]}},
                        {"properties": {"id": "ADR"}, "geometry": {"type": "MultiPolygon", "coordinates": [[sq]]}}]}
    out = firs.build(geo)
    assert [k for k, _ in out] == ["LPPC"]
    assert out[0][1][0] == [0, 0, 0, 1, 1, 1, 1, 0, 0, 0]


def test_run_end_to_end():
    with tempfile.TemporaryDirectory() as d:
        tar = os.path.join(d, "day.tar")
        open(tar, "wb").write(make_tar(day()))
        html = os.path.join(d, "e.html")
        open(html, "w").write(HTML)
        geo = os.path.join(d, "b.geojson")
        json.dump({"features": [{"properties": {"id": "EYVL"}, "geometry": {"type": "MultiPolygon", "coordinates": [[[[20, 53], [27, 53], [27, 57], [20, 57], [20, 53]]]]}}]}, open(geo, "w"))
        apt = os.path.join(d, "airports.csv")
        open(apt, "w").write("type,ident,icao_code,gps_code,latitude_deg,longitude_deg\nlarge_airport,LPPT,LPPT,LPPT,38.78,-9.13\n")
        root = os.path.join(os.path.dirname(__file__), "..")
        r = subprocess.run([sys.executable, "-m", "gnss.run", "--day", "2026-12-06", "--out", d, "--tar", tar, "--easa-html", html, "--firs-geojson", geo, "--airports-csv", apt, "--min-aircraft", "10", "--workers", "1"], cwd=root, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        doc = json.loads(gzip.decompress(open(os.path.join(d, "gnss-latest.json.gz"), "rb").read()))
        assert doc["day"] == "2026-12-06" and doc["stats"]["counted"] == 71
        r_, c_ = grid.bin_of(55.2, 19.7)
        assert [r_, c_, 20, 20] in doc["cells"]
        assert doc["easa"]["last7"][0]["icao"] == "LTAA"
        f = json.loads(gzip.decompress(open(os.path.join(d, "firs.json.gz"), "rb").read()))
        assert f["firs"][0][0] == "EYVL"
        rt = json.loads(gzip.decompress(open(os.path.join(d, "routes-2026-12-06.json.gz"), "rb").read()))
        assert rt["day"] == "2026-12-06" and rt["pairs"] == {}  # none of these aircraft took off and landed
