"""排雷因子：ST、严重异常波动（涨跌幅偏离值）、解禁、减持。

关键口径（固定写死）:
    偏离值 = 个股区间涨跌幅 - 基准指数区间涨跌幅（同期）
    基准指数（A股口径）:
        沪市主板 000002 / 深市主板 399107 / 北交所 899050
        创业板 399102 / 科创板 000688
    严重异动:
        10日偏离值 >= +100%  -> 停牌核查风险
        30日偏离值 >= +200%  -> 停牌核查风险
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import pandas as pd

from src.config import CONFIG, DEVIATION_BENCHMARK
from src.data.cleaner import standardize_daily, standardize_index_daily
from src.utils import get_benchmark_index, get_board, get_board_name, is_st

logger = logging.getLogger(__name__)

SEVERE_10D = float(CONFIG["risk"]["severe_deviation_10d"])
SEVERE_30D = float(CONFIG["risk"]["severe_deviation_30d"])
WARNING_RATIO = float(CONFIG["risk"]["warning_ratio"])


def _close_on_or_before(indexed: pd.DataFrame, dt: pd.Timestamp) -> Optional[float]:
    """取 <= dt 的最近收盘价。"""
    sub = indexed[indexed.index <= dt]
    if sub.empty:
        return None
    return float(sub["close"].iloc[-1])


def compute_window_deviation(
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
    window: int,
) -> Optional[Dict[str, Any]]:
    """计算个股相对基准指数 window 个交易日的涨跌幅偏离值。"""
    s = standardize_daily(stock_daily)
    idx = standardize_index_daily(index_daily)
    if s.empty or idx.empty or len(s) < window + 1:
        return None
    end_dt = s["date"].iloc[-1]
    start_dt = s["date"].iloc[-window - 1]
    stock_ret = float(s["close"].iloc[-1] / s["close"].iloc[-window - 1] - 1.0)
    indexed = idx.set_index("date").sort_index()
    i_end = _close_on_or_before(indexed, end_dt)
    i_start = _close_on_or_before(indexed, start_dt)
    if not i_end or not i_start:
        return None
    index_ret = float(i_end / i_start - 1.0)
    return {
        "window": window,
        "start": start_dt,
        "end": end_dt,
        "stock_ret": stock_ret,
        "index_ret": index_ret,
        "deviation": stock_ret - index_ret,
    }


def check_severe_deviation(
    stock_code: str,
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
) -> Dict[str, Any]:
    """检查严重异常波动（10日/30日偏离值）。

    返回:
        level: normal / warning / severe
        dev10/dev30: 偏离值
        triggered: 是否触发严重异动
        reasons: 说明
    """
    board = get_board(stock_code)
    result: Dict[str, Any] = {
        "board": board,
        "board_name": get_board_name(stock_code),
        "benchmark": get_benchmark_index(stock_code),
        "dev10": None,
        "dev30": None,
        "level": "unknown",
        "triggered": False,
        "reasons": [],
    }
    d10 = compute_window_deviation(stock_daily, index_daily, 10)
    d30 = compute_window_deviation(stock_daily, index_daily, 30)
    if d10 is not None:
        result["dev10"] = d10["deviation"]
    if d30 is not None:
        result["dev30"] = d30["deviation"]

    if d10 is None and d30 is None:
        result["level"] = "no_data"
        result["reasons"].append("数据不足，无法计算偏离值")
        return result

    dev10 = result["dev10"] or 0.0
    dev30 = result["dev30"] or 0.0
    severe = (dev10 >= SEVERE_10D) or (dev30 >= SEVERE_30D)
    warn = (dev10 >= SEVERE_10D * WARNING_RATIO) or (dev30 >= SEVERE_30D * WARNING_RATIO)

    if severe:
        result["level"] = "severe"
        result["triggered"] = True
        if dev10 >= SEVERE_10D:
            result["reasons"].append(f"10日偏离值 {dev10:.1%} >= {SEVERE_10D:.0%}，严重异动，停牌核查风险")
        if dev30 >= SEVERE_30D:
            result["reasons"].append(f"30日偏离值 {dev30:.1%} >= {SEVERE_30D:.0%}，严重异动，停牌核查风险")
    elif warn:
        result["level"] = "warning"
        result["reasons"].append(f"偏离值接近阈值（10日 {dev10:.1%} / 30日 {dev30:.1%}），避免开仓")
    else:
        result["level"] = "normal"
    return result


def evaluate_risk(
    stock_code: str,
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
    stock_name: str = "",
    restricted_release: Optional[pd.DataFrame] = None,
    hold_management: Optional[pd.DataFrame] = None,
) -> Dict[str, Any]:
    """综合排雷：ST + 严重异动 + 解禁 + 减持。"""
    reasons: List[str] = []
    passed = True

    if is_st(stock_name):
        passed = False
        reasons.append(f"{stock_name}: ST/退市风险")

    dev = check_severe_deviation(stock_code, stock_daily, index_daily)
    if dev["level"] == "severe":
        passed = False
        reasons.extend(dev["reasons"])
    elif dev["level"] == "warning":
        reasons.extend(dev["reasons"])

    # 解禁：未来 30 日内有大额解禁
    if restricted_release is not None and not restricted_release.empty:
        try:
            df = restricted_release.copy()
            date_col = next((c for c in df.columns if "解禁" in str(c) or "日期" in str(c)), None)
            if date_col:
                df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
                soon = df[df[date_col].between(pd.Timestamp.now(), pd.Timestamp.now() + pd.Timedelta(days=30))]
                if not soon.empty:
                    reasons.append(f"未来30日内有 {len(soon)} 笔解禁")
        except Exception as e:  # noqa: BLE001
            logger.debug("解禁检查异常: %s", e)

    # 减持：近 30 日有减持
    if hold_management is not None and not hold_management.empty:
        try:
            df = hold_management.copy()
            if "变动方向" in df.columns:
                reduce = df[df["变动方向"].astype(str).str.contains("减持", na=False)]
                if not reduce.empty:
                    reasons.append(f"近期有 {len(reduce)} 笔减持记录")
        except Exception as e:  # noqa: BLE001
            logger.debug("减持检查异常: %s", e)

    return {
        "passed": passed,
        "reasons": reasons,
        "deviation": dev,
        "board": dev["board"],
        "benchmark": dev["benchmark"],
    }
