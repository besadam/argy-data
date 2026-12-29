"""Daily mark for the Argentina equity book: BYMA closes, CCL and MSCI Merval for one date.

Writes data/marks/YYYY-MM-DD.json only for a trading day (the index or the CCL has a print
for that date), so a holiday never produces a mark carrying yesterday's prices.
Usage: python scripts/fetch_marks.py [--date YYYY-MM-DD]
"""
import argparse
import os
import sys
from datetime import datetime, timezone

import iol
from common import DATA, DATA912_LIVE, ccl_series, get_json, merval_series, today_art, universe, write_json


def parse_live(rows, tickers):
    px = {}
    for r in rows or []:
        s, c = r.get("symbol"), r.get("c")
        if s in tickers and c not in (None, 0, 0.0):
            px[s] = round(float(c), 4)
    return px


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=today_art())
    a = ap.parse_args()
    d = a.date
    symbol = os.environ.get("MERVAL_SYMBOL", "M")
    warnings = []

    try:
        ccl = ccl_series()
    except Exception as e:
        ccl = {}
        warnings.append(f"CCL source failed: {e}")
    fx = ccl.get(d)

    try:
        merv = merval_series(symbol)
    except Exception as e:
        merv = {}
        warnings.append(f"Merval source failed: {e}")
    bench = merv.get(d)

    if fx is None and bench is None:
        latest = max(list(ccl) + list(merv), default="none")
        print(f"{d}: no CCL and no Merval print (latest seen {latest}). Not a trading day or not published yet; no mark written.")
        for w in warnings:
            print("WARNING:", w)
        return 0
    if fx is None:
        warnings.append("CCL for this date not published yet; the tracker will carry the previous rate forward.")
    if bench is None:
        warnings.append(f"No Merval close for this date from symbol '{symbol}'.")

    tickers = {u["ticker"] for u in universe()}
    px = {}
    if iol.enabled():
        try:
            px = {r["symbol"]: round(r["c"], 4) for r in iol.live_rows(sorted(tickers))}
        except Exception as e:
            warnings.append(f"IOL prices failed: {e}")
    try:
        for k, v in parse_live(get_json(DATA912_LIVE), tickers).items():
            px.setdefault(k, v)
    except Exception as e:
        warnings.append(f"Price source failed: {e}")
    missing = sorted(tickers - set(px))
    if len(px) < 20:
        warnings.append(f"Only {len(px)} closes received.")

    path = os.path.join(DATA, "marks", f"{d}.json")
    mark = {
        "date": d,
        "fx": fx,
        "bench": bench,
        "px": px,
        "missing": missing,
        "warnings": warnings,
        "sources": {
            "px": "data912.com /live/arg_stocks (field c)",
            "fx": "ArgentinaDatos CCL, venta",
            "bench": f"BYMA free API index history, symbol {symbol}",
        },
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    write_json(path, mark)
    print(f"{d}: wrote {path} with {len(px)} closes, CCL {fx}, Merval {bench}.")
    for w in warnings:
        print("WARNING:", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
