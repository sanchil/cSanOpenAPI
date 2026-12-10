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
"""

import argparse
import os
import sys

from capp.signals.regime import FIREWALL_POLICIES, FW_VOLUME_POLICIES
from capp.strategies import DEFAULT_PROFILE, PROFILE_ALIASES, PROFILES, get_profile, with_overrides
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
    try:
        profile = with_overrides(
            base, pt_mode=pt_mode.lower() if pt_mode else None, profit_trail=profit_trail,
            firewall=firewall, firewall_policy=fw_policy, firewall_volume_policy=fw_vol,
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
