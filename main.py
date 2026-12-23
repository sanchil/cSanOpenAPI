#!/usr/bin/env python3
"""Trading app entry: csys connectivity + capp business loop.

Usage:
    python main.py              # live: sends market orders (profile guard)
    python main.py --dry-run    # signals + simulated orders, nothing sent
    CTRADER_DRY_RUN=1 python main.py   # same, via env / .env
    python main.py --profile candle_sloping
                                # V1-T57 strategy profile: strategy + signal mode +
                                # exit rule + market firewall + trail in one name
                                # (env CTRADER_PROFILE; --list-profiles shows them;
                                # old names such as s10_guard still work, TASK 69)
    python main.py --log-level debug --ml-capture
                                # trade log level (off|bar|signals|debug, default
                                # signals; env CTRADER_LOG_LEVEL) → logs/trade_<UTC day>.log;
                                # --ml-capture (env CTRADER_ML_CAPTURE=1) → logs/ml/*.csv
Overrides on top of the profile (flag > env > profile), for experiments:
    --pt-mode, --profit-trail, --firewall, --firewall-policy,
    --firewall-volume-policy (env CTRADER_PT_MODE, CTRADER_PROFIT_TRAIL,
    CTRADER_FIREWALL, CTRADER_FIREWALL_POLICY, CTRADER_FIREWALL_VOLUME_POLICY)
KineticV4 (Strategy_4, TASK 156): profiles kinetic / kinetic_manual, options --kv4-* (env CTRADER_KV4_*):
    python main.py --dry-run --timeframe M15 --profile kinetic
    python main.py --timeframe M15 --profile kinetic --kv4-exit manual --kv4-reentry fresh
    python main.py --profile kinetic --kv4-trade-q 0.8 --kv4-gate 0.5 --kv4-base-hours 6
"""

import argparse
import os
import sys

from capp.signals.regime import FIREWALL_POLICIES, FW_VOLUME_POLICIES
from capp.strategies import DEFAULT_PROFILE, PROFILE_ALIASES, PROFILES, STRAT_KINETIC, get_profile, with_overrides
from capp.strategies.profiles import KV4_EXITS, KV4_REENTRY

# TASK 156: KineticV4 options (flag --kv4-<name>, env CTRADER_KV4_<NAME>) → profile field, type, help
KV4_OPTIONS = (
    ("exit", "kv4_exit", str, "exit: signal (all three slopes flat, or the opposite signal) | manual "
                              "(no automatic exit; close by hand)"),
    ("reentry", "kv4_reentry", str, "after an exit: any (wait --kv4-wait bars) | fresh (the signal must "
                                    "leave the trade zone once first)"),
    ("trade-q", "kv4_trade_q", float, "adaptive trade level: quantile of |ss| over the window (default 0.9)"),
    ("trade-level", "kv4_trade_level", float, "fixed trade level in ATR per bar (0 = adaptive, default)"),
    ("flat", "kv4_flat", float, "flat level of fs / ss in ATR per bar (default 0.05)"),
    ("base-q", "kv4_base_q", float, "base level TLb: quantile of |bs| over the window (default 0.8; "
                                    "base flat = TLb / 6)"),
    ("gate", "kv4_gate", float, "entry needs the base beyond gate x TLb on the trade's side (default 0.75)"),
    ("window-days", "kv4_window_days", float, "days of bars for the adaptive levels (default 10)"),
    ("wait", "kv4_wait", int, "bars without entries after an exit (default 1)"),
    ("base-hours", "kv4_base_hours", float, "base SMMA lookback in hours (default 8: M1 480 bars ... H1 8)"),
)
from capp.signals.signals import PT_MODES
from capp.strategies.firewall import MODES as FIREWALL_MODES, normalize_mode
from capp.dataset import PRESETS as DATASET_PRESETS, DatasetConfig
from capp.tradelog import LEVELS, TradeLogConfig


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


def _env(name: str):
    v = os.getenv(name, "").strip()
    return v or None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="cTrader Open API trading app")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="log signals and simulated orders; send no orders (also: CTRADER_DRY_RUN=1)",
    )
    parser.add_argument(
        "--log-level",
        choices=tuple(LEVELS),
        default=os.getenv("CTRADER_LOG_LEVEL", "signals"),
        help="trade log level (off | bar | signals | debug); files in logs/, one per UTC day",
    )
    parser.add_argument(
        "--ml-capture",
        action="store_true",
        help="also write per-bar feature rows to logs/ml/features_<day>.csv",
    )
    parser.add_argument(
        "--profile",
        choices=tuple(PROFILES) + tuple(PROFILE_ALIASES),
        default=None,
        metavar="NAME",
        help=f"strategy profile (V1-T57; default {DEFAULT_PROFILE}; env CTRADER_PROFILE; see --list-profiles)",
    )
    parser.add_argument(
        "--timeframe",
        type=str.upper,
        choices=("M1", "M5", "M15", "M30", "H1", "H4", "D1"),
        default=None,
        help="bar timeframe (V1-T110; default M1; env CTRADER_TIMEFRAME). H4 / D1 for zigzag / zigzag_split",
    )
    parser.add_argument("--list-profiles", action="store_true", help="print the strategy profiles and exit")
    parser.add_argument(
        "--pt-mode",
        choices=PT_MODES,
        default=None,
        help="override: peak_trough_sig mode for Strategy_1 / 2 (env CTRADER_PT_MODE)",
    )
    parser.add_argument(
        "--profit-trail",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="override: ATR trailing profit lock (env CTRADER_PROFIT_TRAIL=1)",
    )
    parser.add_argument(
        "--firewall",
        choices=FIREWALL_MODES,
        default=None,
        help="override: market firewall stages over entries (env CTRADER_FIREWALL)",
    )
    parser.add_argument(
        "--firewall-policy",
        choices=tuple(FIREWALL_POLICIES),
        default=None,
        help="override: firewall regime-stage policy (env CTRADER_FIREWALL_POLICY)",
    )
    parser.add_argument(
        "--firewall-volume-policy",
        choices=tuple(FW_VOLUME_POLICIES),
        default=None,
        help="override: firewall volume-stage policy (env CTRADER_FIREWALL_VOLUME_POLICY)",
    )
    parser.add_argument(
        "--dataset",
        choices=("off", *DATASET_PRESETS),
        default=None,
        help="TASK 41 dataset capture: preset or off (default std; env CTRADER_DATASET) → logs/datasets/",
    )
    for opt, field, typ, hlp in KV4_OPTIONS:
        kw = {"choices": KV4_EXITS} if field == "kv4_exit" else (
            {"choices": KV4_REENTRY} if field == "kv4_reentry" else {})
        parser.add_argument(f"--kv4-{opt}", dest=field, type=typ, default=None, **kw,
                            help=f"KineticV4 (Strategy_4) {hlp}; env CTRADER_KV4_{opt.upper().replace('-', '_')}")
    args = parser.parse_args()

    if args.list_profiles:
        for p in PROFILES.values():
            mark = " (default)" if p.name == DEFAULT_PROFILE else ""
            print(f"{p.name:<30} {p.description}{mark}\n{'':<30} {p.summary()}")
        sys.exit(0)

    from csys import load_config
    from capp import CTraderApp

    config = load_config()  # loads .env, so CTRADER_* options may come from there
    dry_run = args.dry_run or _env_flag("CTRADER_DRY_RUN")
    print("⚠️  DRY RUN — no orders will be sent" if dry_run else "✅ LIVE — orders will be sent")

    # Resolved after load_config() so .env values count (flag > env > profile)
    name = args.profile or _env("CTRADER_PROFILE") or DEFAULT_PROFILE
    try:
        base = get_profile(name)          # old names (s10_guard, …) map with a note
    except ValueError as e:
        parser.error(f"CTRADER_PROFILE / --profile: {e}")
    pt_mode = args.pt_mode or _env("CTRADER_PT_MODE")
    if pt_mode is not None and pt_mode.lower() not in PT_MODES:
        parser.error(f"CTRADER_PT_MODE must be one of {', '.join(PT_MODES)}, got {pt_mode!r}")
    profit_trail = args.profit_trail
    if profit_trail is None and _env("CTRADER_PROFIT_TRAIL") is not None:
        profit_trail = _env_flag("CTRADER_PROFIT_TRAIL")
    firewall = args.firewall or _env("CTRADER_FIREWALL")
    if firewall is not None:
        try:
            firewall = normalize_mode(firewall)
        except ValueError:
            parser.error(f"CTRADER_FIREWALL must be one of {', '.join(FIREWALL_MODES)}, got {firewall!r}")
    fw_policy = args.firewall_policy or _env("CTRADER_FIREWALL_POLICY")
    if fw_policy is not None and fw_policy not in FIREWALL_POLICIES:
        parser.error(f"CTRADER_FIREWALL_POLICY must be one of {', '.join(FIREWALL_POLICIES)}, got {fw_policy!r}")
    fw_vol = args.firewall_volume_policy or _env("CTRADER_FIREWALL_VOLUME_POLICY")
    if fw_vol is not None and fw_vol not in FW_VOLUME_POLICIES:
        parser.error(f"CTRADER_FIREWALL_VOLUME_POLICY must be one of {', '.join(FW_VOLUME_POLICIES)}, got {fw_vol!r}")
    kv4 = {}
    for opt, field, typ, _ in KV4_OPTIONS:
        v = getattr(args, field)
        env = f"CTRADER_KV4_{opt.upper().replace('-', '_')}"
        if v is None and _env(env) is not None:
            try:
                v = typ(_env(env))
            except ValueError:
                parser.error(f"{env}: not a valid {typ.__name__}: {_env(env)!r}")
        if v is not None:
            kv4[field] = v
    if kv4 and base.strategy != STRAT_KINETIC:
        print(f"   ⚠️  --kv4-* / CTRADER_KV4_* options ignored: profile {base.name} is not Strategy_4 (kinetic)")
        kv4 = {}
    try:
        profile = with_overrides(
            base, pt_mode=pt_mode.lower() if pt_mode else None, profit_trail=profit_trail,
            firewall=firewall, firewall_policy=fw_policy, firewall_volume_policy=fw_vol, **kv4,
        )
    except ValueError as e:
        parser.error(str(e))
    overridden = profile != base
    print(f"   Profile: {profile.name}{' (with overrides)' if overridden else ''} — {profile.description}")
    print(f"   {profile.summary()}")

    timeframe = (args.timeframe or _env("CTRADER_TIMEFRAME") or "M1").upper()
    if timeframe not in ("M1", "M5", "M15", "M30", "H1", "H4", "D1"):
        parser.error(f"CTRADER_TIMEFRAME must be one of M1, M5, M15, M30, H1, H4, D1, got {timeframe!r}")
    print(f"   Timeframe: {timeframe}")
    if profile.strategy == STRAT_KINETIC:
        from capp.signals.kinetic_v4 import kv4_periods, kv4_seed_bars
        tfm = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}[timeframe]
        pf, ps, pb = kv4_periods(tfm, profile.kv4_base_hours)
        print(f"   KineticV4: SMMA fs {pf} / ss {ps} / base {pb} bars; needs "
              f"{kv4_seed_bars(tfm, profile.kv4_window_days, profile.kv4_base_hours)} closed bars "
              "(separate history seed; no entries until it lands)")
        if timeframe in ("H4", "D1"):
            print("   ⚠️  kinetic: the 8 h base rule ends at H4 (base floored at 5 bars); D1 lost in replay")
        if profile.kv4_exit == "manual":
            print("   ⚠️  kinetic: manual exit — the bot never closes a position; close it by hand in cTrader")
    if profile.split_exit != "off" and timeframe not in ("H4", "D1"):
        print(f"   ⚠️  {profile.name}: the split exit was only tested on H4 / D1 (it lost on M5–H1)")
    trade_log = TradeLogConfig(
        level=args.log_level,
        ml_capture=args.ml_capture or _env_flag("CTRADER_ML_CAPTURE"),
    )
    ds = (args.dataset or _env("CTRADER_DATASET") or "std").lower()
    if ds != "off" and ds not in DATASET_PRESETS:
        parser.error(f"CTRADER_DATASET must be off or one of {sorted(DATASET_PRESETS)}")
    print(f"   Dataset: {ds}" + (" → logs/datasets/ (swing 10p, H=30)" if ds != "off" else ""))
    app = CTraderApp(config, dry_run=dry_run, trade_log=trade_log, profile=profile,
                     dataset=DatasetConfig(preset=ds), timeframe=timeframe)
    app.run()
    # Non-zero on an unrecoverable session error so a supervisor
    # (deploy/ctrader-bot.service, Restart=always) restarts us (V1-T42)
    sys.exit(1 if app.api.fatal else 0)
