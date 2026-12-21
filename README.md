# Meme Desk

**Paper-only research. No wallet, no keys, no real trades, not advice.** Most new memecoins are scams or go to zero.

A rules-based scanner for young Solana memecoin pools, inspired by "AI agent wheel" trading bots. Every ~10 minutes
(GitHub Actions) it:

1. pulls the pools trending on Solana and keeps the young, liquid, busy ones (under 24 hours old, at least $40k of
   liquidity, $25k of volume in the last hour, and up between 0% and 30% over that hour);
2. runs **10 agents** on each one: five safety checks that can block a coin and five votes;
3. records a paper pick when a coin passes every safety check and gets at least 4 of 5 votes, plus a **random pick**
   from the coins that passed the same filters and safety checks (the control);
4. grades each pick after its 20 minutes are up by replaying the pool's real 1-minute candles, with real round-trip
   costs taken from Jupiter quotes at the moment of the pick.

The results feed two paper bankrolls that each start at $200 and bet 10% per trade: **wheel picks** and **random
pick**. Full rules: [RULES.md](RULES.md). These are rules v2 (from 2026-12-21); v1's picks and results are kept in
`data/v1/`.

| Agent | Kind | Passes when |
|---|---|---|
| Rug check | safety | RugCheck has indexed the coin, lists no danger-level risk and doesn't mark it rugged |
| Dev watch | safety | mint and freeze authority are both off |
| LP lock | safety | RugCheck lists this pool and raises no danger-level LP risk |
| Holders | safety | the 10 largest wallets (pools and lockers excluded) hold at most 35% |
| Sell test | safety | a $100 buy-then-sell quote routes and costs at most 6% |
| Momentum | vote | price up over 5 minutes (the hour is already limited to 0% to +30%) |
| Volume | vote | last hour's volume at least 2x the pool's liquidity |
| Fresh flow | vote | last 5 minutes' volume at least 70% of the hour's pace |
| Buyers | vote | at least 10 buyers in 15 minutes, and 10% more buyers than sellers |
| Insiders | vote | wallets RugCheck flags as insiders hold under 10% |

Not used (they need paid data): smart-money wallets, whale tracking, influencer posts.

**Data:** [GeckoTerminal](https://www.geckoterminal.com) (pools and candles), [RugCheck](https://rugcheck.xyz)
(token safety), [Jupiter](https://jup.ag) swap quotes (nothing is ever sent). Outputs in `data/`:
`picks.json` (every pick and its graded result), `state.json`, `summary.json` (what the dashboard reads).

Run locally: `python3 -m unittest discover -s tests` and `python3 -m meme.run` (standard library only).
