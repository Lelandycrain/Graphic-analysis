"""板块强度因子：区间涨幅、相对强度 RS、最大回撤、量能变化、板块排名。"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence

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
    with_scores: bool = False,
) -> pd.DataFrame:
    """批量计算板块指标并按强弱排序。

    with_scores=False（默认）：按 `rs_5d` 单一排序，行为与旧版一致。
    with_scores=True：追加 `sec_strength_score`（多因子分位加权，见 `strength_scores`）
    并按它排序；分数全缺失时自动退回按 `rs_5d` 排序。
    """
    rows: List[Dict[str, object]] = []
    for name, hist in sector_hists.items():
        m = compute_sector_metrics(hist, index_hist, windows=windows, name=name)
        if m and "rs_5d" in m or m:
            rows.append(m)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    if with_scores and not df.empty:
        df = strength_scores(df)
        if df["sec_strength_score"].notna().any():
            return df.sort_values("sec_strength_score", ascending=False).reset_index(drop=True)
    sort_col = f"rs_{sort_window}d"
    if sort_col in df.columns:
        df = df.sort_values(sort_col, ascending=False).reset_index(drop=True)
    return df



def is_counter_trend(metrics: Dict[str, object], window: int = 5) -> bool:
    """是否逆势（相对强度为正且区间上涨）。"""
    rs = metrics.get(f"rs_{window}d", float("nan"))
    pc = metrics.get(f"pct_chg_{window}d", float("nan"))
    return bool(pd.notna(rs) and pd.notna(pc) and rs > 0 and pc > 0)


# ---------------------------------------------------------------------------
# I4 补充：RS 比值趋势线 / 均线结构 / 新高距离 / 横截面分位
#   说明：上面 `compute_sector_metrics` 的 rs_wd 是**差值法**（区间相对涨跌），
#        是"短期相对动量"；下面是**比值法**（板块/基准 的比值曲线及其趋势），
#        两者含义不同，不可混用（见 docs/因素专项_I4_相对强度与趋势.md §1）
# ---------------------------------------------------------------------------

def rs_line(sector_close: pd.Series, bench_close: pd.Series) -> pd.Series:
    """RS 比值线 = 板块收盘 / 基准收盘（用共同交易日对齐后 ffill 基准）。"""
    s = pd.to_numeric(sector_close, errors="coerce").dropna()
    b = pd.to_numeric(bench_close, errors="coerce").dropna()
    if s.empty or b.empty:
        return pd.Series(dtype=float)
    b = b.reindex(b.index.union(s.index)).sort_index().ffill().reindex(s.index)
    return (s / b).dropna().rename("rs_line")


def trend_flags(close: pd.Series, ma_short: int = 20, ma_long: int = 60,
                high_window: int = 60) -> Dict[str, Any]:
    """趋势结构：均线位置、多头排列、距新高距离、MA20 斜率。"""
    s = pd.to_numeric(close, errors="coerce").dropna()
    out: Dict[str, Any] = {"close": None, "ma20": None, "ma60": None,
                           "above_ma20": None, "above_ma60": None, "ma_bull": None,
                           "dist_high": None, "slope_ma20": None}
    if len(s) < ma_short + 2:
        return out
    ma20 = s.rolling(ma_short).mean()
    ma60 = s.rolling(ma_long).mean() if len(s) >= ma_long else pd.Series(dtype=float)
    out["close"] = float(s.iloc[-1])
    out["ma20"] = None if pd.isna(ma20.iloc[-1]) else float(ma20.iloc[-1])
    if len(ma60):
        out["ma60"] = None if pd.isna(ma60.iloc[-1]) else float(ma60.iloc[-1])
    out["above_ma20"] = bool(out["ma20"] is not None and s.iloc[-1] > out["ma20"])
    out["above_ma60"] = bool(out["ma60"] is not None and s.iloc[-1] > out["ma60"])
    out["ma_bull"] = bool(out["above_ma20"] and out["above_ma60"]
                          and out["ma60"] is not None and out["ma20"] > out["ma60"])
    hi = s.tail(high_window).max()
    out["dist_high"] = None if not hi else round(float(s.iloc[-1] / hi - 1.0), 4)
    if len(ma20.dropna()) >= 6:
        a, b = ma20.iloc[-6], ma20.iloc[-1]
        out["slope_ma20"] = None if (pd.isna(a) or not a) else round(float(b / a - 1.0), 4)
    return out


def rs_percentile(rs: pd.Series, window: int = 60) -> pd.Series:
    """RS 比值线自身的滚动分位（0~1）：RS 处于历史高位=相对强势持续。"""
    s = pd.to_numeric(rs, errors="coerce")
    if s.empty:
        return pd.Series(dtype=float)
    mp = min(int(window), max(3, int(window) // 3))
    return s.rolling(window, min_periods=mp).apply(
        lambda w: float((w <= w[-1]).mean()), raw=True)


def cross_section_rank(values: pd.Series) -> pd.Series:
    """横截面分位（同一天多个板块之间排名，0~1）。用于"选最强板块"。"""
    s = pd.to_numeric(values, errors="coerce")
    if s.empty:
        return pd.Series(dtype=float)
    return s.rank(pct=True)


# ---------------------------------------------------------------------------
# 板块综合强度分（I4/I5 → 1.2.2 表里的 `sec_strength_score`）
#   此前 `rank_sectors` 只按 `rs_5d` 单一排序，没有"多因子排名加权"，
#   本函数把可得的 4 个口径做**横截面分位加权**（缺失项自动剔除并归一）。
#   权重默认 0.40 / 0.30 / 0.20 / 0.10（[可调参数]，config: sector_score.weights）
# ---------------------------------------------------------------------------
DEFAULT_SCORE_WEIGHTS: Dict[str, float] = {
    "rs_5d": 0.40,             # 相对强度（差值法）
    "pct_chg_5d": 0.30,        # 区间涨幅
    "volume_change_5d": 0.20,  # 量能环比（放量）
    "max_drawdown_20d": 0.10,  # 20 日最大回撤（越接近 0 越好）
}


def strength_scores(df: pd.DataFrame,
                    weights: Optional[Mapping[str, float]] = None) -> pd.DataFrame:
    """给板块截面表追加 `sec_strength_score`（0~1）。缺列自动剔除并重新归一。"""
    if df is None or df.empty:
        return pd.DataFrame() if df is None else df.copy()
    w = dict(weights or DEFAULT_SCORE_WEIGHTS)
    out = df.copy()
    parts: Dict[str, pd.Series] = {}
    for col, weight in w.items():
        if col not in out.columns or float(weight) <= 0:
            continue
        s = pd.to_numeric(out[col], errors="coerce")
        if col == "max_drawdown_20d":      # 回撤是负数：取相反数后"越大越好"
            s = -s
        parts[col] = s.rank(pct=True) * float(weight)
    if not parts:
        out["sec_strength_score"] = float("nan")
        return out
    wsum = sum(float(w[c]) for c in parts)
    total = sum(parts.values())
    out["sec_strength_score"] = (total / wsum).round(4)
    return out


def counter_scores(df: pd.DataFrame, bench_ret_5d: Optional[float] = None,
                   config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """逆势分 `sec_counter_score`（0~1）：**只在基准 5 日为负时有效**，否则 NaN。

    口径（第 5 章）：大盘下跌区间里"它涨 + 相对强度高"= 抱团最强。
    基准不为负时无法定义"逆势"，返回 NaN 而不是 0（0 会被误读成"最差"）。
    """
    if df is None or df.empty:
        return pd.DataFrame() if df is None else df.copy()
    out = df.copy()
    if bench_ret_5d is None or pd.isna(bench_ret_5d) or float(bench_ret_5d) >= 0:
        out["sec_counter_score"] = float("nan")
        return out
    cfg = dict(((config or {}) or {}).get("sector_score") or {})
    w_rs = float(cfg.get("counter_w_rs", 0.6))
    w_pct = float(cfg.get("counter_w_pct", 0.4))
    rs = pd.to_numeric(out.get("rs_5d"), errors="coerce").rank(pct=True)
    pct = pd.to_numeric(out.get("pct_chg_5d"), errors="coerce").rank(pct=True)
    out["sec_counter_score"] = (rs * w_rs + pct * w_pct).round(4)
    return out


