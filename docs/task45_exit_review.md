# TASK 45: Strategy_10 guard phase split by trade sign (review, not implemented)

Date: 2026-12-03. Data: USDJPY, `logs/bars/4_M1_2026-10-02_2026-12-03.csv` (60 days). Replay as in `docs/task44_slope_retention_review.md` §6:
- decision on the closed bar, fill at the next open
- costs 0.3 p + 0.70 USD per trade
- mtm includes the open trade

## Proposal

**While the peak is below the guard (5 p):**
- trade positive → only closeOnProfitPercentage (as today)
- trade negative → only peak_trough: CLOSE / SIDEWAYS / opposite closes

**Past the guard:** unchanged; both exits monitor the trade.

## How `s10_guard` actually exits today

| TF | exits | by retention | by peak_trough (past guard) | avg peak at exit | avg exit | median exit / peak |
|---|---|---|---|---|---|---|
| M1 | 220 | 219 | 1 | +5.5 p | +3.8 p | 0.76 |
| M5 | 87 | 87 | 0 | +8.8 p | +5.1 p | 0.62 |
| M15 | 38 | 38 | 0 | +12.8 p | +6.1 p | 0.52 |

**peak_trough almost never closes a trade.**
- Retention arms at a peak of about 2.3–2.8 p and closes on the first bar that gives back more than 5 % of the peak.
- So nearly every trade exits by retention before or just after its peak passes the 5 p guard.
- The early exits ("missing the top") therefore come from the 95 % retention, sampled on bar closes, not from peak_trough.
- The proposal doesn't touch that part.

## Replay

| variant | M1 trades | M1 mtm USD | M5 trades | M5 mtm USD | M15 trades | M15 mtm USD |
|---|---|---|---|---|---|---|
| `s10_guard` (today) | 220 | **+297.26** | 87 | **−27.42** | 38 | **−124.02** |
| proposal (CLOSE / SIDEWAYS / opposite when negative) | 5774 | −5144.68 | 1296 | −1440.63 | 460 | −837.64 |
| proposal, opposite signal only | 3677 | −3055.43 | 917 | −1117.67 | 330 | −607.39 |
| proposal + 40 × ATR net | = proposal | | = proposal | | = proposal | |
| `s10_guard` + 40 × ATR net | 289 | +92.29 | 95 | −52.01 | 38 | −124.02 |

The negative-trade closes average −1.7 p (M1), −4.2 p (M5) and −8.3 p (M15):
- M1: 3986 closes
- M5: 731 closes
- M15: 244 closes

## Findings

1. **The proposal turns `s10_guard` back into `s8_candle`.**
   - A fresh trade is almost always negative at first (spread plus the entry bar).
   - peak_trough is noisy bar to bar, so it closes most trades within a few bars at a small loss.
   - The candle vote then re-enters at once.
   - Result: 26× more trades on M1, win rate 89 % → 28 %, and costs swamp the gross.
   - This is the same churn seen with every loss cover so far (§6 / §7 of the TASK 44 review).
2. **Using only the opposite signal halves the churn but still loses heavily.**
3. **The secondary net never fires on top of the proposal,** because the proposal already closes every losing trade early.
4. **The edge of `s10_guard` is that it never closes at a loss.** On M1, 95 % of trades at −10 p recover. Any exit in the negative zone that reacts to the inner signal gives that edge away.

## Verdict

- **Don't implement the proposal.**
- **To catch more of the top,** the lever is the retention exit, not peak_trough. Candidates to replay:
  - a looser retention (keep 60–80 % instead of 95 %)
  - a retention that scales with the peak
  - past the guard, hand the exit to peak_trough alone
- **For the bottom,** the only roughly neutral net found so far is a very wide ATR stop (40 × ATR on M1, 20 × ATR on M5 / M15). It costs about 200 USD on M1 over these 60 days.

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t45.py <minutes> <bars.csv>` (scratch).
