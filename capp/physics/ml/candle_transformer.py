"""Candle transformer (TASK 160 / V1-T197): candles as tokens for a small transformer encoder; a context vector of the
present state plus small heads. Not MQ4. L2 (ml layer): pure arrays in, numbers out; the model holds fitted weights.

Idea (TASK 160): read the last W closed candles as a token sequence; self-attention relates every candle to every
other, so the same candle is encoded differently after a rally than inside a range. The aim is not a price forecast
but the present state: a predicted next token is read as P(the current state holds / changes / turns), and the
encoder's context vector is an input for other layers (signal filter, exit layers, regime, similar-setup search).

Token (one per closed candle t, causal: every scale is a trailing statistic that ends at t − 1 or t):
  ret_o, ret_h, ret_l, ret_c   open / high / low / close minus the previous close, / ATR(21) at t − 1
  log_vol                      log(tick volume / trailing median volume over 100 bars, ending at t − 1)
  log_atr                      log(ATR at t − 1 / trailing median ATR over 500 bars): the volatility regime that the
                               ATR scaling removes from the four returns
  hour_sin, hour_cos           time of day (UTC)
The window is W tokens ending at the decision bar (closed); no token, scale or bin uses a later bar.

Model (encoder, bidirectional inside the closed window; a decoder-only causal model sees the same information when it
reads the last position): linear embedding of the token + learned position + timeframe embedding, a CLS token,
``layers`` pre-norm TransformerEncoder layers (d_model, heads, dim_ff, dropout), the CLS output = context vector.
Heads (trained jointly, self-supervised from later bars):
  next     the next candle's close change / ATR in ``n_bins`` classes (train quantiles per timeframe): the "next token"
  turn5    a zz4 pivot (zigzag 4 ATR, hindsight) within the next 5 bars: P(the state turns soon)
  recent   a zz4 pivot within the last 3 bars (confirmed only later): P(the state has just turned)

Evaluation and verdict: docs/design_v1.txt V1-T197 (TASK 160). torch is imported lazily (it is in the genai env,
not in deploy/requirements.docker.txt); nothing here is wired into the bot.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Optional, Sequence

import numpy as np
import pandas as pd

TOKEN_FEATURES = ("ret_o", "ret_h", "ret_l", "ret_c", "log_vol", "log_atr", "hour_sin", "hour_cos")
TF_IDS = {"M1": 0, "M5": 1, "M15": 2, "M30": 3, "H1": 4, "H4": 5}
HEADS = ("next", "turn5", "recent")


def _atr(high, low, close, period: int = 21) -> np.ndarray:
    pc = np.r_[np.nan, close[:-1]]
    tr = np.nanmax(np.c_[high - low, np.abs(high - pc), np.abs(low - pc)], axis=1)
    a = pd.Series(tr).rolling(period).mean().to_numpy(copy=True)
    a[~(a > 0)] = np.nan
    return a


def candle_tokens(open_, high, low, close, volume, time, atr_period: int = 21, vol_n: int = 100,
                  atr_med_n: int = 500) -> np.ndarray:
    """(n, 8) causal token features (TOKEN_FEATURES); rows without a trailing scale are NaN."""
    o, h, l, c = (np.asarray(x, float) for x in (open_, high, low, close))
    v = np.asarray(volume, float)
    a = _atr(h, l, c, atr_period)
    a1 = np.r_[np.nan, a[:-1]]                            # ATR known before candle t opens
    pc = np.r_[np.nan, c[:-1]]
    with np.errstate(invalid="ignore", divide="ignore"):
        rets = np.c_[o - pc, h - pc, l - pc, c - pc] / a1[:, None]
        vm = pd.Series(v).rolling(vol_n, min_periods=vol_n // 2).median().shift(1).to_numpy()
        lv = np.log(np.maximum(v, 1.0) / np.maximum(vm, 1.0))
        am = pd.Series(a).rolling(atr_med_n, min_periods=atr_med_n // 5).median().shift(1).to_numpy()
        la = np.log(a1 / am)
    hr = pd.DatetimeIndex(time)
    ang = 2 * math.pi * (hr.hour.to_numpy() * 60 + hr.minute.to_numpy()) / 1440.0
    X = np.c_[np.clip(rets, -8, 8), np.clip(lv, -4, 4), np.clip(la, -3, 3), np.sin(ang), np.cos(ang)]
    return X.astype(np.float32)


def windows(X: np.ndarray, idx: np.ndarray, w: int) -> np.ndarray:
    """(len(idx), w, F) windows ending at each index (inclusive); the caller keeps idx >= w − 1 and rows finite."""
    off = np.arange(-w + 1, 1)
    return X[idx[:, None] + off[None, :]]


def _build(n_feat: int, d_model: int, heads: int, layers: int, dim_ff: int, dropout: float, w: int, n_bins: int):
    import torch
    from torch import nn

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.inp = nn.Linear(n_feat, d_model)
            self.pos = nn.Parameter(torch.zeros(1, w + 1, d_model))
            self.tf = nn.Embedding(len(TF_IDS), d_model)
            self.cls = nn.Parameter(torch.zeros(1, 1, d_model))
            lay = nn.TransformerEncoderLayer(d_model, heads, dim_ff, dropout, batch_first=True, norm_first=True)
            self.enc = nn.TransformerEncoder(lay, layers, enable_nested_tensor=False)
            self.norm = nn.LayerNorm(d_model)
            self.head_next = nn.Linear(d_model, n_bins)
            self.head_turn5 = nn.Linear(d_model, 1)
            self.head_recent = nn.Linear(d_model, 1)
            nn.init.normal_(self.pos, std=0.02); nn.init.normal_(self.cls, std=0.02)

        def context(self, x, tf):
            b = x.shape[0]
            z = torch.cat([self.cls.expand(b, -1, -1), self.inp(x)], 1) + self.pos + self.tf(tf)[:, None, :]
            return self.norm(self.enc(z)[:, 0])

        def forward(self, x, tf):
            ctx = self.context(x, tf)
            return ctx, self.head_next(ctx), self.head_turn5(ctx)[:, 0], self.head_recent(ctx)[:, 0]

    return Net()


@dataclass
class CandleTransformer:
    """Fit / encode / predict wrapper. ``bins[tf]`` = the next-candle class edges (train quantiles per timeframe)."""

    w: int = 64
    d_model: int = 64
    heads: int = 4
    layers: int = 3
    dim_ff: int = 128
    dropout: float = 0.1
    n_bins: int = 5
    bins: Dict[str, np.ndarray] = field(default_factory=dict)
    state: Optional[dict] = None
    device: str = "cpu"

    def net(self):
        if not hasattr(self, "_net"):
            import torch
            self._net = _build(len(TOKEN_FEATURES), self.d_model, self.heads, self.layers, self.dim_ff, self.dropout,
                               self.w, self.n_bins).to(self.device)
            if self.state is not None:
                self._net.load_state_dict({k: torch.as_tensor(v) for k, v in self.state.items()})
        return self._net

    def fit_bins(self, tf: str, next_ret: np.ndarray) -> np.ndarray:
        q = np.nanquantile(next_ret, np.linspace(0, 1, self.n_bins + 1)[1:-1])
        self.bins[tf] = q
        return q

    def next_class(self, tf: str, next_ret: np.ndarray) -> np.ndarray:
        return np.searchsorted(self.bins[tf], next_ret).astype(np.int64)

    def fit(self, Xw: np.ndarray, tf_id: np.ndarray, y_next: np.ndarray, y_turn5: np.ndarray, y_recent: np.ndarray,
            val: Optional[tuple] = None, epochs: int = 8, batch: int = 512, lr: float = 3e-4, seed: int = 0,
            weights: Sequence[float] = (1.0, 1.0, 1.0), log=print) -> "CandleTransformer":
        """Joint training of the three heads (cross entropy + two BCE), AdamW, cosine decay; keeps the best epoch on
        ``val`` = (Xw, tf_id, y_next, y_turn5, y_recent) by the summed loss."""
        import torch
        from torch import nn
        torch.manual_seed(seed); rng = np.random.default_rng(seed)
        net = self.net(); dev = self.device
        opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=0.01)
        steps = epochs * math.ceil(len(Xw) / batch)
        sch = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=steps, pct_start=0.1)
        ce, bce = nn.CrossEntropyLoss(), nn.BCEWithLogitsLoss()
        def loss_of(xb, tb, a, b, c):
            _, ln, lt, lr_ = net(xb, tb)
            return weights[0] * ce(ln, a) + weights[1] * bce(lt, b) + weights[2] * bce(lr_, c)
        T = lambda x, dt: torch.as_tensor(x, dtype=dt, device=dev)
        best, best_state = np.inf, None
        for ep in range(epochs):
            net.train(); perm = rng.permutation(len(Xw)); tot = 0.0
            for i in range(0, len(perm), batch):
                j = perm[i:i + batch]
                l_ = loss_of(T(Xw[j], torch.float32), T(tf_id[j], torch.long), T(y_next[j], torch.long),
                             T(y_turn5[j], torch.float32), T(y_recent[j], torch.float32))
                opt.zero_grad(); l_.backward(); nn.utils.clip_grad_norm_(net.parameters(), 1.0); opt.step(); sch.step()
                tot += float(l_) * len(j)
            msg = f"epoch {ep + 1}/{epochs} train {tot / len(Xw):.4f}"
            if val is not None:
                net.eval(); vl = 0.0
                with torch.no_grad():
                    for i in range(0, len(val[0]), 4096):
                        s = slice(i, i + 4096)
                        vl += float(loss_of(T(val[0][s], torch.float32), T(val[1][s], torch.long), T(val[2][s], torch.long),
                                            T(val[3][s], torch.float32), T(val[4][s], torch.float32))) * len(val[0][s])
                vl /= len(val[0]); msg += f" val {vl:.4f}"
                if vl < best:
                    best = vl; best_state = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
            log(msg)
        if best_state is not None:
            net.load_state_dict(best_state)
        self.state = {k: v.detach().cpu().numpy() for k, v in net.state_dict().items()}
        return self

    def predict(self, Xw: np.ndarray, tf_id: np.ndarray, batch: int = 4096) -> Dict[str, np.ndarray]:
        """context (n, d_model), p_next (n, n_bins), p_turn5, p_recent."""
        import torch
        net = self.net(); net.eval(); out = {"context": [], "p_next": [], "p_turn5": [], "p_recent": []}
        with torch.no_grad():
            for i in range(0, len(Xw), batch):
                x = torch.as_tensor(Xw[i:i + batch], dtype=torch.float32, device=self.device)
                t = torch.as_tensor(tf_id[i:i + batch], dtype=torch.long, device=self.device)
                ctx, ln, lt, lr_ = net(x, t)
                out["context"].append(ctx.cpu().numpy()); out["p_next"].append(torch.softmax(ln, 1).cpu().numpy())
                out["p_turn5"].append(torch.sigmoid(lt).cpu().numpy()); out["p_recent"].append(torch.sigmoid(lr_).cpu().numpy())
        return {k: np.concatenate(v) if v else np.zeros(0) for k, v in out.items()}
