"""
CapTrack watcher
----------------
Polls official U.S. government financial-disclosure sources for newly filed
Periodic Transaction Reports (STOCK Act) and stores them in a local database.

This is the "always-on" engine. It does NOT serve the website — api.py does that.
Run it on a schedule (e.g. every 5 minutes) on a host like Render or Railway.

What works out of the box:
  * HOUSE: the Clerk publishes a yearly ZIP containing an XML index of every
    filing (disclosures-clerk.house.gov). We download it, find new Periodic
    Transaction Reports (type 'P'), and record them. This is official + free.

What is stubbed (left as a clearly-marked TODO):
  * SENATE: the Senate eFD portal requires accepting terms and has no clean
    open index, so it needs either careful scraping or a paid aggregator.
  * PDF PARSING: individual House PTRs are PDFs (some scanned). Pulling the
    exact ticker/amount/buy-sell out of each PDF is a separate step; we record
    the filing + link first, then enrich. See parse_ptr_pdf() stub.

Nothing here touches anyone's brokerage account or places any trade. It only
reads public filings.
"""

import io
import os
import sqlite3
import zipfile
import datetime as dt
import xml.etree.ElementTree as ET

import requests

DB_PATH = os.environ.get("CAPTRACK_DB", "captrack.db")
HOUSE_YEAR = dt.date.today().year
# Official House financial disclosure download (yearly ZIP with an XML index).
HOUSE_ZIP_URL = f"https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{HOUSE_YEAR}FD.zip"
USER_AGENT = "CapTrack/0.1 (research tool; contact: you@example.com)"


# ----------------------------------------------------------------------------- DB
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS filings (
                id            TEXT PRIMARY KEY,   -- unique per filing (docID)
                chamber       TEXT,               -- house | senate | exec
                official      TEXT,
                state_dst     TEXT,
                filing_type   TEXT,               -- P = periodic transaction report
                filed_date    TEXT,               -- YYYY-MM-DD
                source_url    TEXT,               -- link to the official PDF/filing
                first_seen    TEXT,               -- when WE caught it (UTC ISO)
                parsed        INTEGER DEFAULT 0   -- 1 once trade details extracted
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS trades (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filing_id   TEXT,
                ticker      TEXT,
                asset       TEXT,
                side        TEXT,                 -- buy | sell | exchange
                amount_low  INTEGER,
                amount_high INTEGER,
                trade_date  TEXT,
                owner       TEXT,                 -- self | spouse | child | joint
                FOREIGN KEY (filing_id) REFERENCES filings(id)
            )
            """
        )


# ---------------------------------------------------------------------- HOUSE poll
def poll_house():
    """Download the House yearly index and insert any filings we haven't seen.
    Returns the number of NEW filings recorded."""
    headers = {"User-Agent": USER_AGENT}
    resp = requests.get(HOUSE_ZIP_URL, headers=headers, timeout=60)
    resp.raise_for_status()

    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    # The ZIP contains an XML index named like "2026FD.xml".
    xml_name = next(n for n in zf.namelist() if n.lower().endswith(".xml"))
    root = ET.fromstring(zf.read(xml_name))

    new_count = 0
    now = dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"
    with db() as conn:
        for m in root.findall("Member"):
            def g(tag):
                el = m.find(tag)
                return el.text.strip() if el is not None and el.text else ""

            filing_type = g("FilingType")      # 'P' = periodic transaction report
            if filing_type != "P":
                continue                        # only want trade reports

            doc_id = g("DocID")
            if not doc_id:
                continue

            first = g("First")
            last = g("Last")
            official = f"{g('Prefix')} {first} {last}".strip()
            state_dst = g("StateDst")
            filed = g("FilingDate")             # often M/D/YYYY -> normalize
            try:
                filed_iso = dt.datetime.strptime(filed, "%m/%d/%Y").date().isoformat()
            except ValueError:
                filed_iso = filed

            source_url = (
                f"https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/"
                f"{HOUSE_YEAR}/{doc_id}.pdf"
            )

            cur = conn.execute("SELECT 1 FROM filings WHERE id = ?", (doc_id,))
            if cur.fetchone():
                continue                        # already have it

            conn.execute(
                """INSERT INTO filings
                   (id, chamber, official, state_dst, filing_type,
                    filed_date, source_url, first_seen, parsed)
                   VALUES (?,?,?,?,?,?,?,?,0)""",
                (doc_id, "house", official, state_dst, filing_type,
                 filed_iso, source_url, now),
            )
            new_count += 1
    return new_count


# -------------------------------------------------------------- SENATE poll (TODO)
def poll_senate():
    """TODO: Senate eFD has no clean open index. Two real options:
       1. Scrape https://efdsearch.senate.gov/ after accepting its terms
          (session cookie + CSRF token + search POST, then parse result rows).
       2. Use a paid aggregator (e.g. Quiver Quantitative) that already does it.
    Left unimplemented so the House path works today without blocking you."""
    return 0


# --------------------------------------------------------------- PDF parse (TODO)
def parse_ptr_pdf(source_url):
    """TODO: download the PTR PDF and extract rows (ticker, side, amount, date).
    Digital PDFs: use pdfplumber. Scanned PDFs: OCR with pytesseract first.
    For launch you can display the filing + official link immediately and run
    this enrichment as a second pass."""
    return []


# ------------------------------------------------------------------------- runner
def run_once():
    init_db()
    total = 0
    try:
        n = poll_house()
        print(f"[house] {n} new filings")
        total += n
    except Exception as e:
        print(f"[house] error: {e}")
    try:
        total += poll_senate()
    except Exception as e:
        print(f"[senate] error: {e}")
    print(f"[done] {total} new filings at {dt.datetime.utcnow().isoformat()}Z")
    return total


if __name__ == "__main__":
    run_once()
