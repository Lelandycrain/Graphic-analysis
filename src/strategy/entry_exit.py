"""入场/出场信号：放量突破、弱转强、缩量回踩低吸；止损/止盈/到期/退潮。"""
from __future__ import annotations

import logging
from typing import Dict, Optional

import numpy as np
import pandas as pd

from src.factors.technical import add_indicators

logger = logging.getLogger(__name__)


def check_breakout(df: pd.DataFrame, vol_mult: float = 1.5, window: int = 20) -> Dict[str, object]:
    """放量突破：收盘创 window 日新高且放量。"""
    out = add_indicators(df, new_high_window=window)
    if out.empty or len(out) < window + 2:
        return {"signal": False, "reason": "数据不足"}
    r = out.iloc[-1]
    prev_high = out["high"].iloc[-window - 1:-1].max()
    brk = r["close"] > prev_high
    vol_ok = pd.notna(r.get("volume_ratio")) and r["volume_ratio"] >= vol_mult
    pct_ok = pd.notna(r.get("pct_chg")) and r["pct_chg"] > 0
    sig = bool(brk and vol_ok and pct_ok)
    return {
        "signal": sig,
        "reason": "放量突破" if sig else (
            f"突破={brk} 放量={vol_ok} 上涨={pct_ok}"
        ),
    }


def check_weak_to_strong(df: pd.DataFrame) -> Dict[str, object]:
    """弱转强：高开走强、收盘强于开盘且上涨（简化的分时替代）。"""
    out = add_indicators(df)
    if out.empty or len(out) < 3:
        return {"signal": False, "reason": "数据不足"}
    r = out.iloc[-1]
    prev_close = out["close"].iloc[-2]
    gap_up = r["open"] >= prev_close * 1.015
    close_strong = r["close"] > r["open"]
    up = pd.notna(r.get("pct_chg")) and r["pct_chg"] > 0.02
    sig = bool(gap_up and close_strong and up)
    return {"signal": sig, "reason": "弱转强" if sig else f"高开={gap_up} 收强={close_strong} 上涨={up}"}


def check_pullback_low_suck(df: pd.DataFrame) -> Dict[str, object]:
    """缩量回踩低吸：上升趋势中回踩 ma5/ma10 不破且缩量。"""
    out = add_indicators(df)
    if out.empty or len(out) < 25:
        return {"signal": False, "reason": "数据不足"}
    r = out.iloc[-1]
    trend = bool(r.get("ma_bullish", False)) and pd.notna(r.get("ma20")) and r["close"] > r["ma20"]
    ma5 = r.get("ma5", np.nan)
    touched = pd.notna(ma5) and (r["low"] <= ma5 * 1.01) and (r["close"] >= ma5 * 0.99)
    shrink = pd.notna(r.get("volume_ratio")) and r["volume_ratio"] < 0.9
    sig = bool(trend and touched and shrink)
    return {"signal": sig, "reason": "缩量回踩低吸" if sig else f"趋势={trend} 回踩={touched} 缩量={shrink}"}


def check_exit(
    entry_price: float,
    current_price: float,
    hold_days: int,
    cycle: Optional[str] = None,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.10,
    max_hold_days: int = 5,
) -> Dict[str, object]:
    """出场判断：止损 > 退潮 > 止盈 > 到期。"""
    if entry_price <= 0:
        return {"exit": False, "reason": ""}
    pnl = current_price / entry_price - 1.0
    if pnl <= -stop_loss_pct:
        return {"exit": True, "reason": f"止损 {pnl:.1%}"}
    if cycle == "retreat":
        return {"exit": True, "reason": "情绪退潮清仓"}
    if pnl >= take_profit_pct:
        return {"exit": True, "reason": f"止盈 {pnl:.1%}"}
    if hold_days >= max_hold_days:
        return {"exit": True, "reason": f"持有到期 {hold_days}天"}
    return {"exit": False, "reason": ""}


def generate_entry_signal(df: pd.DataFrame) -> Dict[str, object]:
    """汇总入场信号，返回触发的模式。"""
    signals = {
        "breakout": check_breakout(df),
        "weak_to_strong": check_weak_to_strong(df),
        "pullback_low_suck": check_pullback_low_suck(df),
    }
    fired = [name for name, s in signals.items() if s["signal"]]
    return {"entry": len(fired) > 0, "modes": fired, "detail": signals}
