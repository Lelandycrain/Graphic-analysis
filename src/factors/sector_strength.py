"""板块强度因子：区间涨幅、相对强度 RS、最大回撤、量能变化、板块排名。"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from src.data.cleaner import standardize_daily, standardize_index_daily

logger = logging.getLogger(__name__)


def _pct_change(series: pd.Series, n: int) -> float:
    if series is None or len(series) <= n:
        return float("nan")
    return float(series.iloc[-1] / series.iloc[-n - 1] - 1.0)


def max_drawdown(series: pd.Series) -> float:
    """最大回撤（负数）。"""
    if series is None or len(series) < 2:
        return float("nan")
    cummax = series.cummax()
    dd = series / cummax - 1.0
    return float(dd.min())


def compute_sector_metrics(
    board_hist: pd.DataFrame,
    index_hist: pd.DataFrame,
    windows: Sequence[int] = (3, 5, 10, 20),
    name: str = "",
) -> Dict[str, object]:
    """计算板块强度指标。

    返回:
        name, pct_chg{w}, rs{w}, max_drawdown_20d, volume_change_5d
    """
    b = standardize_daily(board_hist)
    idx = standardize_index_daily(index_hist)
    res: Dict[str, object] = {"name": name}
    if b.empty:
        return res

    for w in windows:
        sp = _pct_change(b["close"], w)
        ip = _pct_change(idx["close"], w) if not idx.empty else float("nan")
        res[f"pct_chg_{w}d"] = sp
        res[f"rs_{w}d"] = (sp - ip) if (pd.notna(sp) and pd.notna(ip)) else float("nan")

    # 20 日最大回撤
    tail = b["close"].tail(max(21, max(windows) + 1))
    res["max_drawdown_20d"] = max_drawdown(tail) if len(tail) >= 2 else float("nan")

    # 量能变化：近5日均量 / 前5日均量 - 1
    if "volume" in b.columns and len(b) >= 10:
        recent = b["volume"].tail(5).mean()
        prev = b["volume"].iloc[-10:-5].mean()
        res["volume_change_5d"] = float(recent / prev - 1.0) if prev and prev > 0 else float("nan")
    else:
        res["volume_change_5d"] = float("nan")
    return res


def rank_sectors(
    sector_hists: Dict[str, pd.DataFrame],
    index_hist: pd.DataFrame,
    windows: Sequence[int] = (3, 5, 10, 20),
    sort_window: int = 5,
) -> pd.DataFrame:
    """批量计算板块指标并按 RS 排序（逆势/强势在前）。"""
    rows: List[Dict[str, object]] = []
    for name, hist in sector_hists.items():
        m = compute_sector_metrics(hist, index_hist, windows=windows, name=name)
        if m and "rs_5d" in m or m:
            rows.append(m)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    sort_col = f"rs_{sort_window}d"
    if sort_col in df.columns:
        df = df.sort_values(sort_col, ascending=False).reset_index(drop=True)
    return df


def is_counter_trend(metrics: Dict[str, object], window: int = 5) -> bool:
    """是否逆势（相对强度为正且区间上涨）。"""
    rs = metrics.get(f"rs_{window}d", float("nan"))
    pc = metrics.get(f"pct_chg_{window}d", float("nan"))
    return bool(pd.notna(rs) and pd.notna(pc) and rs > 0 and pc > 0)
