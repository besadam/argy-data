"""Last prices from the IOL (InvertirOnline) API, in the same shape as the data912 feed.

Read-only: this module only logs in and reads quotes. It never calls an order endpoint.
Credentials come from the environment (GitHub secrets IOL_USER and IOL_PASS) and are never printed.
Docs: https://developers.iolinversiones.com
"""
import os
import time

import requests

API = "https://api.iolinversiones.com"
TERM = os.environ.get("IOL_TERM", "T1")  # BYMA shares settle T+1 by default


class IolError(RuntimeError):
    pass


def enabled():
    return bool(os.environ.get("IOL_USER") and os.environ.get("IOL_PASS"))


_TOK = {}


def _token():
    if _TOK.get("t") and time.time() - _TOK["at"] < 600:
        return _TOK["t"]
    r = requests.post(f"{API}/auth/token", timeout=30, json={
        "grant_type": "password", "username": os.environ["IOL_USER"], "password": os.environ["IOL_PASS"]})
    if r.status_code != 200:
        raise IolError(f"login failed with status {r.status_code}")  # body not printed on purpose
    tok = (r.json().get("data") or {}).get("access_token")
    if not tok:
        raise IolError("login returned no token")
    _TOK.update(t=tok, at=time.time())
    return tok


def _get(path, tok, **params):
    last = None
    for i in range(3):
        try:
            r = requests.get(f"{API}{path}", params=params, timeout=45, headers={"Authorization": f"Bearer {tok}"})
            if r.status_code == 200:
                return r.json()
            last = f"status {r.status_code}"
            if r.status_code in (400, 401, 403, 404):
                break
        except requests.RequestException as e:
            last = type(e).__name__
        time.sleep(2 * (i + 1))
    raise IolError(f"GET {path} failed ({last})")


def live_rows(tickers):
    """[{symbol, c, v, pct_change}] for the tickers found, from the share panels of the screener."""
    want, tok = set(tickers), _token()
    types = _get("/broker/assets/types", tok, country="AR").get("data") or []
    share = [t["id"] for t in types if "accion" in (str(t.get("id")) + str(t.get("name"))).lower()]
    if not share:
        raise IolError(f"no share asset type among {[t.get('id') for t in types]}")
    out, calls = {}, 2
    for at in share:
        panels = _get("/broker/assets/panels", tok, country="AR", asset_type=at).get("data") or []
        print(f"IOL panels for {at}: {[p.get('id') for p in panels]}")
        for p in panels:
            try:
                items = _get("/broker/market-data/screener", tok, country="AR", asset_type=at, panel=p["id"], term=TERM).get("data") or []
            except IolError as e:
                print(f"WARNING: IOL panel {p.get('id')}: {e}")
                continue
            calls += 1
            for it in items:
                ins, q = it.get("instrument") or {}, it.get("quotes") or {}
                s, last = ins.get("symbol"), q.get("last")
                if s in want and s not in out and isinstance(last, (int, float)) and last > 0 and (ins.get("currency") in (None, "ARS", "peso_Argentino")):
                    out[s] = {"symbol": s, "c": float(last), "v": float(q.get("volume") or 0), "pct_change": q.get("change_percent")}
    # Names outside the share panels (ETFs such as MERV): one quote call each, a few at most.
    for s in sorted(want - set(out))[:8]:
        try:
            d = _get(f"/broker/market-data/{s}/quote", tok, market="BCBA", term=TERM).get("data") or {}
            calls += 1
            last = (d.get("prices") or {}).get("current")
            if isinstance(last, (int, float)) and last > 0:
                out[s] = {"symbol": s, "c": float(last), "v": float((d.get("volume") or {}).get("shares") or 0),
                          "pct_change": (d.get("change") or {}).get("percent")}
        except IolError as e:
            print(f"WARNING: IOL quote {s}: {e}")
    print(f"IOL: {len(out)} of {len(want)} prices in {calls} calls")
    return list(out.values())


def history(symbol, start, end):
    """{date: close} of daily bars between two ISO dates, for names the free history lacks."""
    d = _get(f"/broker/market-data/{symbol}/bars", _token(), market="BCBA",
             **{"from": f"{start} 00:00:00", "to": f"{end} 23:59:59"}).get("data") or {}
    out = {}
    for b in d.get("bars") or []:
        day, c = str(b.get("datetime") or "")[:10], b.get("close")
        if len(day) == 10 and isinstance(c, (int, float)) and c > 0:
            out[day] = float(c)
    return out
