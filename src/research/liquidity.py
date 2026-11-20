"""F8 可成交性与流动性：成交价假设、被挡样本、跳空、容量。

原则：不预测涨跌，只回答"这个信号在真实盘口下能不能变成成交、以什么价格成交"。
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd


def is_yizi(row: pd.Series, code: str, limit_pct_fn) -> bool:
    """一字板：最高=最低 且涨幅接近涨停板。"""
    lim = limit_pct_fn(code) * 100.0
    return bool((row["high"] - row["low"]) <= 1e-9 and row["pct_chg"] >= lim - 0.5)


def is_limit_up_close(row: pd.Series, prev_close: float, code: str, limit_pct_fn) -> bool:
    """收盘封涨停（按收盘价买不到）。"""
    if not prev_close or prev_close <= 0:
        return False
    lim_px = round(prev_close * (1 + limit_pct_fn(code)), 2)
    return bool(row["close"] >= lim_px - 0.005)


def is_limit_down_close(row: pd.Series, prev_close: float, code: str, limit_pct_fn) -> bool:
    """收盘跌停（按收盘价卖不出）。"""
    if not prev_close or prev_close <= 0:
        return False
    lim_px = round(prev_close * (1 - limit_pct_fn(code)), 2)
    return bool(row["close"] <= lim_px + 0.005)


def overnight_gap(open_px: float, prev_close: float) -> float:
    """隔夜跳空（开盘/昨收 − 1）。"""
    if not prev_close or prev_close <= 0:
        return 0.0
    return float(open_px) / float(prev_close) - 1.0


def participation(order_value: float, daily_amount: float) -> float:
    """下单额占当日成交额比例。"""
    if daily_amount is None or daily_amount <= 0:
        return float("inf")
    return float(order_value) / float(daily_amount)


def max_order_value(daily_amount: float, participation_cap: float = 0.01) -> float:
    """在给定参与率上限下，单笔可下单的最大金额。"""
    if daily_amount is None or daily_amount <= 0:
        return 0.0
    return float(daily_amount) * float(participation_cap)


def capacity_days(position_value: float, daily_amount: float,
                   participation_cap: float = 0.01) -> float:
    """建仓/清仓需要的天数：仓位 / (日成交额 × 参与率上限)。"""
    cap = max_order_value(daily_amount, participation_cap)
    if cap <= 0:
        return float("inf")
    return float(position_value) / cap


def liquidity_bucket(amount: float,
                    edges=(5e7, 1e8, 3e8, 1e9)) -> str:
    """成交额分档（元）。"""
    if amount is None or amount <= 0:
        return "unknown"
    if amount < edges[0]:
        return "S<0.5亿"
    if amount < edges[1]:
        return "M<1亿"
    if amount < edges[2]:
        return "L<3亿"
    if amount < edges[3]:
        return "XL<10亿"
    return "XXL≥10亿"


def fill_feasibility(order_value: float, daily_amount: float,
                     participation_cap: float = 0.01,
                     slippage_budget: float = 0.002) -> dict:
    """综合可行性判断。

    - feasible: 参与率 ≤ 上限
    - days: 需要几个交易日完成
    - expected_slip: 经验冲击（10bp × √参与率），与预算比较
    """
    p = participation(order_value, daily_amount)
    days = capacity_days(order_value, daily_amount, participation_cap)
    slip = 0.001 * np.sqrt(p) if np.isfinite(p) else float("inf")
    return {
        "participation": p,
        "days": days,
        "expected_slip": slip,
        "feasible": bool(np.isfinite(p) and p <= participation_cap),
        "within_slip_budget": bool(slip <= slippage_budget),
    }
