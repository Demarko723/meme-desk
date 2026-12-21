"""One scan: find candidates, run the wheel, record paper picks, grade picks whose 20 minutes are over,
and write data/summary.json for the Options Lab Meme Desk page. Run: python3 -m meme.run"""
import datetime as dt
import json
import os
import shutil
import statistics
import time

from . import grade, sources, wheel

DATA = os.environ.get("MEME_DATA", "data")
PICKS = os.path.join(DATA, "picks.json")
STATE = os.path.join(DATA, "state.json")
SUMMARY = os.path.join(DATA, "summary.json")
LOG_KEEP = 200


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, obj, indent=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=indent, separators=None if indent else (",", ":"))
    os.replace(tmp, path)


def iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(state, ts, kind, name, why, value=None):
    state["log"].append({"ts": iso(ts), "kind": kind, "name": name, "why": why, "value": value})
    state["log"] = state["log"][-LOG_KEEP:]


def archive_old_rules(state, now_ts):
    """When the rules version changes, keep the old version's files in data/<old version>/ and start over from zero.
    Returns the fresh state, or the same state if the rules haven't changed."""
    old = state.get("rules")
    if old == wheel.RULES:
        return state
    dest = os.path.join(DATA, old)
    os.makedirs(dest, exist_ok=True)
    for path in (PICKS, STATE, SUMMARY):
        if os.path.exists(path):
            target = os.path.join(dest, os.path.basename(path))
            if os.path.exists(target):
                raise RuntimeError(f"{target} already exists; not overwriting an archive")
    for path in (SUMMARY, PICKS, STATE):          # state last: it is what marks the old version as archived
        if os.path.exists(path):
            shutil.move(path, os.path.join(dest, os.path.basename(path)))
    return new_state(now_ts)


def new_state(now_ts):
    return {"rules": wheel.RULES, "started": iso(now_ts), "scans": 0, "last_pick": {}, "log": [], "daily": {}}


def scan(http, state, picks, now_ts):
    now = dt.datetime.fromtimestamp(now_ts, dt.timezone.utc)
    pools = sources.trending(http, now)
    sols = [p["quote_usd"] for p in pools.values() if p["quote"] == sources.SOL_MINT and p["quote_usd"] > 0]
    sol_usd = statistics.median(sols) if sols else 0.0
    uni = sorted((p for p in pools.values() if wheel.in_universe(p)), key=lambda p: -p["vol"]["h1"] / max(p["liq"], 1))
    cands = []
    for p in uni[:wheel.MAX_CHECKED]:
        rc = sources.rugcheck(http, p["mint"])
        checks = wheel.safety(p, rc)
        rt100 = None
        if all(c["ok"] for c in checks if c["ok"] is not None):
            rt100 = sources.roundtrip(http, p["mint"], 100, sol_usd)
            checks = wheel.safety(p, rc, rt100)
        vs = wheel.votes(p, rc)
        cands.append({"pool": p["pool"], "p": p, "safety": checks, "votes": vs, "consensus": wheel.consensus(vs), "rt100": rt100})

    # wheel.log lines for every coin checked
    for c in cands:
        failed = [x for x in c["safety"] if x["ok"] is False]
        if failed:
            log(state, now_ts, "BLOCK", c["p"]["name"], f"{failed[0]['agent']}: {failed[0]['why']}")
        elif c["consensus"] < wheel.VOTE_NEED:
            no = [v["agent"].lower() for v in c["votes"] if not v["ok"]]
            log(state, now_ts, "PASS", c["p"]["name"], f"votes {c['consensus']:.1f} (no: {', '.join(no)})", c["consensus"])

    w, r = wheel.decide(cands, now_ts, state["last_pick"])
    for c in cands:
        if wheel.eligible(c) and c["consensus"] >= wheel.VOTE_NEED and c is not w:
            cool = now_ts - state["last_pick"].get(c["pool"], 0) < wheel.COOLDOWN_H * 3600
            log(state, now_ts, "PASS", c["p"]["name"], "picked in the last 2 hours" if cool else "another coin scored higher", c["consensus"])
    made = []
    for kind, c in (("wheel", w), ("random", r)):
        if not c:
            continue
        rt = {"100": c["rt100"]}
        for usd in (10, 1000):
            rt[str(usd)] = sources.roundtrip(http, c["p"]["mint"], usd, sol_usd)
        t = time.time()
        p = c["p"]
        rec = {"id": f"{'W' if kind == 'wheel' else 'R'}-{iso(t)[:16].replace('-', '').replace(':', '').replace('T', '-')}-{p['pool'][:6]}",
               "kind": kind, "rules": wheel.RULES, "ts": iso(t), "entry_ts": int(t // 60 * 60 + 60),
               "pool": p["pool"], "mint": p["mint"], "name": p["name"], "dex": p["dex"], "age_h": p["age_h"],
               "liq": round(p["liq"]), "vol_h1": round(p["vol"]["h1"]), "price": p["price"], "consensus": c["consensus"],
               "checks": {x["agent"]: [x["ok"], x["why"]] for x in c["safety"] + c["votes"]}, "rt": rt, "result": None}
        picks.append(rec)
        made.append(rec)
        if kind == "wheel":
            state["last_pick"][p["pool"]] = now_ts
            log(state, now_ts, "BUY", p["name"], f"votes {c['consensus']:.1f} · " + "; ".join(v["why"] for v in c["votes"] if v["ok"])[:120], c["consensus"])
        else:
            log(state, now_ts, "RANDOM", p["name"], "random pick among coins that passed safety")
    state["last_pick"] = {k: v for k, v in state["last_pick"].items() if now_ts - v < 24 * 3600}

    agents = {a: {"pass": 0, "fail": 0} for a in wheel.AGENTS}
    for c in cands:
        for x in c["safety"] + c["votes"]:
            if x["ok"] is True:
                agents[x["agent"]]["pass"] += 1
            elif x["ok"] is False:
                agents[x["agent"]]["fail"] += 1
    elig = [c for c in cands if wheel.eligible(c)]
    return {"ts": iso(now_ts), "trending": len(pools), "universe": len(uni), "checked": len(cands), "eligible": len(elig),
            "sol_usd": round(sol_usd, 2), "agents": agents, "verdict": (f"BUY {w['p']['name']}" if w else "no pick"),
            "consensus": max((c["consensus"] for c in elig), default=None), "picks": [m["id"] for m in made],
            "focus": _focus(w or (max(elig, key=lambda c: c["consensus"]) if elig else (cands[0] if cands else None)))}


def _focus(c):
    """The coin the wheel looked at hardest this scan, for the page's center panel."""
    if not c:
        return None
    return {"name": c["p"]["name"], "pool": c["pool"], "consensus": c["consensus"],
            "checks": [{"agent": x["agent"], "ok": x["ok"], "why": x["why"]} for x in c["safety"] + c["votes"]]}


def grade_due(http, state, picks, now_ts):
    graded = 0
    for p in picks:
        if p.get("result"):
            continue
        end = p["entry_ts"] + grade.TIME_MIN * 60
        if now_ts < end + 240:
            continue
        if now_ts > end + 6 * 3600:
            p["result"] = {"status": "no data"}
            continue
        candles = sources.ohlcv(http, p["pool"], end + 180, 40)
        if candles is None:
            continue                      # try again next scan
        r = grade.replay(p["entry_ts"], candles)
        if r is None:
            p["result"] = {"status": "no fill"}
            log(state, now_ts, "NOFILL", p["name"], "no trade within 3 minutes of the planned entry")
        else:
            r["status"] = "graded"
            p["result"] = r
            if p["kind"] == "wheel":
                log(state, now_ts, "SELL", p["name"], f"{r['reason'].lower()} after {round((r['exit_ts'] - r['entry_ts']) / 60)} min", r["ret"])
        graded += 1
    return graded


def pick_stats(picks, kind):
    """Per-pick results at a $10 stake, net of the quoted round-trip cost and fees (sizing-free)."""
    g = [p for p in picks if p["kind"] == kind and (p.get("result") or {}).get("status") == "graded"]
    nets = [grade.trade_pnl(10, p["result"]["ret"], grade.cost_at(p["rt"], 10)) / 10 for p in g]
    return {"graded": len(g), "avg_net": round(sum(nets) / len(nets), 4) if nets else None,
            "win_rate": round(sum(1 for x in nets if x > 0) / len(nets), 3) if nets else None,
            "avg_gross": round(sum(p["result"]["ret"] for p in g) / len(g), 4) if g else None,
            "no_fill": sum(1 for p in picks if p["kind"] == kind and (p.get("result") or {}).get("status") == "no fill"),
            "pending": sum(1 for p in picks if p["kind"] == kind and not p.get("result"))}


def summarize(state, picks, last_scan, now_ts, errors, calls):
    wheel_graded = [p for p in picks if p["kind"] == "wheel" and (p.get("result") or {}).get("status") == "graded"]
    recent = []
    for p in wheel_graded[-30:][::-1]:
        r = p["result"]
        recent.append({"id": p["id"], "name": p["name"], "ts": p["ts"], "consensus": p["consensus"], "ret": r["ret"],
                       "high": r["high"], "reason": r["reason"], "mins": round((r["exit_ts"] - r["entry_ts"]) / 60),
                       "cost10": round(grade.cost_at(p["rt"], 10), 4), "liq": p["liq"]})
    last = wheel_graded[-1] if wheel_graded else None
    open_ = [{"id": p["id"], "kind": p["kind"], "name": p["name"], "ts": p["ts"], "entry_ts": p["entry_ts"], "consensus": p["consensus"],
              "checks": p["checks"]} for p in picks if not p.get("result")]
    return {
        "rules": wheel.RULES, "updated": iso(now_ts), "started": state["started"], "scans": state["scans"],
        "agents": wheel.AGENTS, "safety": wheel.SAFETY, "votes": wheel.VOTES, "off": wheel.OFF,
        "params": {"universe": {"max_age_h": wheel.MAX_AGE_H, "min_liq": wheel.MIN_LIQ, "min_vol_h1": wheel.MIN_VOL_H1, "max_chg_h1": wheel.MAX_CHG_H1},
                   "max_top10": wheel.MAX_TOP10, "max_rt_cost": wheel.MAX_RT_COST,
                   "vote_need": wheel.VOTE_NEED, "stop": grade.STOP, "stop_slip": grade.STOP_SLIP, "trail_arm": grade.TRAIL_ARM, "trail": grade.TRAIL,
                   "time_min": grade.TIME_MIN, "fee_swap_usd": grade.FEE_SWAP_USD, "max_open": grade.MAX_OPEN, "start": grade.START},
        "last_scan": last_scan, "errors": errors[-10:], "calls": calls,
        "lines": grade.run_lines(picks, now_ts),
        "stats": {"wheel": pick_stats(picks, "wheel"), "random": pick_stats(picks, "random")},
        "open": open_, "recent": recent,
        "last_trade": ({"name": last["name"], "ts": last["ts"], "ret": last["result"]["ret"], "reason": last["result"]["reason"],
                        "path": last["result"]["path"], "consensus": last["consensus"], "checks": last["checks"]} if last else None),
        "log": state["log"][-120:][::-1], "daily": dict(sorted(state["daily"].items())[-14:]),
        "credits": "Data: GeckoTerminal, RugCheck, Jupiter quotes. Paper only.",
    }


def main():
    now_ts = time.time()
    state = archive_old_rules(load(STATE, None) or new_state(now_ts), now_ts)
    picks = load(PICKS, [])
    http = sources.Http()
    try:
        last_scan = scan(http, state, picks, now_ts)
    except Exception as e:                      # a bad scan never stops grading or the summary
        last_scan = {"ts": iso(now_ts), "error": f"{type(e).__name__}: {e}"[:200]}
        http.errors.append(last_scan["error"])
    state["scans"] += 1
    day = iso(now_ts)[:10]
    d = state["daily"].setdefault(day, {"scans": 0, "checked": 0, "eligible": 0, "wheel": 0})
    d["scans"] += 1
    d["checked"] += last_scan.get("checked", 0)
    d["eligible"] += last_scan.get("eligible", 0)
    d["wheel"] += sum(1 for i in last_scan.get("picks", []) if i.startswith("W-"))
    state["daily"] = dict(sorted(state["daily"].items())[-60:])
    grade_due(http, state, picks, time.time())
    for p in picks:                              # keep the file small: drop minute paths after 3 days
        r = p.get("result") or {}
        if r.get("path") and now_ts - r.get("exit_ts", now_ts) > 3 * 86400:
            r.pop("path", None)
    state["last_errors"] = http.errors[-10:]
    save(PICKS, picks)
    save(STATE, state, indent=1)
    save(SUMMARY, summarize(state, picks, last_scan, time.time(), http.errors, http.calls))
    print(json.dumps({"scan": {k: last_scan.get(k) for k in ("trending", "universe", "checked", "eligible", "verdict", "error")},
                      "picks_total": len(picks), "calls": http.calls, "errors": http.errors[:5]}))


if __name__ == "__main__":
    main()
