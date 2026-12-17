"""Free public data sources, called politely (paced, retried, no keys).

GeckoTerminal  pools, prices, volumes, 1-minute candles   https://www.geckoterminal.com (data by GeckoTerminal)
RugCheck       token safety report                        https://rugcheck.xyz
Jupiter        swap quotes (can it be sold, and at what cost)  https://jup.ag
"""
import datetime as dt
import json
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "meme-desk/1.0 (paper-only research; github.com/Demarko723/meme-desk)"
GT = "https://api.geckoterminal.com/api/v2"
RC = "https://api.rugcheck.xyz/v1"
JUP = "https://lite-api.jup.ag/swap/v1/quote"
SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


class Http:
    """GET JSON with a minimum gap between calls to each source and backoff on 429/5xx."""

    def __init__(self, pace=None):
        self.pace = pace or {"gt": 2.3, "rc": 1.0, "jup": 1.1}
        self.last, self.calls, self.errors = {}, {}, []

    def get(self, kind, url, params=None, tries=4):
        if params:
            url += "?" + urllib.parse.urlencode(params)
        for k in range(tries):
            wait = self.pace.get(kind, 1.0) - (time.time() - self.last.get(kind, 0))
            if wait > 0:
                time.sleep(wait)
            self.last[kind] = time.time()
            self.calls[kind] = self.calls.get(kind, 0) + 1
            try:
                req = urllib.request.Request(url, headers={"accept": "application/json", "user-agent": UA})
                with urllib.request.urlopen(req, timeout=25) as r:
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 504) and k < tries - 1:
                    time.sleep(6 * (k + 1))
                    continue
                if e.code not in (400, 404):
                    self.errors.append(f"{kind} HTTP {e.code}")
                return None
            except Exception as e:  # network hiccup
                if k < tries - 1:
                    time.sleep(3)
                    continue
                self.errors.append(f"{kind} {type(e).__name__}")
                return None


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def parse_pool(p, now):
    a, rel = p["attributes"], p["relationships"]
    created = dt.datetime.fromisoformat(a["pool_created_at"].replace("Z", "+00:00"))
    tx = a.get("transactions") or {}
    return {
        "pool": a["address"],
        "name": a["name"],
        "mint": rel["base_token"]["data"]["id"].split("_", 1)[1],
        "quote": rel["quote_token"]["data"]["id"].split("_", 1)[1],
        "dex": rel["dex"]["data"]["id"],
        "created": a["pool_created_at"],
        "age_h": round((now - created).total_seconds() / 3600, 3),
        "price": _f(a.get("base_token_price_usd")),
        "quote_usd": _f(a.get("quote_token_price_usd")),
        "liq": _f(a.get("reserve_in_usd")),
        "vol": {k: _f((a.get("volume_usd") or {}).get(k)) for k in ("m5", "m15", "h1")},
        "chg": {k: _f((a.get("price_change_percentage") or {}).get(k)) for k in ("m5", "m15", "h1")},
        "m15": {k: int((tx.get("m15") or {}).get(k) or 0) for k in ("buys", "sells", "buyers", "sellers")},
    }


def trending(http, now):
    """Pools trending on Solana over 5 minutes and 1 hour (2 pages each), keyed by pool address."""
    out = {}
    for duration in ("5m", "1h"):
        for page in (1, 2):
            j = http.get("gt", f"{GT}/networks/solana/trending_pools", {"duration": duration, "page": page})
            for p in (j or {}).get("data", []):
                try:
                    q = parse_pool(p, now)
                    out[q["pool"]] = q
                except (KeyError, ValueError, TypeError):
                    continue
    return out


def rugcheck(http, mint):
    return http.get("rc", f"{RC}/tokens/{mint}/report")


def roundtrip(http, mint, usd, sol_usd):
    """Buy `usd` of the token with SOL, then sell all of it back, both as Jupiter quotes (nothing is sent).
    Returns the fraction lost on the round trip (fees + spread + price impact), or an error."""
    if sol_usd <= 0:
        return {"usd": usd, "error": "no SOL price"}
    lam = int(usd / sol_usd * 1e9)
    b = http.get("jup", JUP, {"inputMint": SOL_MINT, "outputMint": mint, "amount": lam, "slippageBps": 1000})
    if not b or "outAmount" not in b:
        return {"usd": usd, "error": "no buy route"}
    s = http.get("jup", JUP, {"inputMint": mint, "outputMint": SOL_MINT, "amount": int(b["outAmount"]), "slippageBps": 1000})
    if not s or "outAmount" not in s:
        return {"usd": usd, "error": "no sell route"}
    back = int(s["outAmount"])
    return {"usd": usd, "cost": round(1 - back / lam, 5),
            "route": [r.get("swapInfo", {}).get("label") for r in b.get("routePlan", [])][:3]}


def ohlcv(http, pool, before_ts, limit):
    """1-minute candles [ts, open, high, low, close, volume_usd], oldest first, ending before `before_ts`."""
    j = http.get("gt", f"{GT}/networks/solana/pools/{pool}/ohlcv/minute",
                 {"aggregate": 1, "limit": int(limit), "before_timestamp": int(before_ts), "currency": "usd"})
    rows = (((j or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list")
    if rows is None:
        return None
    return sorted([[int(r[0])] + [float(x) for x in r[1:6]] for r in rows], key=lambda r: r[0])
