# Whale Watch Markets

Everything in one place: the website, the watcher that pulls official filings, and the
conflict engine that flags them. Deploy it once and it runs on its own — no screen open,
no domain required.

## What's here

```
app/index.html          — the website (pulls /api/trades when served, demo data otherwise)
app/logo.png            — the logo
app/seed_trades.json    — starter data so the site shows something on day one
api.py                  — serves the site + the /api/trades feed (runs the engine)
watcher.py              — pulls new filings from official sources, on a schedule
engine/                 — the conflict engine (committee map, rosters, overlap logic)
requirements.txt        — Python dependencies
render.yaml             — one-file deploy config for Render
```

## Run it locally

```bash
pip install -r requirements.txt
python api.py
# open http://localhost:8000  — the site, served with engine-flagged trades
```

Test just the feed logic (no server needed):

```bash
python3 -c "import sys; sys.path.insert(0,'.'); import api; print(api.build_feed())"
python3 engine/conflict_engine.py     # the engine's own demo
```

## Get it actually running (no domain needed)

1. Put this folder in a **GitHub repo** (free).
2. On **render.com**: New ▸ Blueprint ▸ pick the repo. Render reads `render.yaml` and
   deploys the site + the every-5-minute watcher.
3. Render gives you a live URL like **whalewatch-web.onrender.com** — that's your running
   site, shareable immediately. No domain purchase required.
4. A domain is optional and comes later: buy one and point it at the Render service.

Free tier note: the website sleeps when idle (first visit waits ~30s to wake). The
~$7/mo starter plan keeps it always awake. Either way the app genuinely runs.

## How the data flows

```
watcher.py  →  pulls filings to the database (on a schedule)
api.py      →  reads trades (DB, or seed on day one) → runs engine → /api/trades
app/        →  the site fetches /api/trades and shows flagged, scored trades
```

## What's done vs. what's left

**Done and working**
- Website with the paywall + conflict-intelligence UI
- Conflict engine: committee-overlap flags, significance scoring, convergence clusters
- API wiring the engine to the site
- Watcher that pulls the House filing index

**Left to wire (marked TODO in the code)**
- `watcher.py parse_ptr_pdf()` — extract ticker/amount from each filing PDF (then the
  real trades replace the seed automatically)
- `engine/committee_rosters.json` + `ticker_sectors.json` — swap the starters for live
  data (real rosters; a finance API for sectors)
- Senate filings in the watcher
- Accounts + Stripe for real subscriptions (right now the Pro toggle is a demo)

## Before charging money or publishing conflict flags publicly
Form an LLC, add a Terms/Privacy page, and get a one-time lawyer review of the disclaimer
and flag wording — these are statements about real people. Not legal advice; just the
sensible order. A free, flag-free soft-launch to testers needs none of that.
