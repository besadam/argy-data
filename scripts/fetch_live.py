"""Intraday snapshot: last prices, CCL, index, and reference closes for period returns.

Writes data/live/latest.json = {"quotes": {...}, "refs": {...}}. Prices are never estimated:
a share without a price today is listed in quotes.pd with the date of the price shown.
"""
import calendar
import iol
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone

from common import DATA, DATA912_HIST, DATA912_LIVE, ccl_series, get_json, index_live, merval_series, today_art, universe, write_json

CCL_LIVE = "https://dolarapi.com/v1/dolares/contadoconliqui"
PATH = os.path.join(DATA, "live", "latest.json")
RATIOS = (2, 3, 4, 5, 10, 20, 25, 50, 100)


def months_back(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 - n, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def split_adjust(s):
    """Rebase closes before a clean N:1 split. Returns (series, [notes]). Other big jumps are only noted."""
    days, out, notes, f = sorted(s), {}, [], 1.0
    for i in range(len(days) - 1, -1, -1):
        out[days[i]] = s[days[i]] / f
        if i and s[days[i]] > 0:
            r = s[days[i - 1]] / s[days[i]]
            if r > 1.8:
                n = next((n for n in RATIOS if abs(r / n - 1) < 0.12), None)
                if n:
                    f *= n
                    notes.append(f"{n}:1 on {days[i]}")
                else:
                    notes.append(f"unexplained drop on {days[i]}, not adjusted")
    return out, notes


def refs_for(s, today):
    """Reference [date, close] per horizon, from sessions strictly before today."""
    days = [d for d in sorted(s) if d < today and s[d] > 0]
    if not days:
        return {}
    t = date.fromisoformat(today)

    def upto(x):
        c = [d for d in days if d <= x.isoformat()]
        return [c[-1], round(s[c[-1]], 4)] if c else None

    out = {
        "d1": [days[-1], round(s[days[-1]], 4)],
        "d5": [days[-5], round(s[days[-5]], 4)] if len(days) >= 5 else None,
        "m1": upto(months_back(t, 1)), "m3": upto(months_back(t, 3)),
        "ytd": upto(date(t.year - 1, 12, 31)), "y1": upto(months_back(t, 12)),
    }
    return {k: v for k, v in out.items() if v}


def on_or_before(s, d):
    c = [x for x in s if x <= d]
    return s[max(c)] if c else None


def build_refs(today, ccl, tickers, old):
    rows, splits = {}, {}
    start = (date.fromisoformat(today) - timedelta(days=400)).isoformat()
    try:
        r = refs_for(merval_series(os.environ.get("MERVAL_SYMBOL", "M"), days=400), today)
        if r:
            rows["MERVAL"] = r
    except Exception as e:
        print("WARNING: index history failed:", e)
    for t in tickers:
        try:
            raw = get_json(DATA912_HIST.format(ticker=t))
            if isinstance(raw, list):
                s = {r["date"]: float(r["c"]) for r in raw
                     if r.get("date", "") >= start and r.get("c")}
            elif iol.enabled():
                s = iol.history(t, start, today)
                print(f"History for {t} from IOL: {len(s)} days")
                if not s:
                    continue
            else:
                print(f"WARNING: no history for {t} at the source")
                continue
            s, notes = split_adjust(s)
            rows[t] = refs_for(s, today)
            if notes:
                splits[t] = "; ".join(notes)
        except Exception as e:
            print(f"WARNING: history failed for {t}: {e}")
            if t in old.get("rows", {}):
                rows[t] = old["rows"][t]
        time.sleep(0.3)
    base = rows.get("MERVAL") or rows.get("GGAL") or {}
    fx = {h: [d, on_or_before(ccl, d)] for h, (d, _) in base.items() if on_or_before(ccl, d)}
    return {"asof": today, "built_at": now(), "source": "data912 closes; BYMA index; ArgentinaDatos CCL",
            "fx": fx, "rows": rows, "splits": splits}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def main():
    today = today_art()
    if date.fromisoformat(today).weekday() > 4:
        print("Weekend, nothing written.")
        return 0
    prev = {}
    if os.path.exists(PATH):
        with open(PATH, encoding="utf-8") as f:
            prev = json.load(f)
    tickers = [u["ticker"] for u in universe()]
    live, src = {}, "data912"
    if iol.enabled():
        try:
            live = {r["symbol"]: r for r in iol.live_rows(tickers)}
            src = "IOL"
        except Exception as e:  # any IOL problem: fall back to the free feed
            print(f"WARNING: IOL feed failed ({e}); using data912")
            live = {}
    if len(live) < 20:
        src = "data912"
    # data912 fills whatever IOL did not return (or everything, without IOL)
    try:
        for r in get_json(DATA912_LIVE):
            if r.get("symbol") in set(tickers) and r.get("c") and r["symbol"] not in live:
                live[r["symbol"]] = r
    except Exception as e:
        print(f"WARNING: data912 live feed failed ({e})")
    print(f"Price source: {src}")
    if len(live) < 20:
        print(f"ERROR: only {len(live)} prices received, nothing written.")
        return 1
    idx = {}
    try:
        idx = merval_series(os.environ.get("MERVAL_SYMBOL", "M"), days=10)
    except Exception as e:
        print("WARNING: index failed:", e)

    try:
        board = index_live(os.environ.get("INDEX_BOARD_SYMBOL", "MMSCI"))
    except Exception as e:
        board = None
        print("WARNING: index board failed:", e)

    refs = prev.get("refs") or {}
    if refs.get("asof") != today or "MERVAL" not in refs.get("rows", {}):
        refs = build_refs(today, ccl_series(), tickers, refs)
    else:
        # a name added during the day, or one that failed this morning: fill only what is missing
        lack = [t for t in tickers if t not in refs.get("rows", {}) and t in live]
        if lack and iol.enabled():
            start = (date.fromisoformat(today) - timedelta(days=400)).isoformat()
            for t in lack[:10]:
                try:
                    s, _ = split_adjust(iol.history(t, start, today))
                    r = refs_for(s, today) if s else None
                    if r:
                        refs["rows"][t] = r
                        print(f"Added reference prices for {t} from IOL")
                except Exception as e:
                    print(f"WARNING: IOL history for {t}: {e}")

    # The price feed carries no date. Trust it as today's only if the index printed today,
    # or if most prices differ from the last reference close (a holiday repeats them all).
    d1 = {t: refs["rows"].get(t, {}).get("d1") for t in live}
    moved = sum(1 for t in live if d1[t] and abs(float(live[t]["c"]) - d1[t][1]) > 1e-6)
    if today not in idx and moved < 0.4 * len(live):
        print(f"No sign of trading on {today} ({moved} prices moved, no index print). Nothing written.")
        return 0
    try:
        fx = float(get_json(CCL_LIVE)["venta"])
    except Exception as e:
        print("WARNING: live CCL failed:", e)
        fx = (refs["fx"].get("d1") or [None, None])[1]

    px, chg, pd = {}, {}, {}
    for t, r in live.items():
        px[t] = float(r["c"])
        if float(r.get("v") or 0) > 0:
            if r.get("pct_change") is not None:
                chg[t] = float(r["pct_change"])
        else:
            pd[t] = d1[t][0] if d1[t] else None
    note, pq = [], prev.get("quotes") or {}
    # The board also has no date, so use it only once shares have clearly moved today (checked above)
    # and only if its previous close matches the last close in the history.
    past = {d: v for d, v in idx.items() if d < today}
    ref = past[max(past)] if past else None
    if board and today not in idx and ref and board[1] and abs(board[1] / ref - 1) < 0.002:
        px["MERVAL"] = board[0]
        chg["MERVAL"] = round((board[0] / board[1] - 1) * 100, 2)
    elif today not in idx and pq.get("date") == today and "MERVAL" in pq.get("chg", {}):
        px["MERVAL"], chg["MERVAL"] = pq["px"]["MERVAL"], pq["chg"]["MERVAL"]
        note.append("index level is from an earlier update today")
    elif idx:
        last = max(idx)
        px["MERVAL"] = idx[last]
        if last != today:
            pd["MERVAL"] = last
            note.append(f"index still at the {last} close")
    else:
        note.append("no index level from the source")
    if pd:
        n = len([t for t in pd if t != "MERVAL"])
        if n:
            note.append(f"{n} shares have not traded today")
    q = {"at": now(), "date": today, "fx": fx, "px": px, "chg": chg, "pd": pd}
    if note:
        q["note"] = ("; ".join(note) + ".").capitalize()
    write_json(PATH, {"quotes": q, "refs": refs})
    print(f"{today}: {len(px)} prices, {len(chg)} traded today, CCL {fx}, index {px.get('MERVAL')}, refs {len(refs['rows'])} rows.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
