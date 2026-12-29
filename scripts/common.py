"""Shared helpers for the Argentina equity book data feed."""
import csv
import json
import os
import ssl
import tempfile
import time
import urllib.request
from datetime import datetime, timezone, timedelta

import certifi
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
ART = timezone(timedelta(hours=-3))  # Buenos Aires, no daylight saving

DATA912_LIVE = "https://data912.com/live/arg_stocks"
DATA912_HIST = "https://data912.com/historical/stocks/{ticker}"
CCL_URL = "https://api.argentinadatos.com/v1/cotizaciones/dolares/contadoconliqui"
BYMA_BASE = "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free"
BYMA_INDEX_HIST = BYMA_BASE + "/chart/index-historical-series/history"

UA = {"User-Agent": "argy-book-data/1.0 (+github actions)"}
_bundle = None


def today_art():
    return datetime.now(ART).strftime("%Y-%m-%d")


def universe():
    with open(os.path.join(DATA, "universe.csv"), newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f)]


def _bundle_with_intermediate(host):
    """Some servers (BYMA) omit their intermediate certificate. Fetch it from the leaf
    certificate's AIA 'CA Issuers' URL and add it to certifi's roots, so TLS stays verified."""
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.x509.oid import AuthorityInformationAccessOID, ExtensionOID

    pem = ssl.get_server_certificate((host, 443))
    leaf = x509.load_pem_x509_certificate(pem.encode())
    aia = leaf.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_INFORMATION_ACCESS).value
    urls = [d.access_location.value for d in aia if d.access_method == AuthorityInformationAccessOID.CA_ISSUERS]
    if not urls:
        raise RuntimeError(f"No CA Issuers URL for {host}")
    with urllib.request.urlopen(urls[0], timeout=30) as r:
        raw = r.read()
    try:
        inter = x509.load_der_x509_certificate(raw)
    except ValueError:
        inter = x509.load_pem_x509_certificate(raw)
    path = os.path.join(tempfile.gettempdir(), "ca_plus_intermediate.pem")
    with open(certifi.where(), "rb") as a, open(path, "wb") as b:
        b.write(a.read())
        b.write(b"\n" + inter.public_bytes(serialization.Encoding.PEM))
    return path


def get_json(url, params=None, tries=3):
    """GET with retries. Keeps TLS verification on; repairs a missing intermediate if needed."""
    global _bundle
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=60, verify=_bundle or certifi.where())
            r.raise_for_status()
            return r.json()
        except requests.exceptions.SSLError as e:
            last = e
            if _bundle is None:
                host = url.split("/")[2]
                _bundle = _bundle_with_intermediate(host)
                continue
        except Exception as e:  # network blips, 5xx
            last = e
        time.sleep(3 * (i + 1))
    raise RuntimeError(f"GET failed: {url} ({last})")


def ccl_series():
    """Daily CCL closes, {date: rate}, using the 'venta' side."""
    out = {}
    for r in get_json(CCL_URL):
        v = r.get("venta") or r.get("compra")
        if r.get("fecha") and v:
            out[r["fecha"]] = float(v)
    return out


def merval_series(symbol, days=40):
    """MSCI Merval daily closes from BYMA's free index-history endpoint, {date: close}."""
    now = int(time.time())
    j = get_json(BYMA_INDEX_HIST, params={"symbol": symbol, "resolution": "D", "from": now - days * 86400, "to": now})
    out = {}
    if isinstance(j, dict) and "t" in j:  # TradingView-style {t:[...], c:[...]}
        for ts, close in zip(j.get("t") or [], j.get("c") or []):
            if close:
                out[datetime.fromtimestamp(int(ts), ART).strftime("%Y-%m-%d")] = float(close)
        return rebase_index(out)
    rows = j.get("data", j) if isinstance(j, dict) else j
    for r in rows or []:  # list of records, whatever the field names
        d = r.get("date") or r.get("fecha") or r.get("tradeDate")
        c = r.get("close") or r.get("c") or r.get("cierre") or r.get("closingPrice")
        if d and c:
            out[str(d)[:10]] = float(c)
    return rebase_index(out)


# MSCI took over the index on 19 Oct 2026 and its level was rebased. BYMA's history keeps the old
# scale before that. The factor is old level / rebased level, equal on two dates against Rava's
# rebased series (2025-12-30 and 2026-09-28).
INDEX_REBASE = 28.48945


def rebase_index(s):
    """Put every index close on today's scale."""
    return {d: (v / INDEX_REBASE if v > 1_000_000 else v) for d, v in s.items()}


def index_live(symbol):
    """(level, previous close) from BYMA's index board, or None."""
    global _bundle
    url = BYMA_BASE + "/index-price"
    body = {"Content-Type": "application/json"}
    for _ in range(5):
        try:
            r = requests.post(url, json=body, headers=UA, timeout=25, verify=_bundle or certifi.where())
            r.raise_for_status()
            j = r.json()
            break
        except requests.exceptions.SSLError:
            if _bundle is not None:
                raise
            _bundle = _bundle_with_intermediate(url.split("/")[2])
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            print("index board retry:", type(e).__name__)
            time.sleep(5)
    else:
        return None
    rows = j.get("data", j) if isinstance(j, dict) else j
    for x in rows or []:
        if x.get("symbol") == symbol:
            print("index board row:", {k: x[k] for k in sorted(x) if x[k] not in (None, "")})
            lv = x.get("price") or x.get("trade")
            if lv:
                return float(lv), float(x.get("previousClosingPrice") or 0) or None
    print("index board symbols:", [(x.get("symbol"), x.get("description")) for x in rows or []][:20])
    return None


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
