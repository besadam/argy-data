"""Quarterly liquidity refresh: 3-month and 1-month average daily traded value in USD for each
universe share, from data912 daily history (close x volume) converted at each day's CCL.

Writes data/adtv/YYYY-MM-DD.csv and data/adtv/latest.csv.
Usage: python scripts/refresh_adtv.py [--date YYYY-MM-DD]
"""
import argparse
import bisect
import csv
import os
import shutil
import sys
import time

from common import DATA, DATA912_HIST, ccl_series, get_json, today_art, universe


def adtv(rows, ccl, asof, n):
    dates = sorted(ccl)
    vals = []
    for r in sorted((r for r in rows if r.get("date") and r["date"] <= asof), key=lambda r: r["date"])[-n:]:
        i = bisect.bisect_right(dates, r["date"]) - 1
        if i < 0:
            continue
        c, v = float(r.get("c") or 0), float(r.get("v") or 0)
        vals.append(c * v / ccl[dates[i]])
    return (sum(vals) / len(vals) if vals else 0.0), len(vals)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=today_art())
    asof = ap.parse_args().date
    ccl = ccl_series()
    out = []
    for u in universe():
        t = u["ticker"]
        try:
            rows = get_json(DATA912_HIST.format(ticker=t))
            a3, n3 = adtv(rows, ccl, asof, 63)
            a1, _ = adtv(rows, ccl, asof, 20)
            last = max((r["date"] for r in rows if r.get("date") and r["date"] <= asof), default="")
            out.append({"ticker": t, "adtv3m_usd": round(a3), "adtv1m_usd": round(a1), "sessions": n3, "last_trade": last, "thin_20k": int(a3 <= 20000)})
        except Exception as e:
            out.append({"ticker": t, "adtv3m_usd": "", "adtv1m_usd": "", "sessions": 0, "last_trade": "", "thin_20k": "", "error": str(e)[:120]})
        time.sleep(0.3)
    os.makedirs(os.path.join(DATA, "adtv"), exist_ok=True)
    path = os.path.join(DATA, "adtv", f"{asof}.csv")
    cols = ["ticker", "adtv3m_usd", "adtv1m_usd", "sessions", "last_trade", "thin_20k", "error"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in sorted(out, key=lambda r: -(r["adtv3m_usd"] or 0) if r["adtv3m_usd"] != "" else 1):
            w.writerow(r)
    shutil.copyfile(path, os.path.join(DATA, "adtv", "latest.csv"))
    ok = sum(1 for r in out if r["adtv3m_usd"] != "")
    print(f"{asof}: ADTV for {ok} of {len(out)} shares written to {path}. Thin (<= USD 20k): {sum(1 for r in out if r.get('thin_20k') == 1)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
