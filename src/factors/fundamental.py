"""财务质量因子（C 层）：ROE、现金流/净利润、毛利率、负债率、成长性。

数据来源：akshare `stock_financial_analysis_indicator`（中文列、按报告期）。
本模块只做**纯解析与判定**，不联网，便于离线回测与单测；取数由调用方负责。

阈值（docs 1.3.2 L1/L2，[需回测校准]）：
    ROE 3 年平均 >= 15%
    经营现金流 / 净利润 >= 0.8
    资产负债率 < 60%
    营收 / 利润增速 >= 15%
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

import pandas as pd

from src.config import CONFIG

logger = logging.getLogger(__name__)

DATE_COLS = ["日期", "报告期", "trade_date", "end_date", "报告日期"]
ROE_COLS = ["净资产收益率(%)", "净资产收益率", "加权净资产收益率(%)", "roe"]
GROSS_COLS = ["销售毛利率(%)", "销售毛利率", "毛利率(%)", "gross_margin"]
DEBT_COLS = ["资产负债率(%)", "资产负债率", "debt_ratio"]
REV_GROWTH_COLS = ["主营业务收入增长率(%)", "营业收入同比增长率(%)", "营业收入增长率(%)", "revenue_yoy"]
PROFIT_GROWTH_COLS = ["净利润增长率(%)", "净利润同比增长率(%)", "profit_yoy"]
CASH_RATIO_COLS = ["经营现金净流量与净利润的比率(%)", "经营现金净流量对销售收入比率(%)", "cash_to_profit"]
PROFIT_COLS = ["净利润(元)", "净利润"]
OCF_COLS = ["经营活动产生的现金流量净额(元)", "经营现金流量净额(元)", "每股经营性现金流(元)"]


def _find(df: pd.DataFrame, candidates: List[str]) -> Optional[str]:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def to_pct(value: Any) -> Optional[float]:
    """把 '15.2%' / '15.2' / '--' 之类统一成小数（0.152）。"""
    if value is None:
        return None
    s = str(value).strip().replace(",", "")
    if s in ("", "--", "None", "nan", "NaN"):
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group()) / 100.0
    except ValueError:
        return None


def parse_financials(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    """标准化财务指标表：date, roe, gross_margin, debt_ratio, revenue_yoy, profit_yoy, cash_to_profit。"""
    if df is None or df.empty:
        return pd.DataFrame(columns=["date", "roe", "gross_margin", "debt_ratio",
                                     "revenue_yoy", "profit_yoy", "cash_to_profit"])
    out = pd.DataFrame()
    date_col = _find(df, DATE_COLS)
    out["date"] = pd.to_datetime(df[date_col], errors="coerce") if date_col else pd.NaT

    for name, cols in (
        ("roe", ROE_COLS),
        ("gross_margin", GROSS_COLS),
        ("debt_ratio", DEBT_COLS),
        ("revenue_yoy", REV_GROWTH_COLS),
        ("profit_yoy", PROFIT_GROWTH_COLS),
        ("cash_to_profit", CASH_RATIO_COLS),
    ):
        c = _find(df, cols)
        if not c:
            out[name] = None
            continue
        if name == "cash_to_profit":
            # 该列可能是"倍数"(1.2) 也可能是"百分数"(120)，按量级自适应
            raw = pd.to_numeric(
                df[c].astype(str).str.replace("%", "", regex=False).str.replace(",", "", regex=False),
                errors="coerce",
            )
            if raw.notna().any() and float(raw.abs().max()) <= 5.0:
                out[name] = raw.astype(float)
            else:
                out[name] = df[c].map(to_pct)
        else:
            out[name] = df[c].map(to_pct)

    # 现金流/净利润：优先用直接比率列；否则用 经营现金流 / 净利润
    if out["cash_to_profit"].isna().all():
        ocf_col, np_col = _find(df, OCF_COLS), _find(df, PROFIT_COLS)
        if ocf_col and np_col:
            ocf = pd.to_numeric(df[ocf_col], errors="coerce")
            profit = pd.to_numeric(df[np_col], errors="coerce").replace(0, pd.NA)
            out["cash_to_profit"] = (ocf / profit).astype(float)

    out = out.dropna(subset=["date"]).sort_values("date", ascending=False).reset_index(drop=True)
    return out


def fundamental_metrics(df: Optional[pd.DataFrame], periods: int = 12) -> Dict[str, Any]:
    """汇总最近 `periods` 个报告期（默认 12 期 ≈ 3 年）的质量指标。"""
    f = parse_financials(df)
    if f.empty:
        return {"available": False, "reason": "无财务数据"}
    head = f.head(periods)

    def _avg(col: str) -> Optional[float]:
        s = pd.to_numeric(head[col], errors="coerce").dropna()
        return None if s.empty else round(float(s.mean()), 4)

    def _last(col: str) -> Optional[float]:
        s = pd.to_numeric(head[col], errors="coerce").dropna()
        return None if s.empty else round(float(s.iloc[0]), 4)

    return {
        "available": True,
        "n_periods": int(len(head)),
        "latest_date": str(head["date"].iloc[0])[:10],
        "roe_avg": _avg("roe"),
        "roe_latest": _last("roe"),
        "gross_margin_latest": _last("gross_margin"),
        "debt_ratio_latest": _last("debt_ratio"),
        "cash_to_profit": _avg("cash_to_profit"),
        "revenue_growth_avg": _avg("revenue_yoy"),
        "profit_growth_avg": _avg("profit_yoy"),
    }


def quality_gate(
    metrics: Dict[str, Any],
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """按 docs L1/L2 阈值判定质量门（0~100 打分 + 是否通过）。"""
    c = dict(((config or CONFIG).get("fundamental") or {}))
    roe_min = float(c.get("roe_min", 0.15))
    cash_min = float(c.get("cash_to_profit_min", 0.80))
    debt_max = float(c.get("debt_ratio_max", 0.60))
    growth_min = float(c.get("growth_min", 0.15))

    if not metrics or not metrics.get("available"):
        return {"passed": False, "score": 0.0, "reasons": ["无财务数据（不可判定 -> 不做底仓）"]}

    reasons: List[str] = []
    score = 0.0

    roe = metrics.get("roe_avg")
    if roe is not None:
        if roe >= roe_min:
            score += 30
        else:
            reasons.append(f"ROE 均值 {roe:.1%} < {roe_min:.0%}")

    cash = metrics.get("cash_to_profit")
    if cash is not None:
        if cash >= cash_min:
            score += 20
        else:
            reasons.append(f"现金流/净利润 {cash:.2f} < {cash_min:.2f}")

    debt = metrics.get("debt_ratio_latest")
    if debt is not None:
        if debt < debt_max:
            score += 15
        else:
            reasons.append(f"资产负债率 {debt:.1%} >= {debt_max:.0%}")

    rev = metrics.get("revenue_growth_avg")
    prof = metrics.get("profit_growth_avg")
    growth_ok = [g for g in (rev, prof) if g is not None]
    if growth_ok:
        avg_growth = sum(growth_ok) / len(growth_ok)
        if avg_growth >= growth_min:
            score += 25
        else:
            reasons.append(f"增速均值 {avg_growth:.1%} < {growth_min:.0%}")

    gm = metrics.get("gross_margin_latest")
    if gm is not None and gm > 0:
        score += 10

    return {
        "passed": score >= 60 and not reasons,
        "score": round(score, 1),
        "reasons": reasons,
        "thresholds": {"roe_min": roe_min, "cash_to_profit_min": cash_min,
                       "debt_ratio_max": debt_max, "growth_min": growth_min},
    }
