"""筹码结构因子：套牢盘比例、获利盘比例、平均成本偏离（`stk_trapped_ratio`）。

口径（docs 第 1.2 节 C5 / 第 13 章）：
    trapped_ratio = Σ(成交价 > 当前价 的成交量) / Σ(成交量)   （窗口 N 个交易日）
    - 成交价用典型价 (high + low + close) / 3；无 high/low 时退化为 close
    - N 默认 60（约 3 个月，[可调参数]）

含义：当前价上方被套的筹码占比。越高 → 反弹抛压越大、拉升阻力越强。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import pandas as pd

from src.data.cleaner import standardize_daily

logger = logging.getLogger(__name__)


def _typical_price(d: pd.DataFrame) -> pd.Series:
    if {"high", "low", "close"}.issubset(d.columns):
        tp = (d["high"] + d["low"] + d["close"]) / 3.0
        return tp.fillna(d["close"])
    return d["close"]


def trapped_ratio_series(df: pd.DataFrame, window: int = 60) -> pd.Series:
    """逐日套牢盘比例（0~1）。最后一日即当前套牢盘比例。"""
    d = standardize_daily(df)
    if d.empty or len(d) < 2:
        return pd.Series(dtype=float)
    price = _typical_price(d)
    vol = pd.to_numeric(d["volume"], errors="coerce").fillna(0.0)
    close = d["close"]

    trapped: list[float] = []
    idx: list[int] = []
    prices = price.to_numpy()
    vols = vol.to_numpy()
    closes = close.to_numpy()
    for i in range(len(d)):
        lo = max(0, i - window + 1)
        p = prices[lo:i + 1]
        v = vols[lo:i + 1]
        c = closes[i]
        total = float(v.sum())
        if total <= 0 or c != c:
            continue
        mask = p > c
        trapped.append(float(v[mask].sum() / total))
        idx.append(i)
    if not idx:
        return pd.Series(dtype=float)
    return pd.Series(trapped, index=d.index[idx], dtype=float)


def trapped_ratio(df: pd.DataFrame, window: int = 60) -> Optional[float]:
    """最新交易日的套牢盘比例；数据不足返回 None。"""
    s = trapped_ratio_series(df, window=window)
    if s.empty:
        return None
    return float(s.iloc[-1])


def profit_ratio(df: pd.DataFrame, window: int = 60) -> Optional[float]:
    """获利盘比例（= 1 − 套牢盘比例，同一口径的近似）。"""
    t = trapped_ratio(df, window=window)
    return None if t is None else float(1.0 - t)


def avg_cost_gap(df: pd.DataFrame, window: int = 60) -> Optional[float]:
    """窗口内成交量加权平均成本相对当前价的距离（正=当前价高于平均成本）。"""
    d = standardize_daily(df)
    if d.empty:
        return None
    tail = d.tail(window)
    price = _typical_price(tail)
    vol = pd.to_numeric(tail["volume"], errors="coerce").fillna(0.0)
    total = float(vol.sum())
    cur = float(tail["close"].iloc[-1])
    if total <= 0 or not cur:
        return None
    avg_cost = float((price * vol).sum() / total)
    return float(cur / avg_cost - 1.0)


def chips_snapshot(df: pd.DataFrame, window: int = 60) -> Dict[str, Any]:
    """筹码结构快照，供日报/选股直接使用。"""
    t = trapped_ratio(df, window=window)
    gap = avg_cost_gap(df, window)
    return {
        "window": window,
        "trapped_ratio": None if t is None else round(t, 4),
        "profit_ratio": None if t is None else round(1.0 - t, 4),
        "avg_cost_gap": None if gap is None else round(gap, 4),
    }


# ---------------------------------------------------------------------------
# 向量化版本（回测必需）
#   `trapped_ratio_series` 是 O(n·window) 的 Python 循环：200 只 × 687 日 × 60 窗口
#   ≈ 820 万次迭代 -> 40~60s，跑不动。下面两个是**完全向量化**的近似口径：
#       range_position = (close − min_N) / (max_N − min_N)   # 价格在近期区间中的位置
#       vwap_gap       = close / VWAP_N − 1                  # 相对成交量加权成本的位置
#   两者与"套牢盘"同向：**位置越低 = 上方套牢盘越重**（pos 低 ⇔ trapped 高）。
# ---------------------------------------------------------------------------
def range_position_series(df: pd.DataFrame, window: int = 60) -> pd.Series:
    """价格在 N 日区间中的位置（0=区间最低，1=区间最高）。向量化。"""
    d = standardize_daily(df)
    if d.empty or "close" not in d.columns:
        return pd.Series(dtype=float)
    c = pd.to_numeric(d["close"], errors="coerce")
    hi = c.rolling(window, min_periods=max(10, window // 3)).max()
    lo = c.rolling(window, min_periods=max(10, window // 3)).min()
    rng = (hi - lo).replace(0, pd.NA)
    return ((c - lo) / rng).astype(float)


def vwap_gap_series(df: pd.DataFrame, window: int = 60) -> pd.Series:
    """当前价 / N 日成交量加权均价 − 1（正=高于平均成本，获利盘多）。向量化。"""
    d = standardize_daily(df)
    if d.empty or "close" not in d.columns or "volume" not in d.columns:
        return pd.Series(dtype=float)
    tp = _typical_price(d)
    vol = pd.to_numeric(d["volume"], errors="coerce").fillna(0.0)
    num = (tp * vol).rolling(window, min_periods=max(10, window // 3)).sum()
    den = vol.rolling(window, min_periods=max(10, window // 3)).sum().replace(0, pd.NA)
    vwap = num / den
    return (pd.to_numeric(d["close"], errors="coerce") / vwap - 1.0).astype(float)


def turnover_ratio_series(df: pd.DataFrame, short: int = 5, long: int = 60) -> pd.Series:
    """短期/长期成交量比（换手相对水平，无股本也能算）。向量化。"""
    d = standardize_daily(df)
    if d.empty or "volume" not in d.columns:
        return pd.Series(dtype=float)
    v = pd.to_numeric(d["volume"], errors="coerce")
    a = v.rolling(short, min_periods=max(2, short // 2)).mean()
    b = v.rolling(long, min_periods=max(10, long // 3)).mean().replace(0, pd.NA)
    return (a / b).astype(float)
