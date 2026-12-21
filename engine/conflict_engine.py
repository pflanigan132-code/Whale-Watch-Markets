"""
Whale Watch Markets — conflict engine
--------------------------------------
Turns a raw disclosed trade into a flagged, scored, "why it matters" trade.

Reads three files:
  committee_sector_map.json  — which committees oversee which sectors (built by hand)
  committee_rosters.json     — which officials sit on which committees
  ticker_sectors.json        — which sector/industry each ticker belongs to (cache)

It touches no network and places no trades. It only analyzes public disclosures.

IMPORTANT ON WORDING: a flag states a public overlap of jurisdiction and holdings.
It is NOT an accusation of insider trading or any crime. Keep every generated
string factual. See build_why().
"""

import json
import os
import re
import datetime as dt
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))


def load_json(name):
    with open(os.path.join(HERE, name)) as f:
        return json.load(f)


# ----------------------------------------------------------------- name matching
def normalize_name(name):
    """Lowercase, strip titles/punctuation so filing spellings collapse together."""
    n = name.lower()
    n = re.sub(r"\b(sen|senator|rep|representative|mr|mrs|ms|dr|hon)\.?\b", "", n)
    n = re.sub(r"[^a-z\s]", " ", n)       # drop punctuation, middle initials' dots
    n = re.sub(r"\s+", " ", n).strip()
    return n


def build_name_index(rosters):
    """Map every alias (normalized) -> canonical official id."""
    idx = {}
    for oid, rec in rosters["officials"].items():
        idx[normalize_name(rec["display"])] = oid
        for a in rec.get("aliases", []):
            idx[normalize_name(a)] = oid
    return idx


def match_official(name, name_index):
    """Return canonical id for a filing name, or None if unmatched."""
    key = normalize_name(name)
    if key in name_index:
        return name_index[key]
    # loose fallback: last name + first name tokens overlap
    toks = set(key.split())
    for k, oid in name_index.items():
        if toks and toks.issubset(set(k.split())):
            return oid
    return None


# ----------------------------------------------------------------- sector lookup
def get_sector(ticker, ticker_cache, live_lookup=None):
    """Return {'sector','industry'} for a ticker.
    live_lookup(ticker) -> dict can be passed to hit a real finance API; result
    should be cached back into ticker_sectors.json by the caller."""
    t = (ticker or "").upper().strip()
    if t in ticker_cache["tickers"]:
        return ticker_cache["tickers"][t]
    if live_lookup:
        got = live_lookup(t)
        if got:
            return got
    return None   # unknown ticker (e.g. a bond/ETF description) -> can't classify


# ----------------------------------------------------------------- overlap check
def committee_overlap(committee_names, sector_info, cmap, tight=True):
    """Return the first (committee, reason) that oversees this stock's sector.
    tight=True  -> require an industry_keyword match (high confidence)
    tight=False -> also allow a broad sector match (more volume, more noise)"""
    if not sector_info:
        return None
    sector = (sector_info.get("sector") or "").lower()
    industry = (sector_info.get("industry") or "").lower()
    by_name = {c["committee"]: c for c in cmap["committees"]}

    for cn in committee_names:
        c = by_name.get(cn)
        if not c:
            continue
        # tight: narrow industry keyword appears in the stock's industry/sector text
        for kw in c.get("industry_keywords", []):
            if kw.lower() in industry or kw.lower() in sector:
                return (cn, c["plain"], "industry")
        if not tight:
            for s in c.get("sectors", []):
                if s.lower() == sector:
                    return (cn, c["plain"], "sector")
    return None


# ----------------------------------------------------------------- why-it-matters
def build_why(official_display, committee, side, ticker, sector_info):
    """Factual, non-accusatory explanation line."""
    industry = (sector_info.get("industry") or sector_info.get("sector") or "").lower()
    verb = {"buy": "bought", "sell": "sold"}.get(side, "traded")
    return (f"On {committee}, which oversees {industry}; "
            f"{verb} {ticker} ({industry}).")


# ----------------------------------------------------------------- convergence
def detect_convergence(trades, window_days=14, min_officials=3):
    """Return {ticker: set(official_ids)} for tickers traded by >= min_officials
    distinct officials within any window_days span."""
    by_ticker = defaultdict(list)
    for t in trades:
        if t.get("_official_id") and t.get("ticker"):
            by_ticker[t["ticker"].upper()].append(t)
    clusters = {}
    for ticker, rows in by_ticker.items():
        rows = sorted(rows, key=lambda r: r["traded"])
        for i, anchor in enumerate(rows):
            a0 = dt.date.fromisoformat(anchor["traded"])
            who = set()
            for r in rows[i:]:
                if (dt.date.fromisoformat(r["traded"]) - a0).days <= window_days:
                    who.add(r["_official_id"])
            if len(who) >= min_officials:
                clusters[ticker] = who
                break
    return clusters


# ----------------------------------------------------------------- scoring
def score(trade, is_conflict, in_cluster):
    pts = 0
    if is_conflict:
        pts += 1
    if _large_amount(trade.get("amount", "")):
        pts += 1
    if in_cluster:
        pts += 1
    if pts >= 3:
        return "high"
    if pts == 2:
        return "notable"
    return "routine"


def _large_amount(amount_str):
    """True if the disclosed range reaches $50K+ (reads the high end of the range)."""
    nums = [int(x.replace(",", "")) for x in re.findall(r"[\d,]+", amount_str)]
    return bool(nums) and max(nums) >= 50000


# ----------------------------------------------------------------- main enrich
def enrich(trades, tight=True, live_lookup=None):
    cmap = load_json("committee_sector_map.json")
    rosters = load_json("committee_rosters.json")
    ticker_cache = load_json("ticker_sectors.json")
    name_index = build_name_index(rosters)

    # 1. resolve officials + sectors
    for t in trades:
        oid = match_official(t["who"], name_index)
        t["_official_id"] = oid
        t["_committees"] = rosters["officials"][oid]["committees"] if oid else []
        t["_sector"] = get_sector(t.get("ticker"), ticker_cache, live_lookup)

    # 2. convergence (needs all trades together)
    clusters = detect_convergence(trades)

    # 3. per-trade flag + why + score
    out = []
    for t in trades:
        in_cluster = t.get("ticker", "").upper() in clusters and t.get("_official_id") in clusters[t["ticker"].upper()]
        overlap = committee_overlap(t["_committees"], t["_sector"], cmap, tight=tight)
        is_conflict = overlap is not None
        rec = dict(t)
        rec["flagged"] = is_conflict
        if is_conflict:
            cn, plain, how = overlap
            rec["conflict_committee"] = cn
            rec["why"] = build_why(t["who"], cn, t.get("side"), t.get("ticker"), t["_sector"])
            rec["match_type"] = how
        rec["cluster"] = in_cluster
        rec["significance"] = score(t, is_conflict, in_cluster)
        # strip internal fields before returning
        for k in ("_official_id", "_committees", "_sector"):
            rec.pop(k, None)
        out.append(rec)
    return out, clusters


# ----------------------------------------------------------------- demo
if __name__ == "__main__":
    trades = load_json("sample_trades.json")
    enriched, clusters = enrich(trades, tight=True)

    print(f"\n=== {len(enriched)} trades analyzed ===")
    flagged = [t for t in enriched if t["flagged"]]
    print(f"{len(flagged)} flagged as committee conflicts · "
          f"{len(clusters)} convergence cluster(s): "
          f"{', '.join(f'{k} ({len(v)} officials)' for k, v in clusters.items()) or 'none'}\n")

    for t in sorted(enriched, key=lambda x: {"high": 0, "notable": 1, "routine": 2}[x["significance"]]):
        tag = "⚠ FLAG" if t["flagged"] else "      "
        print(f"{tag} [{t['significance']:<7}] {t['who']:<28} {t.get('ticker',''):<6} {t['side']:<4} {t.get('amount','')}")
        if t["flagged"]:
            print(f"            └ {t['why']}")
