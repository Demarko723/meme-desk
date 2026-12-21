"""Offline tests (no network): the wheel's checks and decision, the replay exits, costs and bankroll lines."""
import json
import os
import tempfile
import unittest
from unittest import mock

from meme import grade, run, wheel

POOL = "PoolAddr1111"


def pool(**kw):
    p = {"pool": POOL, "name": "TEST / SOL", "mint": "Mint1111", "quote": "So11111111111111111111111111111111111111112",
         "dex": "pumpswap", "age_h": 3.0, "price": 0.001, "quote_usd": 150.0, "liq": 50_000.0,
         "vol": {"m5": 12_000.0, "m15": 30_000.0, "h1": 120_000.0}, "chg": {"m5": 2.0, "m15": 5.0, "h1": 20.0},
         "m15": {"buys": 300, "sells": 200, "buyers": 120, "sellers": 90}}
    p.update(kw)
    return p


def report(**kw):
    r = {"risks": [], "rugged": False, "mintAuthority": None, "freezeAuthority": None, "totalHolders": 900,
         "knownAccounts": {"AmmOwner": {"type": "AMM"}, "LockOwner": {"type": "LOCKER"}},
         "markets": [{"pubkey": POOL, "lp": {"lpLockedPct": 100},
                      "liquidityAAccount": {"owner": "VaultOwner", "amount": 1}, "liquidityBAccount": "VaultB"}],
         "topHolders": [{"owner": "AmmOwner", "address": "a0", "pct": 20.0, "insider": False},
                        {"owner": "LockOwner", "address": "a1", "pct": 15.0, "insider": False}]
                       + [{"owner": f"w{i}", "address": f"x{i}", "pct": 2.0, "insider": i == 0} for i in range(12)]}
    r.update(kw)
    return r


class Wheel(unittest.TestCase):
    def test_clean_coin_passes_safety(self):
        s = wheel.safety(pool(), report(), {"usd": 100, "cost": 0.02})
        self.assertTrue(all(x["ok"] for x in s), s)
        self.assertEqual(wheel.top10_pct(report(), POOL), 20.0)      # pools and lockers excluded
        rc = report()
        rc["topHolders"] = [{"owner": "VaultOwner", "address": "v", "pct": 40.0}] + rc["topHolders"]
        self.assertEqual(wheel.top10_pct(rc, POOL), 20.0)            # the pool's vault (a dict account) excluded too

    def test_each_safety_failure(self):
        cases = [
            (report(risks=[{"name": "Freeze Authority still enabled", "level": "danger"}]), "Rug check"),
            (report(mintAuthority="Dev111"), "Dev watch"),
            (report(risks=[{"name": "Large Amount of LP Unlocked", "level": "danger"}]), "LP lock"),
            (report(markets=[{"pubkey": "OtherPool", "lp": {"lpLockedPct": 100}}]), "LP lock"),
            (report(markets=[], totalHolders=0, topHolders=[]), "Rug check"),
            (report(topHolders=[{"owner": f"w{i}", "address": f"x{i}", "pct": 6.0} for i in range(10)]), "Holders"),
            (report(totalHolders=0, topHolders=[]), "Holders"),
        ]
        for rc, agent in cases:
            s = {x["agent"]: x["ok"] for x in wheel.safety(pool(), rc, {"usd": 100, "cost": 0.02})}
            self.assertFalse(s[agent], agent)
        s = {x["agent"]: x for x in wheel.safety(pool(), report(), {"usd": 100, "cost": 0.09})}
        self.assertFalse(s["Sell test"]["ok"])
        s = {x["agent"]: x for x in wheel.safety(pool(), report(), {"usd": 100, "error": "no sell route"})}
        self.assertFalse(s["Sell test"]["ok"])
        s = {x["agent"]: x for x in wheel.safety(pool(), None)}
        self.assertFalse(any(x["ok"] for x in s.values()))

    def test_lp_danger_is_not_double_counted(self):
        s = {x["agent"]: x["ok"] for x in wheel.safety(pool(), report(risks=[{"name": "Large Amount of LP Unlocked", "level": "danger"}]), {"usd": 100, "cost": 0.02})}
        self.assertTrue(s["Rug check"])
        self.assertFalse(s["LP lock"])
        s = {x["agent"]: x["ok"] for x in wheel.safety(pool(), report(markets=[{"pubkey": POOL, "lp": {"lpLockedPct": 0}}]), {"usd": 100, "cost": 0.02})}
        self.assertTrue(s["LP lock"])            # 0% shown but RugCheck raises no LP danger (pump.fun AMM pools)
        s = {x["agent"]: x for x in wheel.safety(pool(), report(markets=[], totalHolders=0, topHolders=[]))}
        self.assertIn("indexed", s["Rug check"]["why"])

    def test_votes_and_universe(self):
        vs = wheel.votes(pool(), report())
        self.assertEqual(wheel.consensus(vs), 1.0, vs)
        vs = wheel.votes(pool(chg={"m5": -1.0, "m15": 0, "h1": 400.0}, vol={"m5": 100.0, "m15": 1.0, "h1": 50_000.0}), report())
        self.assertEqual([v["ok"] for v in vs], [False, False, False, True, True])
        self.assertTrue(wheel.in_universe(pool()))
        self.assertFalse(wheel.in_universe(pool(age_h=30)))
        self.assertFalse(wheel.in_universe(pool(liq=39_999)))
        self.assertTrue(wheel.in_universe(pool(liq=40_000)))
        for h1, ok in ((-5.0, False), (0.0, False), (0.1, True), (30.0, True), (30.1, False), (400.0, False)):
            self.assertEqual(wheel.in_universe(pool(chg={"m5": 2.0, "m15": 5.0, "h1": h1})), ok, h1)
        self.assertFalse(wheel.in_universe(pool(quote="SomeOtherMint")))

    def test_decide(self):
        def cand(pid, cons, ok=True, vol=100_000.0):
            p = pool(pool=pid, vol={"m5": 1.0, "m15": 1.0, "h1": vol})
            return {"pool": pid, "p": p, "consensus": cons, "safety": [{"agent": "Rug check", "ok": ok}], "votes": []}
        cs = [cand("A", 0.8), cand("B", 1.0), cand("C", 1.0, ok=False), cand("D", 0.6)]
        w, r = wheel.decide(cs, 1_000_000, {})
        self.assertEqual(w["pool"], "B")
        self.assertIn(r["pool"], {"A", "B", "D"})                           # random among safety passers
        w2, _ = wheel.decide(cs, 1_000_000, {"B": 1_000_000 - 600})          # B in cooldown
        w3, _ = wheel.decide(cs, 1_000_000, {"B": 1_000_000 - 7300})         # cooldown over
        self.assertEqual(w2["pool"], "A")
        self.assertEqual(w3["pool"], "B")
        self.assertEqual(wheel.decide([cand("D", 0.6)], 1, {}), (None, None))
        self.assertEqual(wheel.decide(cs, 42, {})[1]["pool"], wheel.decide(cs, 42, {})[1]["pool"])   # seeded


def candles(t0, closes, lows=None, highs=None):
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        lo = lows[i] if lows else min(prev, c)
        hi = highs[i] if highs else max(prev, c)
        out.append([t0 + 60 * i, prev, hi, lo, c, 100.0])
        prev = c
    return out


class Replay(unittest.TestCase):
    T = 1_800_000_000 - 1_800_000_000 % 60

    def test_stop(self):
        r = grade.replay(self.T, candles(self.T, [1.0, 0.95, 0.70, 0.60]))
        self.assertEqual(r["reason"], "Stop")
        self.assertAlmostEqual(r["ret"], round(0.75 * 0.95 - 1, 4))

    def test_gap_through_stop_fills_below_open(self):
        c = candles(self.T, [1.0, 1.0, 0.5])
        c[2][1] = 0.5            # opens far below the stop
        r = grade.replay(self.T, c)
        self.assertAlmostEqual(r["ret"], round(0.5 * 0.95 - 1, 4))

    def test_trail(self):
        r = grade.replay(self.T, candles(self.T, [1.0, 1.2, 1.5, 1.6, 1.3, 1.2]))
        self.assertEqual(r["reason"], "Trail")
        self.assertAlmostEqual(r["ret"], round(1.6 * 0.85 * 0.95 - 1, 4))
        self.assertAlmostEqual(r["high"], 0.6)

    def test_time_stop(self):
        closes = [1.0 + 0.005 * i for i in range(40)]
        r = grade.replay(self.T, candles(self.T, closes))
        self.assertEqual(r["reason"], "Time")
        self.assertEqual(r["exit_ts"] - r["entry_ts"], 20 * 60)
        self.assertAlmostEqual(r["ret"], round(closes[19] / 1.0 - 1, 4))

    def test_no_fill_and_late_fill(self):
        self.assertIsNone(grade.replay(self.T, candles(self.T + 600, [1, 1, 1])))
        r = grade.replay(self.T, candles(self.T + 120, [2.0] + [2.0] * 25))
        self.assertEqual(r["entry_ts"], self.T + 120)

    def test_gaps_in_minutes(self):
        c = candles(self.T, [1.0, 1.1, 1.2])
        c[2][0] = self.T + 600   # no trades for 8 minutes
        r = grade.replay(self.T, c)
        self.assertEqual(r["reason"], "Time")


class Lines(unittest.TestCase):
    rt = {"10": {"cost": 0.02}, "100": {"cost": 0.04}, "1000": {"cost": 0.08}}

    def test_cost_interpolation(self):
        self.assertAlmostEqual(grade.cost_at(self.rt, 5), 0.02)
        self.assertAlmostEqual(grade.cost_at(self.rt, 100), 0.04)
        self.assertAlmostEqual(grade.cost_at(self.rt, 316.227766), 0.06, places=4)
        self.assertAlmostEqual(grade.cost_at(self.rt, 10_000), 0.12, places=6)
        self.assertEqual(grade.cost_at({"100": {"error": "x"}}, 50), 0.06)

    def test_pnl(self):
        self.assertAlmostEqual(grade.trade_pnl(10, 0.0, 0.02), 10 * 0.99 * 0.99 - 10 - 0.10, places=4)

    def pick(self, i, kind, t, ret, minutes=20):
        return {"id": f"{kind}{i}", "kind": kind, "name": f"c{i}", "entry_ts": t, "rt": self.rt,
                "result": {"status": "graded", "entry_ts": t, "exit_ts": t + minutes * 60, "ret": ret, "reason": "Time"}}

    def test_lines_and_two_open_cap(self):
        T = 1_000_000
        picks = [self.pick(1, "wheel", T, 0.5), self.pick(2, "wheel", T + 60, 0.5), self.pick(3, "wheel", T + 120, 0.5),
                 self.pick(4, "random", T, -0.25)]
        L = grade.run_lines(picks, T + 3600)
        self.assertEqual(set(L), {"small", "random"})
        self.assertEqual(L["small"]["trades"], 2)           # third overlaps two open positions: skipped
        self.assertGreater(L["small"]["balance"], 200)
        self.assertLess(L["random"]["balance"], 200)
        self.assertEqual(L["random"]["trades"], 1)

    def test_bust(self):
        T = 1_000_000
        picks = [self.pick(i, "wheel", T + i * 1800, -0.9) for i in range(80)]
        L = grade.run_lines(picks, T + 80 * 1800)
        self.assertTrue(L["small"]["busted"])
        self.assertLess(L["small"]["balance"], 10)          # 10% of it is below the $1 minimum trade
        self.assertLess(L["small"]["trades"], 80)
        self.assertFalse(L["random"]["busted"])

    def test_pending_and_no_fill(self):
        T = 1_000_000
        pend = {"id": "w9", "kind": "wheel", "name": "x", "entry_ts": T, "rt": self.rt, "result": None}
        nf = {"id": "w8", "kind": "wheel", "name": "y", "entry_ts": T, "rt": self.rt, "result": {"status": "no fill"}}
        L = grade.run_lines([pend, nf], T + 60)
        self.assertEqual(len(L["small"]["open"]), 1)
        self.assertAlmostEqual(L["small"]["balance"], 200.0)


class Archive(unittest.TestCase):
    def test_rules_change_archives_and_resets_once(self):
        with tempfile.TemporaryDirectory() as d:
            paths = {k: os.path.join(d, f) for k, f in (("PICKS", "picks.json"), ("STATE", "state.json"), ("SUMMARY", "summary.json"))}
            with mock.patch.multiple(run, DATA=d, **paths):
                old = {"rules": "v1", "started": "x", "scans": 578, "last_pick": {"A": 1}, "log": [1], "daily": {}}
                run.save(paths["STATE"], old)
                run.save(paths["PICKS"], [{"id": "W-1"}])
                run.save(paths["SUMMARY"], {"rules": "v1"})
                fresh = run.archive_old_rules(old, 1_800_000_000)
                self.assertEqual((fresh["rules"], fresh["scans"], fresh["last_pick"]), (wheel.RULES, 0, {}))
                self.assertEqual(run.load(paths["PICKS"], []), [])
                with open(os.path.join(d, "v1", "picks.json")) as f:
                    self.assertEqual(json.load(f), [{"id": "W-1"}])
                self.assertEqual(run.load(os.path.join(d, "v1", "state.json"), None), old)
                self.assertIs(run.archive_old_rules(fresh, 1_800_000_600), fresh)      # same rules: nothing moves


if __name__ == "__main__":
    unittest.main()
