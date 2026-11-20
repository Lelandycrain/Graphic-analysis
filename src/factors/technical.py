"""技术面因子：均线、量比、多日涨幅、新高、多头排列、技术评分。"""
from __future__ import annotations

import logging
from typing import Dict, Optional, Sequence

import numpy as np
import pandas as pd

from src.data.cleaner import standardize_daily

logger = logging.getLogger(__name__)


def add_indicators(
    df: pd.DataFrame,
    ma_periods: Sequence[int] = (5, 10, 20, 60),
    new_high_window: int = 60,
) -> pd.DataFrame:
    """给标准化日线追加技术指标列。"""
    out = standardize_daily(df)
    if out.empty:
        return out
    close = out["close"]
    for p in ma_periods:
        out[f"ma{p}"] = close.rolling(p).mean()
    out["vol_ma5"] = out["volume"].rolling(5).mean()
    out["vol_ma20"] = out["volume"].rolling(20).mean()
    # 量比近似：当日量 / 过去5日均量
    out["volume_ratio"] = out["volume"] / out["vol_ma5"].shift(1)
    # ATR20（真实波幅均值）：供波动率自适应止损使用（F3）
    prev_close = close.shift(1)
    tr = pd.concat([
        out["high"] - out["low"],
        (out["high"] - prev_close).abs(),
        (out["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)
    out["atr20"] = tr.rolling(20).mean()
    for n in (3, 5, 10, 20, 30):
        out[f"pct_chg_{n}d"] = close / close.shift(n) - 1.0
    # 新高
    out["high_window"] = out["high"].rolling(new_high_window).max()
    out["is_new_high"] = out["high"] >= out["high_window"]
    # 均线多头排列：短期 > 中期 > 长期
    ma_cols = [f"ma{p}" for p in ma_periods if f"ma{p}" in out.columns]
    if len(ma_cols) >= 2:
        cond = pd.Series(True, index=out.index)
        for i in range(len(ma_cols) - 1):
            cond &= out[ma_cols[i]] > out[ma_cols[i + 1]]
        out["ma_bullish"] = cond
    else:
        out["ma_bullish"] = False
    # 均线发散度（多头强度）
    if "ma5" in out.columns and "ma20" in out.columns:
        out["ma_spread"] = out["ma5"] / out["ma20"] - 1.0
    return out


def latest_row(df: pd.DataFrame) -> Optional[pd.Series]:
    """取最新一行。"""
    if df is None or df.empty:
        return None
    return df.iloc[-1]


def technical_score(df: pd.DataFrame) -> Dict[str, object]:
    """对个股最新形态打技术面分（0~100），并给出明细。"""
    out = add_indicators(df)
    if out.empty or len(out) < 25:
        return {"score": 0.0, "details": {"error": "数据不足"}}
    r = out.iloc[-1]
    score = 0.0
    details: Dict[str, object] = {}

    # 1. 均线多头排列 (+25)
    if bool(r.get("ma_bullish", False)):
        score += 25
        details["ma_bullish"] = True
    else:
        details["ma_bullish"] = False

    # 2. 站上 ma5 (+10)
    if pd.notna(r.get("ma5")) and r["close"] > r["ma5"]:
        score += 10
        details["above_ma5"] = True

    # 3. 多日涨幅 (+15 分段)
    pct5 = r.get("pct_chg_5d", np.nan)
    if pd.notna(pct5):
        if pct5 >= 0.15:
            score += 15
        elif pct5 >= 0.08:
            score += 10
        elif pct5 > 0:
            score += 5
        details["pct_chg_5d"] = float(pct5)

    # 4. 新高 (+15)
    if bool(r.get("is_new_high", False)):
        score += 15
        details["is_new_high"] = True

    # 5. 放量 (+15)：量比 1.2~3 健康，过热扣分
    vr = r.get("volume_ratio", np.nan)
    if pd.notna(vr):
        if 1.2 <= vr <= 3.0:
            score += 15
        elif 3.0 < vr <= 5.0:
            score += 8
        elif vr > 5.0:
            score += 2
        details["volume_ratio"] = float(vr)

    # 6. 健康换手 (+10)
    to = r.get("turnover", np.nan)
    if pd.notna(to):
        if 0.05 <= to <= 0.20:
            score += 10
        elif 0.20 < to <= 0.35:
            score += 5
        details["turnover"] = float(to)

    # 7. 均线发散度 (+10)
    spread = r.get("ma_spread", np.nan)
    if pd.notna(spread) and spread > 0:
        score += min(10, spread * 100)
        details["ma_spread"] = float(spread)

    return {"score": round(float(score), 2), "details": details}


def is_strong_stock(df: pd.DataFrame, cfg: Optional[dict] = None) -> Dict[str, object]:
    """按配置阈值判断是否为强势股（第 13 章标准）。"""
    from src.config import CONFIG

    c = (cfg or CONFIG)["selection"]
    # 防御性转换：YAML 科学计数法可能被解析为字符串
    min_pct_chg_5d = float(c["min_pct_chg_5d"])
    min_turnover = float(c["min_turnover"])
    max_turnover = float(c["max_turnover"])
    min_amount = float(c["min_amount"])
    out = add_indicators(df, new_high_window=int(c.get("new_high_window", 60)))
    if out.empty:
        return {"is_strong": False, "reasons": ["无数据"]}
    r = out.iloc[-1]
    reasons = []
    ok = True

    pct5 = r.get("pct_chg_5d", np.nan)
    if pd.isna(pct5) or pct5 < min_pct_chg_5d:
        ok = False
        reasons.append(f"5日涨幅不足({pct5:.1%})" if pd.notna(pct5) else "无5日涨幅")

    to = r.get("turnover", np.nan)
    if pd.notna(to) and not (min_turnover <= to <= max_turnover):
        ok = False
        reasons.append(f"换手异常({to:.1%})")

    amt = r.get("amount", np.nan)
    if pd.notna(amt) and float(amt) < min_amount:
        ok = False
        reasons.append(f"成交额不足({float(amt):.2e})")

    if not bool(r.get("ma_bullish", False)):
        reasons.append("均线非多头（非硬性）")

    return {"is_strong": ok, "reasons": reasons, "score": technical_score(df)["score"]}
