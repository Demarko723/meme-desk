# Meme Desk rules v2 (written 2026-12-21, before the first v2 pick)

Paper only. Nothing here holds a wallet, signs a transaction or places a trade. Rules are judged on the picks
made after they were written; a change gets a dated note below and a new version number, and is never tuned on
past picks.

## Universe (every scan, about every 10 minutes)
- GeckoTerminal's trending Solana pools over 5 minutes and 1 hour, 2 pages each.
- Keep pools under 24 hours old, quoted in SOL or USDC, with at least $40,000 of liquidity, $25,000 of volume in
  the last hour, and a price up more than 0% and at most 30% over the last hour. Check the 12 busiest (by hourly volume over liquidity).

## Safety checks (any failure blocks the coin)
1. **Rug check:** RugCheck has indexed the coin (it lists its markets and holders; this takes one to a few hours after
   launch), shows no danger-level risk apart from LP risks (counted under LP lock), and the token isn't marked rugged.
2. **Dev watch:** mint authority and freeze authority are both off.
3. **LP lock:** RugCheck lists this exact pool and raises no danger-level LP risk (such as "Large Amount of LP
   Unlocked"). The locked % RugCheck shows is recorded but not used on its own, because it reads 0% for pump.fun AMM
   pools that it doesn't consider risky.
4. **Holders:** RugCheck has holder data, and the 10 largest wallets, excluding pools and lockers, hold at most 35%.
   Coins under about an hour old usually have no holder data yet, so they wait.
5. **Sell test:** Jupiter can quote buying $100 with SOL and selling all of it back, and that round trip loses at
   most 6% (fees, spread and price impact).

## Votes (4 of 5 needed)
Momentum (5-minute change above 0; the 1-hour change is already limited to 0% to +30%), Volume (1-hour volume at least 2x
liquidity), Fresh flow (5-minute volume at least 70% of the hour's 5-minute pace), Buyers (at least 10 buyers in 15
minutes and at least 1.1x the sellers), Insiders (insider-flagged wallets hold under 10%).

## Picks
- At most one wheel pick per scan: the highest vote share, ties broken by hourly volume over liquidity.
- No new pick on a pool within 2 hours of the last one.
- **Random control:** whenever the wheel picks, one coin is also picked at random (seeded by the scan time) from
  every coin that passed the same filters and the five safety checks, cooldown aside. It answers: do the votes add anything beyond safety?

## Entry, exits and costs
- Entry: the open of the first 1-minute candle at or after the minute after the pick (within 3 minutes, or no fill).
- Exits, checked minute by minute on the pool's real 1-minute candles:
  - stop at 25% below entry (if a candle opens below the stop, the exit is that open);
  - once the price has been 30% above entry, a trailing stop 15% below the highest price so far;
  - both kinds of stop fill 5% below that price, so a 25% stop loses 28.75%;
  - otherwise out at the close of minute 20.
- Costs: the round trip quoted by Jupiter at the moment of the pick for $10, $100 and $1,000, interpolated for the
  actual stake (half charged going in, half coming out), plus $0.05 per swap for network and priority fees
  (an assumption; real bots often pay more to get in first).

## Bankroll lines (each starts at $200)
- **Wheel picks:** 10% of the line's balance per trade.
- **Random pick:** 10% per trade on the random control picks.
- At most 2 open positions per line; minimum trade $1 (below that the line is out of money).
- Sitting out is $200.

## Scorecard (written before any data)
- Early read at 100 graded wheel picks, fair read at 300.
- Main test: the average net result per pick at a $10 stake, wheel vs random. If the wheel can't beat random coins
  that passed the same safety checks, the votes add nothing.
- Also tracked: win rate, how trades end (trail, stop, time), how much went to costs.
- If the wheel still can't beat random at the fair read, the recommendation is to shut the desk down.

## Known limits
- The scan runs about every 10 minutes (GitHub sometimes starts it late), so entries are late compared with a bot
  that watches every second. Coins under about an hour old are skipped until RugCheck has holder data.
- Candle prices are trade prints; fast moves inside a minute can fill worse than the replay assumes.
- Free data only: no smart-money, whale or influencer signals.

## Change log
- 2026-12-17: v1 written.
- 2026-12-17 (after a dry run on live data, before the first pick): LP lock defers to RugCheck's own LP danger flags
  instead of requiring 80% locked, because RugCheck reports 0% locked for pump.fun AMM pools without flagging them; and
  coins RugCheck hasn't indexed yet are labeled "not indexed yet" (still blocked) instead of "Low Liquidity". Both
  changes are about how the data is reported, not about results: no pick had been made.
- 2026-12-21, v2 (approved by the owner): v1 had 267 graded wheel picks averaging -0.7% net at $10, and its $30
  bankrolls ran out. Changes: minimum liquidity $20,000 to $40,000; 1-hour change must be above 0% and at most 30% (was
  a vote, below 300%); bankrolls start at $200 so the flat fees are about 0.5% of a trade; the 50% "video sizing" line
  is retired; stops and trailing stops fill 5% below their trigger (every v1 stop filled at exactly -25%). The two coin
  filters were chosen after looking at v1's results, so v1 can't count as evidence for them. All counts restart at zero.
  v1's files are kept unchanged in data/v1/; the few v1 picks still waiting at the switch stay ungraded.
