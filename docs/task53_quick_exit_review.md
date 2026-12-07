# TASK 53 — EXIT 9: quick exit on signal failure + cooling period

Date: 2026-12-04. Review and replay only. No code change; the test harness is
`t53.py` in the session scratchpad.

## The idea

The entry signal is assumed to be accurate. If the trade moves its way within a
few bars, let the profit exit (s10_guard) harvest it. If not, the signal has
failed (a trend failure, a reversal or a pullback): exit quickly, then cool off
for 5–10 candles before a new entry. The cooling applies only after a failure
exit, never after a normal close.

## Evaluation of the design

- **This is TASK 46 (EXIT 6) plus two changes:** a "did it ever work" check in
  place of "negative at bar N", and a cooling period. TASK 46 lost because
  closing a not-yet-positive trade cuts trades that would have recovered. The
  TASK 52 follow-up measured this: 75–91 % of trades not positive after N bars
  still ended positive.
- **The success check is the key choice,** so three were tested:
  - `close`: a closed bar in profit (> 0 p).
  - `touch1`: an intrabar favourable move of at least 1 p (the bar's high for a
    BUY, its low for a SELL). This is the nearest bar-level stand-in for "a few
    ticks on the same candle".
  - `armed`: a closed bar at the profit exit's arming level (≈ 2.78 p).
- **One action per candle (TASK 49) holds.** The failure close fills at the
  next bar's open, and the cooling counts closed bars after that.
- **Never-armed trades are the only ones that get stuck** (TASK 52 follow-up),
  so a failure check aimed at them is the right target. The question is whether
  it can be made early without cutting the recoverers.

## Replay

Setup: candle vote + s10_guard (live) + EXIT 9. N = 10 / 20 bars, success =
`close` / `touch1` / `armed`, cooling = 0 / 10 / 60 bars. Costs: 0.3 p + 0.70 USD
per trade. USD figures are mark-to-market, including the open trade. "fails" =
failure exits; "fail p" = their average result.

| one year, net USD | M1 | M5 | M15 |
|---|---|---|---|
| **base s10_guard** | **+893** (worst −64 p) | +657 (worst −422 p) | +160 (worst −751 p) |
| N10 close cool0 / 10 / 60 | +626 / −265 / +770 | +131 / −75 / −142 | +127 / −33 / −269 |
| N20 close cool0 / 10 / 60 | −258 / +469 / +561 | +145 / +523 / −249 | +107 / −151 / −273 |
| N10 touch1 cool0 / 10 / 60 | +130 / +433 / +473 | +634 / +772 / +648 | **+197** / −149 / −145 |
| N20 touch1 cool0 / 10 / 60 | +111 / +80 / +256 | +688 / **+844** / +705 | −118 / −148 / −39 |
| N10 armed cool0 / 10 / 60 | −23991 / −16465 / −6571 | −6379 / −4765 / −1852 | −2098 / −1294 / −154 |
| N20 armed cool0 / 10 / 60 | −16622 / −14000 / −7154 | −4944 / −3625 / −2678 | −973 / −1465 / −1249 |

M1 over 60 days: base +297. Best EXIT 9 setting: +146 (N10 close cool60).
Every setting is lower.

Failure exits per year with `touch1`: M1 59–159, M5 24–41, M15 6–15. They
average −6 to −10 p (M1), −13 to −22 p (M5) and −20 to −34 p (M15).

## Findings

1. **`armed` as the success test is a disaster everywhere.** Half of all trades
   haven't reached +2.8 p in 10–20 bars, so the trade count rises 10–50×.
2. **`touch1` works best and fires rarely.** A trade that never moves 1 p its way
   in 10–20 bars really is a failed signal. On M5 it beats the base in every
   setting (+634 to +844 vs +657, 9–10 of 10 positive months). On M15 one setting
   beats it (N10, no cooling, +197 vs +160, worst trade −341 vs −751).
3. **On M1, the live timeframe, every setting is worse than the base.**
   - Over the year: the best is +770 (N10 close cool60) against +893.
   - Over 60 days: the best is +146 against +297.
   - M1 noise makes 10–20 bars too short a test: many trades take longer and
     still win.
4. **Cooling has no consistent effect.** Results jump between 0, 10 and 60 bars
   (e.g. M1 N10 close: +626 / −265 / +770). A single stuck trade lands in or out
   of the book depending on the timing. The cooling period isn't what makes
   the difference. In TASK 52 a long cooling helped after loss closes, which
   are deeper and rarer.
5. **The stuck trade isn't always caught.** On M5 the worst trade stays at −356 p
   in most `touch1` settings. Some stuck trades did move 1 p their way early on,
   then reversed for good.

## Verdict

- **Not for live M1.** It costs 13–80 % of the base profit on M1, over 60 days
  and over the year.
- **A promising candidate on M5:** `touch1`, N = 10–20, short or no cooling. It
  beats the base by up to +28 % with the same drawdown. This is a single year on
  one pair. It would need a second year or another pair before trusting it, and
  a profile only if the bot ever moves to M5.
- **The idea itself is sound when the check is cheap and specific.** "Never moved
  even 1 p in my direction" is a real failure signal. "Not yet in profit" or
  "not yet +2.8 p" isn't one.
- Nothing is wired. A failure close is a loss close, which changes the no-SL
  execution policy, so it's the user's decision.

## Follow-up: immediate exit on the closing price (2026-12-05)

User request: judge the trade at once on closing prices only. If the trade
hasn't moved its way, close it and wait 10–15 bars before a new entry.
Test: success = a closed bar in profit, judged at bar N = 1 (the entry bar's
own close), 2 or 3. Cooling: 0 / 5 / 10 / 15 / 30 bars after a failure close.
`touch1` at N = 1 was run for comparison. One year, net mtm USD:

| | M1 (live) | M5 | M15 |
|---|---|---|---|
| **base s10_guard** | **+893** | **+657** | **+160** |
| N1 close cool 0 / 5 / 10 / 15 / 30 | +81 / −278 / −376 / −406 / −433 | −539 / −249 / −448 / −555 / −393 | −426 / −247 / −562 / −236 / −170 |
| N2 close cool 0 / 5 / 10 / 15 / 30 | −308 / −97 / −76 / −15 / +171 | +71 / +207 / +419 / −228 / −506 | −384 / −253 / −226 / −330 / −183 |
| N3 close cool 0 / 5 / 10 / 15 / 30 | −266 / −199 / +200 / +112 / +492 | +453 / +258 / +591 / +64 / −21 | −73 / −162 / −56 / +88 / −156 |
| N1 touch1 cool 10 / 15 | −196 / −114 | +406 / +379 | +255 / −67 |

M1 over 60 days: base +297; best +67 (N3 cool15).

- **Judging at the first close fails about half of all entries** (M1: 600 a
  year, M5: 270–940). Win rates drop from 75–89 % to about 40 %. The entry bar
  usually closes slightly against the trade even on winners: spread, noise, and
  the candle vote enters after the move has shown itself.
- **No setting beats the base on M1 or M5.** The one exception is `touch1` on
  M15 (+255 vs +160), as in the main test. Waiting 3 bars is better than 1,
  but still below the base.
- **The cooling length has no consistent effect** (M1 N3: +200 / +112 / +492 for
  10 / 15 / 30 bars; M5 N2: +419 at 10, −228 at 15).
- **Verdict:** an immediate exit on the closing price doesn't work for this
  entry. If a quick-fail exit is pursued, it needs the candle's high / low
  (`touch1`, known at bar close, no live data needed) and a check of 10–20 bars,
  and then only on M5 / M15.

## Follow-up: touch with an ATR threshold and a time window (2026-12-05)

User request: test touch1 with an ATR-based threshold and a time window.
Success = a closed bar's high (BUY) / low (SELL) at least T pips beyond the entry
within the first W minutes. T = 1 p fixed, or k × ATR pips (ATR of the last closed
bar at the first in-trade bar). W = 30 / 60 / 120 / 240 min. Cooling after a
failure close: 0 or 60 min. Script: `logs/scratch/t53c.py` (git-ignored).

One year, net mtm USD, cooling 0 / 60 min:

| T (median p: M1 / M5 / M15) | W | M1 (base +893) | M5 (base +657) | M15 (base +160) |
|---|---|---|---|---|
| 1 p | 30 | +130 / +280 | **+799** / +205 | **+515** / −142 |
| 1 p | 60 | +281 / +531 | **+858** / **+700** | **+585** / **+549** |
| 1 p | 120 | +468 / +336 | **+886** / **+706** | **+511** / **+174** |
| 1 p | 240 | +599 / +748 | +587 / +630 | −126 / −127 |
| 0.25 ATR (0.7 / 1.4 / 2.4) | 30 | +190 / +735 | +348 / +368 | +141 / +82 |
| 0.25 ATR | 60 | +56 / +430 | +537 / **+1176** | **+372** / **+212** |
| 0.25 ATR | 120 | +453 / +58 | **+1372** / **+1318** | −239 / −260 |
| 0.25 ATR | 240 | +527 / +556 | **+1365** / **+1342** | −93 / −136 |
| 0.5 ATR (1.3 / 2.6 / 5) | 30–240 | −197 … +587 | −373 … +436 | −772 … −59 |
| 1 ATR (2.6 / 5.4 / 9) | 30–240 | −1354 … −15 | −2159 … −367 | −2220 … −749 |

M1 over 60 days (base +297): every setting is lower; the best is +233
(1 p or 0.25 ATR, 240 min).

- **M1 (live): nothing beats the base.** The best settings come close (1 p /
  240 min / 60 min cooling +748; 0.25 ATR / 30 min / 60 min cooling +735). Several
  settings also create a stuck trade (−450 to −598 p) that the base never had:
  a failure close and re-entry put the book into a worse trade.
- **M5: the best result of any exit test.** 0.25 ATR (≈ 1.4 p) with a 60–240 min
  window gives +1176 to +1372 against +657, with 9–10 of 10–11 months positive and
  the worst trade at −120 p against −422 p. A fixed 1 p with 30–120 min gives
  +799 to +886.
- **M15:** a fixed 1 p with 30–120 min gives +511 to +585 against +160 (worst trade
  −84 vs −751 p). 0.25 ATR (≈ 2.4 p) is weaker.
- **The threshold works as an absolute size, about 1–1.5 p.** Above about 2.5 p
  (0.5–1 ATR on M5 / M15) it cuts good slow starters and loses, like `armed`.
  ATR scaling helps only where 0.25 ATR lands near 1–1.5 p (M5).
- **Windows in time (1–4 h) beat windows in candles.** On M15, 30–120 min
  (2–8 candles) beats the earlier 10–20 candle check.
- **Cooling stays inconsistent.**
- **Verdict:** a strong candidate for M5 (and M15), still one year on one pair.
  Not for M1. Nothing wired; a failure close is a loss close (user decision).

## Follow-up: H1 (2026-12-06)

Same frame on H1 (built from the one-year M1 file), windows 2 / 4 / 8 / 10 / 20 h,
no cooling. Script: `logs/scratch/t53h.py`. Net mtm USD, trades, win %:

| setup | 2 h | 4 h | 8 h | 10 h | 20 h |
|---|---|---|---|---|---|
| base s10_guard: 93 trades, 60 %, **+218**, worst −741 p | | | | | |
| touch 1 p | = base (0 fails) | = base | = base | = base | = base |
| touch 0.25 ATR (≈ 5 p) | +359 (213, 44 %) | +435 (149, 48 %) | **+695** (144, 53 %) | **+690** (132, 53 %) | **+710** (133, 56 %) |
| close | −284 (488, 36 %) | −201 (447, 39 %) | +123 (386, 46 %) | −11 (372, 46 %) | −340 (317, 53 %) |
| armed | −1039 (745, 32 %) | −745 (658, 37 %) | −444 (545, 45 %) | −591 (523, 46 %) | −338 (426, 52 %) |

- A 1 p touch never fails on H1: an hour candle almost always wicks 1 p each way, so it
  changes nothing. 0.25 ATR (≈ 5 p) is the H1 equivalent and works: +690 to +710 against
  +218 with 8–20 h windows, worst trade −125 to −168 p against −741 p, only 8–13
  failure closes a year.
- The useful touch size scales with the timeframe after all: ≈ 1 p on M1–M15 is the
  same idea as ≈ 5 p on H1 ("did it move a meaningful bit my way at all").
- close and armed lose on H1 at every window, as elsewhere.
