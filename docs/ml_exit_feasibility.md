# ML exit feasibility: can a losing trade's recovery be predicted? (2026-12-03)

**Question (after TASK 47):** could a model tell, at the moment a `s10_guard`-style trade is losing, whether it will come back or keep falling? If so, an ML loss exit would have a basis.

## Setup

**Data:** USDJPY, 60 days (`logs/bars/4_M1_2026-10-02_2026-12-03.csv`), on M1, M5 and M15.

**Samples ("virtual trades"):**
- Every onset of the S8 / S10 entry (candle vote, both pt2 scores ≥ 0.6) is a virtual trade, filled at the next open.
- This gives far more samples than the ~220 real one-at-a-time trades.
- A trade that first reaches +RET is a retention win and is dropped.
- Otherwise the first close at −T is the **trigger**.

**Label at the trigger:**
- **recovered:** the close returns to +2 p before −F.
- **failed:** the close reaches −F first.
- Unresolved at the data end: dropped.

**Thresholds per timeframe:**

| TF | T (trigger) | F (fail) | RET |
|---|---|---|---|
| M1 | 10 p | 40 p | 3 p |
| M5 | 20 p | 80 p | 5 p |
| M15 | 30 p | 120 p | 8 p |

**What "failed" means:** it is "goes 4× deeper first", not "never recovers". Many of these trades still come back later when held. This makes the label an easier and more balanced target than true stuck trades, which are rare.

**Features** (closed trigger bar, signed with the trade side):
- IMA 5 / 14 / 30 / 60 / 120 / 240 slopes
- distance to IMA 30 / 120 / 240 (pips and ATR)
- ATR, ADX
- 60-bar range / ATR, 60-bar return
- relative tick volume
- hour
- pt2 scores
- bars since entry

**Models:** logistic regression and gradient-boosted trees, walk-forward in time (5 blocks: train on all earlier blocks, test on the next).

## Results

| TF | samples | failed | best single feature AUC | walk-forward AUC (LR / GBM) | failure rate in the top-10 % predicted risk vs base |
|---|---|---|---|---|---|
| M1 | 1412 | 31 % | 0.55 (60-bar range / ATR) | **0.52 / 0.49** | 32 % vs 31 % |
| M5 | 260 | 30 % | 0.63 (IMA5 slope) | 0.56 / 0.52 | 60 % vs 33 % (12 of 68 failures) |
| M15 | 101 | 28 % | 0.64 (ATR) | 0.37 / 0.45 | 17–33 % vs 32 % |

AUC 0.5 = coin flip.

## Findings

1. **M1: no information.**
   - With 1129 out-of-sample cases, both models are at chance.
   - No feature separates trades that recover from trades that fall further.
   - At −10 p on M1, what happens next is noise as far as these features can see.
2. **M5: a faint signal, too weak to trade.**
   - The riskiest 10 % fail about twice as often as the base rate.
   - But that decile catches only 12 of 68 failures, and the sample is small (260).
   - A cut would also cut recovering trades. A "failed" trade often recovers later under `s10_guard` anyway.
3. **M15: too few samples to say anything.**
4. **Consistent with TASKs 38–47.** Every rule-based loss cover lost because early losses are mostly unpredictable pullbacks. The model confirms it: the features we have carry little or no forward information at the point of loss.

## Verdict

An ML loss exit isn't viable with these features on this data.

**What could change that:**
- **More history.** A year or more of M1 would show whether the M5 hint is real.
- **Different information.** News / calendar times, session opens, quote pressure (tick-volume logging, V1-T51), or higher-timeframe structure.

Until then, the only roughly neutral bottom net remains the wide ATR stop (TASK 44 review §6).

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/feas.py <minutes> <bars.csv>` (scratch).
