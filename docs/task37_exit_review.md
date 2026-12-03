# TASK 37 — Exit strategy 4 (EMA position + slope alignment): review

Date: 2026-12-03. Status: **review only, nothing implemented** (TASK 37: "Review this exit strategy first before implementation").
Entry unchanged: Strategy_10's flat entry (`peak_trough_sig_v2` BUY/SELL, both scores ≥ 0.6).

## 1. The rule as written

Three EMAs (fast, mid, slow): (5, 15, 30), (15, 30, 60) or (30, 60, 120).

```
CLOSE if (A or B) and C
  A: trade is BUY  and close < slow EMA
  B: trade is SELL and close > slow EMA
  C: fast and mid EMA slopes are "aligned opposite or have opposite signs"
```

The intent: price crossing the slow EMA alone fires on sharp spikes, so C stops the exit from reacting to them. Gradual slopes mark steady trends, and those are what exits should key on. The slope thresholds are to be tuned in later iterations.

## 2. Review of the design

1. **Condition C has two readings, and they behave differently.**
   - *against*: the fast and mid slopes both point against the trade, which confirms a reversal.
   - *split*: the fast and mid slopes have opposite signs to each other, a turning point (fast already turned, mid not yet). This is closer to your example "medium slope near flat, fast slope dipping gradually".
   - The replay tested both, plus A/B alone as a reference.
2. **C measures direction (sign) only, never steepness.** The stated purpose is to hold through steep moves and exit on gradual ones. That needs magnitude bands, for example: exit only when |fast slope| is inside [lo, hi] pips/bar and |mid slope| < flat. As written, a steep spike through the slow EMA with both slopes turned against the trade still exits immediately. The *against* reading fires exactly on steep reversals.
3. **A/B is in practice a loss exit.** When a BUY's close is below the slow EMA, the trade is usually under water: the entry happened above or near the EMAs. Win rates of the exits are 12–36 %. This conflicts with your rule for noisy timeframes ("switch off the bottom-end loss cover", `docs/traderule.txt`), and it is where the losses come from.
4. **Lag and churn.** By the time price is past the slow EMA and the slopes have turned, most of the adverse move has happened. The entry signal then re-enters on the next strong bar. On M1, Exit 4 makes 200–820 trades where `s10_guard` makes 40, and costs (≈1.4 pips each) dominate.
5. **EMA versus the existing MAs.** `IndData.ima*` are SMMA (MQ4 parity); an SMMA(n) moves like an EMA(2n−1). There is no EMA5/15/30/60/120 series today (only the regime trend lens' EMA15). Exit 4 needs its own EMAs, or a mapping such as SMMA30 ≈ EMA60. The prototype computes true EMAs of closes.
6. **Where it fits.** As a *loss cover on higher timeframes* (your philosophy), not as the M1 exit.

## 3. Replay (prototype, scratchpad only)

USDJPY 2026-10-07..21 (range-bound, in-sample).
- **Costs:** net of 0.3 pip spread + 0.70 USD per trade. Mark-to-market (mtm) counts the open trade at the last close.
- **Slopes:** EMA of closes, over 3 bars, in pips/bar, sign only (no thresholds yet).
- **Columns:** maxDD = worst equity drawdown, MAE = worst adverse excursion of a single trade, both in pips. `+ret` also keeps Strategy_10's 95 % profit retention.

Best and representative variants (all 16 variants per timeframe are in the prototype output):

| TF | variant | trades | win % | avg bars | mtm USD | maxDD p | worst MAE p |
|---|---|---|---|---|---|---|---|
| M1 | **s10_guard (current)** | 40 | 90 | 307 | **+35.17** | −112.3 | −110.2 |
| M1 | e15/30/60 split | 215 | 29 | 66 | −110.81 | −126.2 | −49.6 |
| M1 | e30/60/120 against | 332 | 21 | 43 | −293.55 | −106.7 | −20.9 |
| M1 | e5/15/30 A/B only | 819 | 18 | 15 | −684.02 | −89.7 | −20.9 |
| M5 | **s10_guard (current)** | 40 | 72 | 63 | **+75.37** | −86.0 | −82.9 |
| M5 | e15/30/60 against | 87 | 33 | 30 | −13.05 | −90.0 | −19.9 |
| M5 | e5/15/30 split | 64 | 33 | 39 | −31.32 | −151.8 | −51.2 |
| M5 | e5/15/30 against + ret | 246 | 49 | 7 | −213.72 | −122.3 | −33.9 |
| M15 | s10_guard (current) | 8 | 38 | 56 | −17.57 | −129.8 | −120.5 |
| M15 | e15/30/60 split + ret | 46 | 57 | 15 | −35.62 | −128.9 | −67.1 |
| M15 | e15/30/60 split | 11 | 36 | 71 | −75.50 | −155.2 | −77.4 |
| M15 | e30/60/120 against | 32 | 19 | 26 | −227.69 | −348.0 | −32.7 |

Findings:
- **Every Exit 4 variant loses on every timeframe.** It never beats `s10_guard` on mark-to-market.
- **Its one benefit is the tail.** The worst single-trade loss drops from −83…−120 pips to −20…−35 pips (*against* / A-B only). That is the job of a loss cover, and here it costs far more than it saves.
- **Adding profit retention (`+ret`) makes it worse.** Cutting losers frees the entry signal to trade 3–6× more often.
- ***split*** (the reading closest to your "medium flat, fast dipping" example) **is the least bad**, especially with 15/30/60. It holds longer (66–71 bars) and cuts less, so it is the variant worth tuning if Exit 4 goes ahead.
- **Data caveat:** one range-bound in-sample window, where holding losers pays. A trending window (60-day fetch) is where a loss cover earns its keep; the numbers above can't show that.

## 4. Recommendation

1. **Don't use Exit 4 as the main exit on M1/M5.** It is a loss exit, and on noisy timeframes it books exactly the losses your rules say to leave open.
2. **If it is built, build it as an optional loss cover for Strategy_10 on M15 and above,** next to retention: retention takes profits, Exit 4 only acts on losing trades.
   - **Condition C:** use the *split* reading on EMA 15/30/60.
   - **Slope bands** (the "tune in iterations" step): e.g. exit only if |fast| is between 0.05 and 0.5 pips/bar (gradual, not a spike) and |mid| < 0.1 (flattening). That makes "gradual" a real test instead of a sign check.
   - **Placement:** an opt-in Strategy_10 profile option, e.g. `s10_exit4=(15,30,60,"split")`, with EMAs computed inside the strategy. The live default stays unchanged.
3. **Validate it on the 60-day data,** including a sustained trend against open trades. That case is the only reason to have a loss cover.

## 5. Decisions for the user

1. Which reading of Condition C: *against* (confirmed reversal) or *split* (turning point)?
2. Does Exit 4 replace profit retention, or sit beside it as a loss cover only?
3. Which timeframes (my suggestion: M15+ only)?
4. Do you want slope-magnitude bands in the first build, or sign-only first?

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t37.py <minutes>` (replay subclass of CStrategies; scratch, may be cleared).
