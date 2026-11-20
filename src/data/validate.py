"""日线双源交叉校验：新浪 vs 东财。

用途：回测前抽样质检，确认所用数据源可靠、单位口径一致。
比较项：前复权收盘价、日涨跌幅、成交额、成交量（东财手→股统一后应≈1）。
"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from src.data.cleaner import standardize_daily
from src.utils import normalize_code, to_sina_symbol

logger = logging.getLogger(__name__)

try:
    import akshare as ak
except Exception as e:  # noqa: BLE001
    ak = None
    logger.warning("akshare 导入失败: %s", e)

# 默认阈值
CLOSE_TOL = 0.03      # 前复权收盘价平均相对差
RETURN_TOL = 0.002    # 日涨跌幅平均绝对差
AMOUNT_TOL = 0.005    # 成交额平均相对差
VOLUME_RATIO_TOL = 0.02  # 统一单位后成交量比值偏离


def fetch_sina(code: str, start: str, end: str, adjust: str = "qfq") -> pd.DataFrame:
    if ak is None:
        return pd.DataFrame()
    df = ak.stock_zh_a_daily(symbol=to_sina_symbol(code), start_date=start, end_date=end, adjust=adjust)
    return standardize_daily(df)


def fetch_em(code: str, start: str, end: str, adjust: str = "qfq") -> pd.DataFrame:
    if ak is None:
        return pd.DataFrame()
    df = ak.stock_zh_a_hist(symbol=normalize_code(code), period="daily",
                            start_date=start, end_date=end, adjust=adjust)
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.rename(columns={
        "日期": "date", "开盘": "open", "收盘": "close", "最高": "high", "最低": "low",
        "成交量": "volume", "成交额": "amount", "涨跌幅": "pct_chg", "换手率": "turnover",
    })
    s = standardize_daily(df)
    if not s.empty:
        # 东财成交量单位是"手"，统一为"股"
        s["volume"] = s["volume"] * 100.0
    return s


def compare_stock(code: str, sina: pd.DataFrame, em: pd.DataFrame) -> Dict[str, object]:
    if sina is None or sina.empty or em is None or em.empty:
        return {"code": normalize_code(code), "status": "no_data", "n": 0}
    a = sina.set_index("date")
    b = em.set_index("date")
    common = a.index.intersection(b.index)
    if len(common) < 5:
        return {"code": normalize_code(code), "status": "few_overlap", "n": int(len(common))}
    a = a.loc[common]
    b = b.loc[common]
    close_diff = float(np.nanmean((a["close"] - b["close"]).abs() / b["close"].abs()))
    ret_diff = float(np.nanmean((a["close"].pct_change() - b["close"].pct_change()).abs()))
    amount_diff = float(np.nanmean((a["amount"] - b["amount"]).abs() / b["amount"].abs()))
    av = a["volume"].replace(0, np.nan)
    bv = b["volume"].replace(0, np.nan)
    vol_ratio = float(np.nanmedian(av / bv))
    return {
        "code": normalize_code(code), "status": "ok", "n": int(len(common)),
        "close_diff": round(close_diff, 6), "return_diff": round(ret_diff, 6),
        "amount_diff": round(amount_diff, 6), "volume_ratio": round(vol_ratio, 4),
    }


def validate_sample(
    codes: List[str],
    start: str,
    end: str,
    sample_n: int = 10,
    adjust: str = "qfq",
) -> pd.DataFrame:
    """对股票池均匀抽样，做新浪 vs 东财对比。"""
    if not codes:
        return pd.DataFrame()
    n = min(sample_n, len(codes))
    step = max(1, len(codes) // n)
    sample = codes[::step][:n]
    rows = []
    for code in sample:
        sina = em = None
        try:
            sina = fetch_sina(code, start, end, adjust)
        except Exception as e:  # noqa: BLE001
            logger.warning("sina 取数失败 %s: %s", code, e)
        try:
            em = fetch_em(code, start, end, adjust)
        except Exception as e:  # noqa: BLE001
            logger.warning("em 取数失败 %s: %s", code, e)
        rows.append(compare_stock(code, sina, em))
    return pd.DataFrame(rows)


def quality_verdict(
    df: pd.DataFrame,
    close_tol: float = CLOSE_TOL,
    return_tol: float = RETURN_TOL,
    amount_tol: float = AMOUNT_TOL,
    volume_ratio_tol: float = VOLUME_RATIO_TOL,
) -> Dict[str, object]:
    """根据对比结果给出质检结论。"""
    if df is None or df.empty:
        return {"passed": False, "reason": "无对比结果"}
    ok = df[df["status"] == "ok"]
    if ok.empty:
        return {"passed": False, "reason": "无可比样本（可能某源不可用）",
                "statuses": df["status"].value_counts().to_dict()}
    mean_close = float(ok["close_diff"].mean())
    mean_ret = float(ok["return_diff"].mean())
    mean_amt = float(ok["amount_diff"].mean())
    vol_ok = bool(((ok["volume_ratio"] - 1).abs() <= volume_ratio_tol).all())
    passed = (mean_close <= close_tol) and (mean_ret <= return_tol) and (mean_amt <= amount_tol) and vol_ok
    reasons = []
    if mean_close > close_tol:
        reasons.append(f"收盘价差异过大({mean_close:.4f}>{close_tol})")
    if mean_ret > return_tol:
        reasons.append(f"日涨跌幅差异过大({mean_ret:.5f}>{return_tol})")
    if mean_amt > amount_tol:
        reasons.append(f"成交额差异过大({mean_amt:.5f}>{amount_tol})")
    if not vol_ok:
        reasons.append("成交量单位/数值不一致")
    return {
        "passed": bool(passed),
        "n_ok": int(len(ok)),
        "mean_close_diff": round(mean_close, 6),
        "mean_return_diff": round(mean_ret, 6),
        "mean_amount_diff": round(mean_amt, 6),
        "volume_ratio_ok": vol_ok,
        "reason": "通过" if passed else "; ".join(reasons),
    }
