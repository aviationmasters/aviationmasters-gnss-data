"""
EASA's list of FIRs affected by GNSS jamming or spoofing (page "Global Navigation Satellite System (GNSS) Outages and
Alterations", updated weekly, data powered by Data4Safety). Two HTML tables, "impacted FIRs in the last 7 days on
DD/MM/YYYY" and "... last 30 days ...", columns rank, region, ICAO, name, spoofing, reported (an asterisk when true).
We keep the ICAO code, the name and the two marks; the page itself stays the reference.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser

URL = "https://www.easa.europa.eu/en/domains/air-operations/global-navigation-satellite-system-outages-and-alterations"
ICAO = re.compile(r"^[A-Z]{4}$")
HEAD = re.compile(r"last\s+(7|30)\s+days(?:\s+on\s+(\d{1,2})/(\d{1,2})/(\d{4}))?", re.I)


class _P(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[tuple[str | None, str | None, list[list[str]]]] = []  # (period, date, rows)
        self.period: str | None = None
        self.date: str | None = None
        self.text = ""
        self.depth = 0
        self.rows: list[list[str]] | None = None
        self.row: list[str] | None = None
        self.cell: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.rows = []
        elif tag == "tr" and self.rows is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = ""

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.row is not None and self.cell is not None:
            self.row.append(" ".join(self.cell.split()))
            self.cell = None
        elif tag == "tr" and self.rows is not None and self.row is not None:
            self.rows.append(self.row)
            self.row = None
        elif tag == "table":
            if self.depth == 1 and self.rows is not None:
                self.tables.append((self.period, self.date, self.rows))
                self.rows = None
                self.period = None
            self.depth = max(0, self.depth - 1)

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data
            return
        if self.depth:
            return
        self.text = (self.text + " " + data)[-400:]
        m = None
        for m in HEAD.finditer(self.text):
            pass
        if m:
            self.period = m.group(1)
            if m.group(4):
                self.date = f"{m.group(4)}-{int(m.group(3)):02d}-{int(m.group(2)):02d}"


def parse(html: str) -> dict:
    """{'date': 'YYYY-MM-DD' | None, 'last7': [...], 'last30': [...]}, each item {icao, name, region, spoofing, reported}."""
    p = _P()
    p.feed(html)
    out: dict = {"date": None, "last7": [], "last30": []}
    for period, date, rows in p.tables:
        if not rows:
            continue
        head = [c.lower() for c in rows[0]]
        if "icao" not in head:
            continue
        ix = {k: head.index(k) for k in ("icao", "name", "region", "spoofing", "reported") if k in head}
        items = []
        for r in rows[1:]:
            if len(r) <= ix["icao"]:
                continue
            code = r[ix["icao"]].strip().upper()
            if not ICAO.match(code):
                continue
            get = lambda k: (r[ix[k]].strip() if k in ix and len(r) > ix[k] else "")
            items.append({"icao": code, "name": get("name").title(), "region": get("region"), "spoofing": bool(get("spoofing")), "reported": bool(get("reported"))})
        key = "last30" if period == "30" else "last7"
        if not out[key]:
            out[key] = items
        if date and not out["date"]:
            out["date"] = date
    return out
