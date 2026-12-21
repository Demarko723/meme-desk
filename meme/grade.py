"""Grading: replay each paper pick on 1-minute candles, then run the bankroll lines. Rules v2 (RULES.md)."""
import math

STOP = -0.25          # exit if price falls 25% below entry
TRAIL_ARM = 0.30      # once up 30%, a trailing stop switches on...
TRAIL = 0.15          # ...15% below the highest price since entry
STOP_SLIP = 0.05      # stops and trailing stops fill 5% below the price that triggered them
TIME_MIN = 20         # otherwise out at the close of minute 20
FILL_WINDOW = 180     # entry needs a trade within 3 minutes of the planned minute
FEE_SWAP_USD = 0.05   # network + priority fee per swap (assumption, RULES.md)
MAX_OPEN = 2          # open positions per line
START = 200.0

LINES = {
    "small": {"name": "Wheel picks", "pct": 0.1, "source": "wheel"},
    "random": {"name": "Random pick", "pct": 0.1, "source": "random"},
}


def replay(entry_ts, candles):
    """candles: [[ts, o, h, l, c, v], ...] oldest first (ts = minute start). Returns the exit, or None (no fill)."""
    first = next((i for i, c in enumerate(candles) if entry_ts <= c[0] < entry_ts + FILL_WINDOW), None)
    if first is None:
        return None
    e = candles[first][1]
    if e <= 0:
        return None
    t0 = candles[first][0]
    end = t0 + TIME_MIN * 60
    high, armed, last, path = e, False, None, []
    for c in candles[first:]:
        ts, o, h, l, cl = c[:5]
        if ts >= end:
            break
        level = e * (1 + STOP)
        if armed:
            level = max(level, high * (1 - TRAIL))
        if l <= level:
            px = min(o, level) * (1 - STOP_SLIP)
            path.append([int((ts - t0) / 60), round(px / e - 1, 4)])
            return {"entry_ts": t0, "entry": e, "exit_ts": ts + 60, "exit": px, "ret": round(px / e - 1, 4),
                    "reason": "Trail" if armed and level > e * (1 + STOP) else "Stop", "high": round(high / e - 1, 4), "path": path}
        high = max(high, h)
        if high >= e * (1 + TRAIL_ARM):
            armed = True
        last = c
        path.append([int((ts - t0) / 60), round(cl / e - 1, 4)])
    if last is None:
        return None
    return {"entry_ts": t0, "entry": e, "exit_ts": last[0] + 60, "exit": last[4], "ret": round(last[4] / e - 1, 4),
            "reason": "Time", "high": round(high / e - 1, 4), "path": path}


def cost_at(rt, stake):
    """Round-trip cost fraction for a stake, interpolated in log-size from the $10/$100/$1,000 quotes."""
    pts = sorted((float(k), v["cost"]) for k, v in (rt or {}).items() if isinstance(v, dict) and "cost" in v)
    if not pts:
        return 0.06
    if stake <= pts[0][0] or len(pts) == 1:
        return max(pts[0][1], 0.0)
    for (x0, c0), (x1, c1) in zip(pts, pts[1:]):
        if stake <= x1:
            w = (math.log(stake) - math.log(x0)) / (math.log(x1) - math.log(x0))
            return max(c0 + w * (c1 - c0), 0.0)
    (x0, c0), (x1, c1) = pts[-2], pts[-1]
    w = (math.log(stake) - math.log(x0)) / (math.log(x1) - math.log(x0))
    return min(max(c0 + w * (c1 - c0), 0.0), 0.9)


def trade_pnl(stake, ret, cost):
    """Half the round-trip cost on each side, plus a fixed fee per swap."""
    proceeds = stake * (1 - cost / 2) * (1 + ret) * (1 - cost / 2)
    return round(proceeds - stake - 2 * FEE_SWAP_USD, 4)


def run_lines(picks, now_ts):
    """picks: every pick record (graded or not). Simulates each bankroll line in time order."""
    out = {}
    for key, L in LINES.items():
        mine = [p for p in picks if p["kind"] == L["source"] and (p.get("result") or {}).get("status") not in ("no fill", "no data")]
        ev = []
        for p in mine:
            r = p.get("result") or {}
            ev.append((p["entry_ts"], 1, p))
            if r.get("status") == "graded":
                ev.append((r["exit_ts"], 0, p))
        ev.sort(key=lambda x: (x[0], x[1]))
        cash, opened, trades, curve, busted = START, {}, [], [[None, START]], False
        for ts, kind, p in ev:
            if kind == 1:
                eq = cash + sum(opened.values())
                if busted or len(opened) >= MAX_OPEN:
                    continue
                stake = round(min(L["pct"] * eq, cash), 4)
                if stake < 1:                     # can't place a $1 trade: the line is done
                    busted = True
                    continue
                cash -= stake
                opened[p["id"]] = stake
            elif p["id"] in opened:
                stake = opened.pop(p["id"])
                r = p["result"]
                cost = cost_at(p.get("rt"), stake)
                pnl = trade_pnl(stake, r["ret"], cost)
                cash += stake + pnl
                trades.append({"id": p["id"], "name": p["name"], "stake": round(stake, 2), "ret": r["ret"], "cost": round(cost, 4),
                               "pnl": round(pnl, 2), "reason": r["reason"], "entry_ts": r["entry_ts"], "exit_ts": r["exit_ts"]})
                curve.append([r["exit_ts"], round(cash + sum(opened.values()), 2)])
                if cash + sum(opened.values()) < 1:
                    busted = True
        eq = cash + sum(opened.values())
        wins = [t for t in trades if t["pnl"] > 0]
        out[key] = {
            "name": L["name"], "pct": L["pct"], "start": START, "balance": round(eq, 2), "cash": round(cash, 2),
            "open": [{"id": i, "stake": round(s, 2)} for i, s in opened.items()], "busted": busted,
            "trades": len(trades), "won": len(wins), "win_rate": round(len(wins) / len(trades), 3) if trades else None,
            "net": round(eq - START, 2), "growth": round(eq / START, 3),
            "best": max((t["pnl"] for t in trades), default=None), "worst": min((t["pnl"] for t in trades), default=None),
            "avg_ret": round(sum(t["ret"] for t in trades) / len(trades), 4) if trades else None,
            "costs_paid": round(sum(t["stake"] * t["cost"] + 2 * FEE_SWAP_USD for t in trades), 2),
            "reasons": {k: sum(1 for t in trades if t["reason"] == k) for k in ("Trail", "Stop", "Time")},
            "max_drop": _max_drop(curve), "curve": curve[-300:], "recent": trades[-40:][::-1],
        }
    return out


def _max_drop(curve):
    peak, dd = START, 0.0
    for _, v in curve:
        peak = max(peak, v)
        dd = max(dd, (peak - v) / peak if peak else 0)
    return round(dd, 4)
