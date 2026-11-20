"""F9 排雷与尾部风险：可量化的"一票否决"。

原则：不改平均收益，只砍 E[L] 的尾部。所有判据只用当日及以前的日线数据。
"""

from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from src.utils import get_limit_pct

# 阈值（与 config 同源，便于审计）
NEW_LISTING_BARS = 60          # 上市不足 60 个交易日
DEV10_SEVERE = 1.00            # 10 日偏离值 ≥ +100%
DEV30_SEVERE = 2.00            # 30 日偏离值 ≥ +200%
DEV10_WARN_RATIO = 0.80
TURNOVER_HOT = 0.30            # 单日换手 > 30%
VOL_SPIKE_X = 5.0              # 量比 > 5
MA20_BREAK = 0.85              # 收盘 < MA20×0.85
SUSPEND_GAP_DAYS = 20          # 相邻交易日间隔 > 20 自然日 → 疑似停牌复牌（避开春节/国庆长假）


def compute_flags(df: pd.DataFrame, i: int, code: str,
                  market_ret10: Optional[float] = None,
                  market_ret30: Optional[float] = None,
                  recent_gap_rows: int = 5) -> Dict[str, object]:
    """计算第 i 行的排雷标记（只用 ≤i 的数据）。

    suspended：只看**最近 recent_gap_rows 根K线**内是否出现 >20 天断档
    （=刚复牌不久），而不是"一个月内曾经停过牌"。
    """
    row = df.iloc[i]
    closes = df["close"].iloc[: i + 1]
    lim = get_limit_pct(code) * 100.0

    ret20 = float(closes.iloc[-1] / closes.iloc[-21] - 1.0) if len(closes) > 21 else 0.0
    ret10 = float(closes.iloc[-1] / closes.iloc[-11] - 1.0) if len(closes) > 11 else 0.0
    ret30 = float(closes.iloc[-1] / closes.iloc[-31] - 1.0) if len(closes) > 31 else 0.0

    recent = df.iloc[max(0, i - 2): i + 1]
    limit_down_recent = bool((recent["pct_chg"] <= -(lim - 0.5)).any())

    dates = pd.to_datetime(df["date"].iloc[max(0, i - recent_gap_rows): i + 1])
    gaps = dates.diff().dt.days.dropna()
    gap_max = int(gaps.max()) if len(gaps) else 1

    vol_ma5 = float(df["volume"].iloc[max(0, i - 4): i + 1].mean()) if i >= 1 else float(row["volume"])
    vol_ratio = float(row["volume"]) / vol_ma5 if vol_ma5 > 0 else 1.0
    ma20 = float(df["close"].iloc[max(0, i - 19): i + 1].mean())

    dev10 = ret10 - (market_ret10 or 0.0)
    dev30 = ret30 - (market_ret30 or 0.0)

    return {
        "new_listing": bool(i < NEW_LISTING_BARS),
        "high_position": bool(ret20 > 0.30),
        "limit_down_recent": limit_down_recent,
        "suspended": bool(gap_max > SUSPEND_GAP_DAYS),
        "dev10": dev10,
        "dev30": dev30,
        "dev_severe": bool(dev10 >= DEV10_SEVERE or dev30 >= DEV30_SEVERE),
        "dev_warning": bool(dev10 >= DEV10_SEVERE * DEV10_WARN_RATIO or dev30 >= DEV30_SEVERE * DEV10_WARN_RATIO),
        "turnover_hot": bool(float(row.get("turnover", 0.0) or 0.0) > TURNOVER_HOT),
        "vol_spike": bool(vol_ratio > VOL_SPIKE_X),
        "ma_break": bool(ma20 > 0 and float(row["close"]) < ma20 * MA20_BREAK),
    }


def veto_reasons(flags: Dict[str, object]) -> List[str]:
    """把标记翻译成否决理由（空列表 = 通过）。"""
    reasons = []
    if flags.get("dev_severe"):
        reasons.append(f"严重异动（10日偏离 {flags['dev10']:.0%}）")
    if flags.get("dev_warning") and not flags.get("dev_severe"):
        reasons.append(f"异动预警（10日偏离 {flags['dev10']:.0%}）")
    if flags.get("new_listing"):
        reasons.append("次新股（<60 交易日）")
    if flags.get("limit_down_recent"):
        reasons.append("近 3 日出现跌停")
    if flags.get("suspended"):
        reasons.append("近期停牌/复牌")
    if flags.get("ma_break"):
        reasons.append("跌破 MA20×0.85")
    return reasons


def should_veto(flags: Dict[str, object]) -> bool:
    """一票否决：严重异动 / 次新 / 近 3 日跌停 / 停牌复牌 / 破位。"""
    return bool(flags.get("dev_severe") or flags.get("new_listing")
                or flags.get("limit_down_recent") or flags.get("suspended")
                or flags.get("ma_break"))


def tail_stats(ret: np.ndarray) -> Dict[str, float]:
    """收益分布的尾部特征。"""
    a = np.asarray(ret, dtype=float)
    if a.size == 0:
        return {}
    return {
        "n": float(a.size),
        "mean": float(a.mean()),
        "median": float(np.median(a)),
        "p1": float(np.quantile(a, 0.01)),
        "p5": float(np.quantile(a, 0.05)),
        "worst": float(a.min()),
        "win": float((a > 0).mean()),
    }


def loss_concentration(pnl: np.ndarray, top_frac: float = 0.05) -> Dict[str, float]:
    """最差的 top_frac 交易贡献了多少比例的毛亏损。"""
    a = np.asarray(pnl, dtype=float)
    a = a[a < 0]
    if a.size == 0:
        return {"n_loss": 0.0, "share_top": 0.0, "share_top1": 0.0}
    total = float(-a.sum())
    k = max(1, int(round(a.size * top_frac)))
    worst = np.sort(a)[:k]
    return {
        "n_loss": float(a.size),
        "share_top": float(-worst.sum() / total),
        "share_top1": float(-a.min() / total),
    }
