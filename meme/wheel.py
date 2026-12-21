"""The wheel: 10 agents, each one rule. Five are safety checks (any failure blocks the coin); five are votes.
Rules v2, written 2026-12-21 before any v2 picks were made (RULES.md). Change only with a dated note there."""
import random

RULES = "v2"

# Universe: young, liquid, actively traded Solana pools quoted in SOL or USDC that are up, but not up a lot, this hour.
# These are hard filters, so the random control follows them too.
MAX_AGE_H = 24.0
MIN_LIQ = 40_000.0
MIN_VOL_H1 = 25_000.0
MAX_CHG_H1 = 30.0           # % change over the last hour must be above 0 and at most this
QUOTES = {"So11111111111111111111111111111111111111112", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"}
MAX_CHECKED = 12            # RugCheck reports pulled per scan (busiest first)

# Safety checks (hard)
MAX_TOP10 = 35.0            # % of supply held by the 10 largest wallets, pools and lockers excluded
MAX_RT_COST = 0.06          # round-trip cost of a $100 buy-and-sell quote

# Votes
VOTE_NEED = 0.8             # 4 of 5 votes to buy
COOLDOWN_H = 2.0            # no new pick on a pool within 2 hours of the last one

SAFETY = ["Rug check", "Dev watch", "LP lock", "Holders", "Sell test"]
VOTES = ["Momentum", "Volume", "Fresh flow", "Buyers", "Insiders"]
AGENTS = SAFETY + VOTES
OFF = ["Smart money", "Whale wallets", "KOL posts"]   # need paid data; not used


def in_universe(p):
    return (p["age_h"] <= MAX_AGE_H and p["liq"] >= MIN_LIQ and p["vol"]["h1"] >= MIN_VOL_H1
            and 0 < p["chg"]["h1"] <= MAX_CHG_H1 and p["quote"] in QUOTES and p["price"] > 0)


def _known(rc, pool):
    ka = (rc or {}).get("knownAccounts") or {}
    skip = {k for k, v in ka.items() if (v or {}).get("type") in ("AMM", "LOCKER")}
    skip.add(pool)
    for m in (rc or {}).get("markets") or []:
        for key in ("pubkey", "liquidityAAccount", "liquidityBAccount"):
            v = m.get(key)
            if isinstance(v, str):
                skip.add(v)
            elif isinstance(v, dict):          # token account objects: the pool's vault and its owner
                skip.update(x for x in (v.get("pubkey"), v.get("address"), v.get("owner")) if isinstance(x, str))
    return skip


def top10_pct(rc, pool):
    """Share of supply held by the 10 largest wallets that aren't pools or lockers. None if RugCheck has no holders yet."""
    th = (rc or {}).get("topHolders") or []
    if not th or not (rc or {}).get("totalHolders"):
        return None
    skip = _known(rc, pool)
    real = [h for h in th if h.get("owner") not in skip and h.get("address") not in skip]
    return round(sum(float(h.get("pct") or 0) for h in real[:10]), 2)


def lp_locked(rc, pool):
    """(pct locked or burned, 'pool' if RugCheck lists this exact pool else 'best listed')."""
    ms = (rc or {}).get("markets") or []
    for m in ms:
        if m.get("pubkey") == pool:
            return float((m.get("lp") or {}).get("lpLockedPct") or 0), "pool"
    if ms:
        return max(float((m.get("lp") or {}).get("lpLockedPct") or 0) for m in ms), "best listed"
    return None, None


def indexed(rc):
    """RugCheck takes one to a few hours to index a new coin; until then it has no markets and no holders."""
    return bool(rc) and bool(rc.get("markets")) and bool(rc.get("totalHolders"))


def _lp_risk(r):
    n = (r.get("name") or "").lower()
    return "lp" in n.split() or "lp " in n or n.startswith("lp") or "liquidity" in n


def safety(p, rc, rt100=None):
    """The five safety checks. rt100 is the $100 round-trip quote result (None = not run yet)."""
    out = []
    if not rc:
        out += [{"agent": a, "ok": False, "why": "no RugCheck report"} for a in ("Rug check", "Dev watch", "LP lock", "Holders")]
    elif not indexed(rc):
        out.append({"agent": "Rug check", "ok": False, "why": "RugCheck hasn't indexed it yet"})
        auth = [n for n, k in (("mint authority on", "mintAuthority"), ("freeze authority on", "freezeAuthority")) if rc.get(k)]
        out.append({"agent": "Dev watch", "ok": not auth, "why": ", ".join(auth) if auth else "can't mint or freeze"})
        out.append({"agent": "LP lock", "ok": False, "why": "not indexed yet"})
        out.append({"agent": "Holders", "ok": False, "why": "holder data not in yet"})
    else:
        danger = [r for r in rc.get("risks") or [] if r.get("level") == "danger"]
        other = [r.get("name") for r in danger if not _lp_risk(r)] + (["marked rugged"] if rc.get("rugged") else [])
        out.append({"agent": "Rug check", "ok": not other, "why": ", ".join(other) if other else "no danger flags"})
        auth = [n for n, k in (("mint authority on", "mintAuthority"), ("freeze authority on", "freezeAuthority")) if rc.get(k)]
        out.append({"agent": "Dev watch", "ok": not auth, "why": ", ".join(auth) if auth else "can't mint or freeze"})
        lp_danger = [r.get("name") for r in danger if _lp_risk(r)]
        pct, src = lp_locked(rc, p["pool"])
        listed = any(m.get("pubkey") == p["pool"] for m in rc.get("markets") or [])
        if lp_danger:
            out.append({"agent": "LP lock", "ok": False, "why": ", ".join(lp_danger)})
        elif not listed:
            out.append({"agent": "LP lock", "ok": False, "why": "RugCheck doesn't list this pool"})
        else:
            out.append({"agent": "LP lock", "ok": True, "why": f"no LP danger flag ({pct:.0f}% shown locked)"})
        t10 = top10_pct(rc, p["pool"])
        out.append({"agent": "Holders", "ok": t10 is not None and t10 <= MAX_TOP10,
                    "why": "holder data not in yet" if t10 is None else f"top 10 hold {t10:.0f}%", "value": t10})
    if rt100 is None:
        out.append({"agent": "Sell test", "ok": None, "why": "not run"})
    elif rt100.get("error"):
        out.append({"agent": "Sell test", "ok": False, "why": rt100["error"]})
    else:
        c = rt100["cost"]
        out.append({"agent": "Sell test", "ok": c <= MAX_RT_COST, "why": f"$100 round trip costs {c * 100:.1f}%", "value": c})
    return out


def votes(p, rc):
    m15 = p["m15"]
    ins = sum(float(h.get("pct") or 0) for h in (rc or {}).get("topHolders") or [] if h.get("insider"))
    v = [
        ("Momentum", p["chg"]["m5"] > 0 and 0 < p["chg"]["h1"] <= MAX_CHG_H1,
         f"5m {p['chg']['m5']:+.1f}%, 1h {p['chg']['h1']:+.1f}%"),
        ("Volume", p["vol"]["h1"] >= 2 * p["liq"], f"1h volume {p['vol']['h1'] / max(p['liq'], 1):.1f}x liquidity"),
        ("Fresh flow", p["vol"]["m5"] >= 0.7 * p["vol"]["h1"] / 12,
         f"last 5m volume {p['vol']['m5'] / max(p['vol']['h1'] / 12, 1):.2f}x the hour's pace"),
        ("Buyers", m15["buyers"] >= 10 and m15["buyers"] >= 1.1 * m15["sellers"],
         f"15m {m15['buyers']} buyers vs {m15['sellers']} sellers"),
        ("Insiders", rc is not None and ins < 10, f"insider wallets hold {ins:.1f}%"),
    ]
    return [{"agent": a, "ok": bool(ok), "why": why} for a, ok, why in v]


def consensus(vs):
    return round(sum(1 for v in vs if v["ok"]) / len(vs), 2)


def eligible(c):
    return all(x["ok"] for x in c["safety"])


def decide(cands, now_ts, last_pick):
    """cands: [{pool, safety, votes, consensus, p}]. last_pick: {pool: ts}. Returns (wheel_pick, random_pick).
    The random pick happens only when the wheel picks (same timing), chosen evenly among all coins that passed
    the five safety checks, so it tests whether the votes add anything beyond safety."""
    ok = [c for c in cands if eligible(c) and (c["pool"] not in last_pick or now_ts - last_pick[c["pool"]] >= COOLDOWN_H * 3600)]
    buys = [c for c in ok if c["consensus"] >= VOTE_NEED]
    if not buys:
        return None, None
    wheel = max(buys, key=lambda c: (c["consensus"], c["p"]["vol"]["h1"] / max(c["p"]["liq"], 1)))
    rnd = random.Random(int(now_ts)).choice(sorted(ok, key=lambda c: c["pool"]))
    return wheel, rnd
