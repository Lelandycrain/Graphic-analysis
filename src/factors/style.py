"""市场风格因子：大小盘风格比（`mkt_style_small_large`）。

口径（docs 1.2 节「流动性/市场风格」、2.md 1.3.4）：
    style = 小盘指数 N 日收益 − 大盘指数 N 日收益
    - 小盘：中证 1000（000852）；大盘：沪深 300（000300）
    - style > 0 → 小盘占优（利好题材/短线）；< 0 → 大盘占优（利好权重/白马）

注意：风格是**市场级时序变量**，不是横截面因子，不能直接进 Rank IC，
只能做"状态开关"（决定做小盘题材还是大盘权重）或与情绪指标联合解释收益。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import pandas as pd

from src.data.cleaner import standardize_daily, standardize_index_daily

logger = logging.getLogger(__name__)

SMALL_CAP_INDEX = "000852"   # 中证 1000
LARGE_CAP_INDEX = "000300"   # 沪深 300


def _aligned_close(a: pd.DataFrame, b: pd.DataFrame) -> Optional[pd.DataFrame]:
    sa = standardize_index_daily(a)
    sb = standardize_index_daily(b)
    if sa.empty or sb.empty:
        return None
    df = sa[["date", "close"]].rename(columns={"close": "small"}).merge(
        sb[["date", "close"]].rename(columns={"close": "large"}), on="date", how="inner"
    )
    if len(df) < 2:
        return None
    return df.sort_values("date").reset_index(drop=True)


def style_ratio(
    small_daily: pd.DataFrame,
    large_daily: pd.DataFrame,
    window: int = 20,
) -> Optional[float]:
    """小盘 N 日收益 − 大盘 N 日收益（小数）。"""
    df = _aligned_close(small_daily, large_daily)
    if df is None or len(df) < window + 1:
        return None
    base = df.iloc[-window - 1]
    last = df.iloc[-1]
    if not base["small"] or not base["large"]:
        return None
    small_ret = float(last["small"] / base["small"] - 1.0)
    large_ret = float(last["large"] / base["large"] - 1.0)
    return small_ret - large_ret


def style_snapshot(
    small_daily: pd.DataFrame,
    large_daily: pd.DataFrame,
    windows: tuple = (5, 20),
) -> Dict[str, Any]:
    """风格快照：多窗口 style 值 + 方向标签。"""
    out: Dict[str, Any] = {"available": False, "small_index": SMALL_CAP_INDEX,
                           "large_index": LARGE_CAP_INDEX}
    for w in windows:
        r = style_ratio(small_daily, large_daily, window=w)
        out[f"style_{w}d"] = None if r is None else round(r, 4)
    main = out.get(f"style_{windows[-1]}d")
    if main is None:
        out["regime"] = "unknown"
        out["reason"] = "指数数据不足"
        return out
    out["available"] = True
    out["regime"] = "small_cap" if main > 0 else ("large_cap" if main < 0 else "neutral")
    out["note"] = "small_cap=小盘占优（利好题材短线）；large_cap=大盘占优（利好权重）"
    return out


def fetch_style_snapshot(
    fetcher,
    date_str: Optional[str] = None,
    windows: tuple = (5, 20),
    lookback_days: int = 120,
) -> Dict[str, Any]:
    """联网取中证1000/沪深300 日线并计算风格（失败时返回 available=False，不抛异常）。"""
    try:
        end = pd.to_datetime(date_str, format="%Y%m%d", errors="coerce") if date_str else pd.Timestamp.today()
        if pd.isna(end):
            end = pd.Timestamp.today()
        start = (end - pd.Timedelta(days=lookback_days)).strftime("%Y%m%d")
        end_s = end.strftime("%Y%m%d")
        small = fetcher.get_index_daily(SMALL_CAP_INDEX, start, end_s)
        large = fetcher.get_index_daily(LARGE_CAP_INDEX, start, end_s)
        if small is None or small.empty or large is None or large.empty:
            return {"available": False, "reason": "指数数据为空"}
        return style_snapshot(small, large, windows=windows)
    except Exception as e:  # noqa: BLE001
        logger.warning("获取风格数据失败: %s", e)
        return {"available": False, "reason": str(e)}


def style_switch_hint(snapshot: Dict[str, Any]) -> str:
    """把风格状态翻译成一句可执行提示。"""
    regime = (snapshot or {}).get("regime")
    if regime == "small_cap":
        return "小盘占优：题材/中小市值弹性更高，短线可适度放宽市值上限"
    if regime == "large_cap":
        return "大盘占优：题材退潮期，控制短线仓位，权重/白马更抗跌"
    if regime == "neutral":
        return "风格均衡：按情绪与板块阶段决定，不额外加/减风格暴露"
    return "风格未知：不作为决策依据"
