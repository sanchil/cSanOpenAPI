# TASK 49: one action per candle (review, no code change)

Date: 2026-12-04.

**The rule:**
- A candle holds at most one action: one open or one close.
- A trade opened on a candle can close only from the next candle on.
- A candle that closed a trade does not also open one.

## How the Python bot schedules orders today

1. **One decision per closed bar.**
   - The signal cycle (`CTraderApp._apply_live_trendbar` → `run_signal_cycle`) runs once, when the live trendbar's minute rolls over.
   - It decides on the bar that just closed (shift 1) and sends any order at the start of the new candle.
   - Same-minute trendbar updates only update the forming bar.
   - No signal, strategy, ProfitTrail or exit runs per tick.
2. **One order per decision.**
   - `OrderExecutor.handle_signal` either closes (position open and the signal is CLOSE or opposite) or opens (flat and BUY / SELL), never both.
   - It never reverses in the same cycle.
   - It skips while an order for the symbol is pending.
3. **The rule therefore holds by construction:**
   - Open: decided at the close of candle X−1, filled at the open of candle X.
   - Earliest close: decided at the close of X, filled at the open of X+1 (the next candle).
   - A close filled in candle X allows the earliest re-open at X+1.
   - Each candle carries at most one order.
4. **`tools/replay.py` uses the same timing** (decision on the closed bar, fill at the next open, `_execute` = executor policy). All replay results so far already obey the rule, so it changes no reported numbers.

## MQ4 for comparison

MQ4 ran on every tick, so it needed an explicit guard:
- `SanUtils::hasTradedCurrentBar` returns true when an open order's `OrderOpenTime() >= Time[0]`.
- `openOrder` requires `!candleTraded` and `currBarOrders < 1`.

**Gap in MQ4:** it only scans orders that are still open. A trade opened and closed inside the same candle no longer counts, so MQ4 could re-open on that candle. The Python bar-close design doesn't have this gap.

## Edge cases where the guarantee is not explicit

1. **Bar-gap resync (V1-T39).**
   - After a host sleep, `_on_resync_bars` runs one cycle after reloading the history.
   - If the reloaded history ends one minute before the triggering live bar, the next live trendbar can start a second cycle within the same wall-clock minute.
   - That could close in one cycle and open in the next, inside one candle.
   - This is rare and needs a sleep.
2. **Synthetic-bar fallback.** It runs only until live trendbars arrive; it uses wall-clock bar starts and also cycles once per bar.
3. **Fill latency.** A close that is not yet confirmed at the next bar is covered by the executor's pending-order skip, not by a candle check.
4. **Future intrabar exits** (tick-level stop, ATR disaster stop on ticks, tick trailing) would break the guarantee unless a guard is added.

## Effect on the current signals

None. Strategy_8 / Strategy_10 with the candle vote, and every slope signal, decide once per closed bar, so every live and replay trade already follows the rule.

The rule does **not** add a cool-down: after a Strategy_10 retention close on candle X, a new entry is allowed on candle X+1. That is the immediate re-entry behaviour seen in the slope-entry review.

## Recommendation

- **No change needed for today's bar-close design.**
- **If an explicit guard is wanted** (cheap insurance for the resync edge and for any future tick-level exit):
  - keep `last_action_bar[symbol]` in the executor or `CTraderApp`;
  - skip any order whose candle start equals it.
- **Separate question:** whether to add a re-entry cool-down of N candles after a close. That changes trade counts and would need a replay.
