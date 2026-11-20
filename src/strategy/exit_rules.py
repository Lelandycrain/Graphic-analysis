"""出场规则（F3）：波动率自适应止损、R 倍数止盈、时间止损。

设计原则（见 docs/短线收益率因素与分析框架.md F3）：
- 止损宽度必须与波动率和板块涨跌幅匹配，固定 5% 对 20cm 板过紧；
- 止盈按 R 倍数（R = 止损距离），而不是固定百分比；
- 决策目标是最大化单笔期望 E[R]，不是提高胜率。
"""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np
import pandas as pd

from src.utils import get_limit_pct

logger = logging.getLogger(__name__)

# 止损区间系数：相对板块涨跌幅限制的比例
MIN_RATIO = 0.5
MAX_RATIO = 0.9


def atr(df: pd.DataFrame, window: int = 20) -> pd.Series:
    """真实波幅均值（ATR），与 technical.add_indicators 的 atr20 口径一致。"""
    if df is None or df.empty:
        return pd.Series(dtype=float)
    prev_close = df["close"].shift(1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev_close).abs(),
        (df["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.rolling(window, min_periods=max(5, window // 2)).mean()


def adaptive_stop_pct(
    df: pd.DataFrame,
    code: str,
    k: float = 2.0,
    window: int = 20,
    min_ratio: float = MIN_RATIO,
    max_ratio: float = MAX_RATIO,
    default: float = 0.05,
) -> float:
    """按波动率计算止损幅度，并夹在 [min_ratio, max_ratio]×板块涨跌幅内。

    stop = clamp(k × ATR(window) / close, min_ratio×limit, max_ratio×limit)
    """
    if df is None or len(df) < 5:
        return float(default)
    a = atr(df, window).iloc[-1]
    close = float(df["close"].iloc[-1])
    if not pd.notna(a) or close <= 0:
        return float(default)
    lim = get_limit_pct(code)
    lo, hi = lim * min_ratio, lim * max_ratio
    stop = float(k) * float(a) / close
    return float(min(max(stop, lo), hi))


def take_profit_for(stop_pct: float, r_multiple: float = 2.0) -> float:
    """R 倍数止盈：TP = r × R（R = 止损距离）。"""
    return float(max(0.01, float(stop_pct) * float(r_multiple)))


def forward_mfe_mae(df: pd.DataFrame, horizon: int = 5) -> pd.DataFrame:
    """未来 horizon 日内的 MFE（最大有利偏移）/ MAE（最大不利偏移）/ 峰值日。

    MFE = max(未来 high) / close − 1
    MAE = min(未来 low)  / close − 1
    t_peak = MFE 出现在第几个交易日（1..horizon）
    """
    d = df.reset_index(drop=True)
    highs = pd.concat([d["high"].shift(-k) for k in range(1, horizon + 1)], axis=1)
    lows = pd.concat([d["low"].shift(-k) for k in range(1, horizon + 1)], axis=1)
    close = d["close"]
    mfe = highs.max(axis=1) / close - 1.0
    mae = lows.min(axis=1) / close - 1.0
    # 峰值日（1..horizon）：用 numpy 处理"未来数据不足"的全 NA 行
    arr = highs.to_numpy(dtype=float)
    valid = ~np.isnan(arr).all(axis=1)
    t = np.full(arr.shape[0], np.nan)
    if valid.any():
        filled = np.where(np.isnan(arr[valid]), -np.inf, arr[valid])
        t[valid] = np.argmax(filled, axis=1) + 1.0
    t_peak = pd.Series(t, index=d.index)
    return pd.DataFrame({"mfe": mfe, "mae": mae, "t_peak": t_peak}, index=d.index)


def simulate_exit(
    df: pd.DataFrame,
    entry_idx: int,
    stop_pct: float,
    take_profit_pct: float = 0.10,
    max_hold: int = 5,
    time_stop_days: int = 0,
    cost: float = 0.003,
) -> Optional[dict]:
    """在给定 K 线上模拟"收盘价进出"的离场规则（与回测引擎同口径）。

    返回 {ret, reason, days}；ret 已扣往返成本。
    """
    d = df.reset_index(drop=True)
    if entry_idx < 0 or entry_idx + 1 >= len(d):
        return None
    entry = float(d["close"].iloc[entry_idx])
    if entry <= 0:
        return None
    pnl, k = 0.0, 0
    for k in range(1, int(max_hold) + 1):
        j = min(entry_idx + k, len(d) - 1)
        px = float(d["close"].iloc[j])
        pnl = px / entry - 1.0
        if pnl <= -abs(stop_pct):
            return {"ret": pnl - cost, "reason": "stop", "days": j - entry_idx}
        if take_profit_pct and pnl >= abs(take_profit_pct):
            return {"ret": pnl - cost, "reason": "tp", "days": j - entry_idx}
        if time_stop_days and k >= int(time_stop_days) and pnl <= 0:
            return {"ret": pnl - cost, "reason": "time", "days": j - entry_idx}
    return {"ret": pnl - cost, "reason": "hold", "days": k}


def atr_stop_and_target(
    df: pd.DataFrame,
    code: str,
    k: float = 2.0,
    r_multiple: float = 2.0,
    window: int = 20,
    default_stop: float = 0.05,
) -> tuple[float, float]:
    """一次性返回 (止损幅度, 止盈幅度)。"""
    stop = adaptive_stop_pct(df, code, k=k, window=window, default=default_stop)
    return stop, take_profit_for(stop, r_multiple)
