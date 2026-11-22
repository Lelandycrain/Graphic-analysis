"""C6 地位与辨识度：龙头 / 中军 / 跟风（谁拿到溢价）。

[为什么这层只能"半量化"]
    ✅ 可算：**连板数**（从日线自算）、当日涨幅、成交额（用于排序强弱）
    ❌ 不可算：**首次封板时间、封单金额、封成比、题材正宗度**
       （`stock_zt_pool_em` 只有**最近 30 个交易日**，无法回测；见 I5 专项 §5）
    -> 所以本模块给的是"**用日线可算的地位代理**"，并在文档里标明
       "封单/首封时间"必须人工看盘。

[三档定义（同日横截面排名）]
    leader 龙头：连板数最高，且（并列时）当日成交额最大
    mid    中军：连板数 >=2 但非最高，或首板里成交额前 20%
    follow 跟风：首板且成交额不在前列
    none   未涨停

[核心命题（docs C6）]
    溢价**归属于龙头**：同日涨停股里，连板数越高、地位越强的那只，
    次日/次三日收益应显著更高（"强者恒强"在**涨停梯队内部**成立）。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG
from src.data.cleaner import standardize_daily
from src.utils import get_limit_pct

logger = logging.getLogger(__name__)

LEVELS = ("leader", "mid", "follow", "none")

LEVEL_TEXT: Dict[str, str] = {
    "leader": "龙头（连板最高/成交额最大）：溢价归属，可接力、可隔夜",
    "mid": "中军（2 板以上或首板前列）：可跟，但**只做补涨不追高**",
    "follow": "跟风（首板且不靠前）：**只做一日游，不留隔夜**",
    "none": "未涨停：按情绪与板块执行",
}

PLAYBOOK: Dict[str, Dict[str, Any]] = {
    "leader": {"max_hold_days": 5, "overnight": True, "relay": True},
    "mid": {"max_hold_days": 3, "overnight": True, "relay": True},
    "follow": {"max_hold_days": 1, "overnight": False, "relay": False},
    "none": {"max_hold_days": 3, "overnight": True, "relay": True},
}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("status") or {}))


def board_count_series(df: pd.DataFrame, code: str,
                       config: Optional[Mapping[str, Any]] = None) -> pd.Series:
    """逐日**连板数**（连续涨停的天数；当日未涨停则为 0）。

    涨停阈值按板块（主板 10% / 创业板·科创板 20% / 北交所 30%），容差 0.5%。
    """
    d = standardize_daily(df)
    if d.empty or "pct_chg" not in d.columns:
        return pd.Series(dtype=float)
    pct = pd.to_numeric(d["pct_chg"], errors="coerce")
    thr = get_limit_pct(code) * 100.0 - 0.5
    is_zt = (pct >= thr).to_numpy()
    out = np.zeros(len(is_zt), dtype=float)
    run = 0.0
    for i, v in enumerate(is_zt):
        run = run + 1.0 if v else 0.0
        out[i] = run
    return pd.Series(out, index=pd.DatetimeIndex(pd.to_datetime(d["date"])))


def status_rank(day: pd.DataFrame, config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """**同一天横截面**给涨停股定地位。

    day 需要列：`code` / `board`（连板数）/ `amount`（成交额，可缺省）。
    返回新增 `status` 列（leader/mid/follow/none）与 `overheated` 标记。

    ⚠️ **实测修正（见 docs §10.3）**：原先用"首板里成交额前 20% = 中军"，
    但实测**这部分反而更差**（前 20% +0.72% vs 其余 +2.07%，差 −1.35%，t=−2.49）
    → 改为：**中军只按连板数（≥2）认定**；首板里成交额过大的标 `overheated`，
    按"跟风"处理（一日游、不隔夜）。
    """
    if day is None or day.empty or "board" not in day.columns:
        return pd.DataFrame()
    d = day.copy()
    d["board"] = pd.to_numeric(d["board"], errors="coerce").fillna(0.0)
    d["amount"] = (pd.to_numeric(d.get("amount"), errors="coerce")
                   if "amount" in d.columns else np.nan)
    zt = d[d["board"] > 0]
    d["status"] = "none"
    d["overheated"] = False
    if zt.empty:
        return d
    max_board = float(zt["board"].max())
    # 首板内部成交额前 20%：实测更差 -> 标 overheated
    first = zt[zt["board"] <= 1]
    hot_thr = (first["amount"].quantile(0.8)
               if len(first) >= 5 and first["amount"].notna().any() else np.nan)
    for idx, r in zt.iterrows():
        if r["board"] >= max_board:
            d.at[idx, "status"] = "leader"
        elif r["board"] >= 2:
            d.at[idx, "status"] = "mid"
        else:
            d.at[idx, "status"] = "follow"
            if pd.notna(hot_thr) and pd.notna(r["amount"]) and r["amount"] >= hot_thr:
                d.at[idx, "overheated"] = True
    return d


def status_playbook(status: str,
                    config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """地位 → 动作（**不改总仓位**）。"""
    s = (status or "none").lower()
    if s not in PLAYBOOK:
        s = "none"
    return {"status": s, "cap_mult": 1.0, "text": LEVEL_TEXT[s], **PLAYBOOK[s]}


def format_status_line(status: str) -> str:
    if not status:
        return "C6: 数据缺失"
    p = status_playbook(status)
    return (f"C6: {p['status']}（{p['text']}）｜ 最长持 {p['max_hold_days']} 日"
            f" ｜ 隔夜 {p['overnight']} ｜ 接力 {p['relay']}")
