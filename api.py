"""
Whale Watch Markets — API + web server
--------------------------------------
Ties the pieces together: serves the website AND a /api/trades feed that the site
reads. The feed is the conflict engine's output.

Data source order:
  1. If the watcher's database has parsed trades, use those (the real feed).
  2. Otherwise fall back to app/seed_trades.json so the site shows data on day one.
Either way, every trade is run through the conflict engine for flags + significance.

build_feed() is a plain function with no web dependency, so it can be tested on its
own (python3 -c "import api; print(api.build_feed())"). Flask is imported only when
actually serving, so the engine wiring can run even before Flask is installed.
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import conflict_engine as ce          # loads its own JSON from the engine/ folder

DB_PATH = os.environ.get("CAPTRACK_DB", "captrack.db")
SEED = os.path.join(ROOT, "app", "seed_trades.json")


def _base_trades():
    """Parsed trades from the watcher DB if present, else the seed file.
    Each returned row uses the site's field names (who, meta, type, tkr, side, amt,
    traded, filed, teaser)."""
    # TODO: when the watcher's PDF parser is populating the `trades` table, read it
    # here and map to these field names. Until then, the seed keeps the site live.
    with open(SEED) as f:
        return json.load(f)


def build_feed():
    """Return (trades, clusters): the site-ready feed enriched by the conflict engine."""
    base = _base_trades()
    eng_in = [{"who": t["who"], "ticker": t["tkr"], "side": t["side"],
               "amount": t["amt"], "traded": t["traded"], "filed": t["filed"]}
              for t in base]
    enriched, clusters = ce.enrich(eng_in, tight=True)

    out = []
    for b, e in zip(base, enriched):
        r = dict(b)
        r["sig"] = e["significance"]
        r["cluster"] = e.get("cluster", False)
        if e["flagged"]:
            r["flag"] = f"Sits on {e['conflict_committee']}, which oversees this stock's sector."
            r["why"] = e["why"]
        else:
            r["flag"] = ""
            r["why"] = ("Part of a convergence cluster." if r["cluster"]
                        else "No committee overlap detected.")
        out.append(r)
    # clusters: {ticker: set(ids)} -> {ticker: count}
    clusters_out = {k: len(v) for k, v in clusters.items()}
    return out, clusters_out


def _serve():
    from flask import Flask, jsonify, send_from_directory
    app = Flask(__name__, static_folder="app", static_url_path="")

    @app.route("/")
    def index():
        return send_from_directory("app", "index.html")

    @app.route("/api/trades")
    def trades():
        feed, clusters = build_feed()
        return jsonify({"trades": feed, "clusters": clusters})

    @app.route("/api/health")
    def health():
        feed, _ = build_feed()
        return jsonify({"status": "ok", "trades": len(feed)})

    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)


if __name__ == "__main__":
    _serve()
