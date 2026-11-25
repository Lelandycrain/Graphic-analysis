"""I5 板块宽度与梯队：赚钱效应的"广度"与"结构"。

[与第 7 章（情绪温度）的分工 —— 必须先说清，否则重复计权]
    第 7 章 `sentiment.py`：zt_count / max_board / zhaban_rate / breadth
        → 已进入**温度 T**（6 指标加权分位），并已用 `stage_performance` 验证
    本模块 I5 的增量只有两块：
        ① **市场宽度**的独立量化（advance_ratio、连板梯队），**用缓存日线自算，可回测**
        ② **板块梯队结构**（1板/2板/3板+），**只能做当前快照**
    因此 I5 **不再重复"涨停家数→情绪温度"**，只做"广度独立检验 + 梯队结构描述"。

[数据现实（2026-11-21 实测）]
    ✅ 缓存日线 600 只 × 687 日（2024-01~2026-11）→ 自算涨停/连板/宽度（**可回测**）
    ⚠️ `stock_zt_pool_em(date)`：**只能取最近 30 个交易日**（更早返回空或直接报错）
       -> 板块级梯队**无法历史回测**，只能做当日快照
    ❌ `stock_board_industry_cons_em`：东财 push2 限流（无法建立个股→行业映射）
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG
from src.utils import get_limit_pct

logger = logging.getLogger(__name__)

LEVELS = ("narrow", "normal", "wide", "euphoric", "unknown")

LEVEL_TEXT: Dict[str, str] = {
    "narrow": "宽度窄（上涨占比低）：赚钱效应差，只做龙头、不铺开",
    "normal": "宽度正常：按板块阶段与情绪执行",
    "wide": "宽度好（普涨）：可铺开、可做补涨",
    "euphoric": "宽度极好（普涨 + 高涨停）：注意次日分歧，冲高减仓",
    "unknown": "数据不足：按情绪与板块阶段执行",
}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("breadth") or {}))


def daily_breadth(daily_map: Mapping[str, pd.DataFrame],
                  names: Optional[Mapping[str, str]] = None,
                  config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """逐日市场宽度（用个股日线自算，**不依赖涨停池**，因此可回测）。

    返回列（index=日期）：
        n_stocks / advance_ratio / zt_count / dt_count / max_board / ladder_2plus
    """
    if not daily_map:
        return pd.DataFrame()
    zt_rows: Dict[pd.Timestamp, int] = {}
    dt_rows: Dict[pd.Timestamp, int] = {}
    adv_rows: Dict[pd.Timestamp, list] = {}
    board_max: Dict[pd.Timestamp, int] = {}
    board_2plus: Dict[pd.Timestamp, int] = {}

    for code, raw in daily_map.items():
        if raw is None or raw.empty:
            continue
        d = raw.copy()
        dcol = "date" if "date" in d.columns else ("日期" if "日期" in d.columns else None)
        if dcol is None:
            continue
        d["_date"] = pd.to_datetime(d[dcol], errors="coerce")
        d = d.dropna(subset=["_date"]).sort_values("_date")
        if "pct_chg" not in d.columns:
            continue
        pct = pd.to_numeric(d["pct_chg"], errors="coerce")
        if pct.notna().sum() == 0:
            continue
        arr = pct.to_numpy(dtype=float)
        p = pct / 100.0 if np.nanmax(np.abs(arr)) > 1.5 else pct
        try:
            lim = float(get_limit_pct(code, name=(names or {}).get(code, ""))) - 0.005
        except Exception:  # noqa: BLE001
            lim = 0.095
        is_zt = (p >= lim).fillna(False)
        is_dt = (p <= -lim).fillna(False)
        grp = (~is_zt).cumsum()
        board = is_zt.groupby(grp).cumsum().astype(int)

        for dt, a, z, dn, bd in zip(d["_date"], p, is_zt, is_dt, board):
            if pd.isna(a):
                continue
            adv_rows.setdefault(dt, []).append(bool(a > 0))
            if z:
                zt_rows[dt] = zt_rows.get(dt, 0) + 1
            if dn:
                dt_rows[dt] = dt_rows.get(dt, 0) + 1
            if bd >= 1:
                board_max[dt] = max(board_max.get(dt, 0), int(bd))
                if bd >= 2:
                    board_2plus[dt] = board_2plus.get(dt, 0) + 1

    if not adv_rows:
        return pd.DataFrame()
    idx = sorted(adv_rows)
    out = pd.DataFrame(index=pd.DatetimeIndex(idx))
    out["n_stocks"] = [len(adv_rows[d]) for d in idx]
    out["advance_ratio"] = [float(np.mean(adv_rows[d])) for d in idx]
    out["zt_count"] = [zt_rows.get(d, 0) for d in idx]
    out["dt_count"] = [dt_rows.get(d, 0) for d in idx]
    out["max_board"] = [board_max.get(d, 0) for d in idx]
    out["ladder_2plus"] = [board_2plus.get(d, 0) for d in idx]
    return out


def breadth_level(advance_ratio: Optional[float], zt_count: Optional[float] = None,
                  config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """宽度分档（仅描述，**不产生仓位乘数**）。"""
    c = _cfg(config)
    b1 = float(c.get("narrow", 0.40))
    b2 = float(c.get("wide", 0.60))
    b3 = float(c.get("euphoric", 0.75))
    zt_hi = float(c.get("zt_euphoric", 80))
    if advance_ratio is None or (isinstance(advance_ratio, float) and np.isnan(advance_ratio)):
        lv = "unknown"
    else:
        v = float(advance_ratio)
        if v >= b3 or (zt_count is not None and zt_count >= zt_hi):
            lv = "euphoric"
        elif v >= b2:
            lv = "wide"
        elif v >= b1:
            lv = "normal"
        else:
            lv = "narrow"
    return {"level": lv,
            "advance_ratio": None if advance_ratio is None else round(float(advance_ratio), 4),
            "zt_count": zt_count, "text": LEVEL_TEXT[lv], "cap_mult": 1.0}


def ladder_structure(zt_pool: pd.DataFrame) -> Dict[str, Any]:
    """梯队结构（**仅当日快照**：涨停池只有最近 30 日，不可回测）。

    ladder_ratio = (2板及以上家数) / 总涨停家数 —— 高度是否"接力得上"
    """
    empty = {"n_total": 0, "n_1board": 0, "n_2board": 0, "n_3plus": 0,
             "max_board": 0, "ladder_ratio": None}
    if zt_pool is None or zt_pool.empty:
        return empty
    col = next((c for c in ("连板数", "几天几板", "涨停统计", "连续涨停天数")
                if c in zt_pool.columns), None)
    if col is None:
        n = len(zt_pool)
        return {**empty, "n_total": n, "n_1board": n, "max_board": 1, "ladder_ratio": 0.0}
    if col == "涨停统计":
        vals = pd.to_numeric(zt_pool[col].astype(str).str.split("/").str[0], errors="coerce")
    else:
        vals = pd.to_numeric(zt_pool[col], errors="coerce")
    vals = vals.fillna(1).astype(int)
    n_total = int(len(vals))
    n1 = int((vals == 1).sum())
    n2 = int((vals == 2).sum())
    n3 = int((vals >= 3).sum())
    return {"n_total": n_total, "n_1board": n1, "n_2board": n2, "n_3plus": n3,
            "max_board": int(vals.max()) if n_total else 0,
            "ladder_ratio": round(float((n2 + n3) / n_total), 4) if n_total else None}


def sector_ladder(zt_pool: pd.DataFrame, industry_map: Mapping[str, str]) -> pd.DataFrame:
    """按行业汇总梯队（**仅当日快照**）。industry_map: code -> 行业名（需外部提供）。"""
    if zt_pool is None or zt_pool.empty:
        return pd.DataFrame()
    code_col = next((c for c in ("代码", "code") if c in zt_pool.columns), None)
    if code_col is None:
        return pd.DataFrame()
    df = zt_pool.copy()
    df["_code"] = df[code_col].astype(str).str.zfill(6)
    df["_industry"] = df["_code"].map(dict(industry_map)).fillna("未分类")
    rows = []
    for ind, g in df.groupby("_industry"):
        rows.append({"industry": ind, **ladder_structure(g)})
    return pd.DataFrame(rows).sort_values("n_total", ascending=False).reset_index(drop=True)


def format_breadth_line(breadth: Mapping[str, Any],
                        ladder: Optional[Mapping[str, Any]] = None) -> str:
    if not breadth:
        return "I5: 数据缺失"
    ar = breadth.get("advance_ratio")
    ar_txt = "n/a" if ar is None else f"{ar:.0%}"
    txt = (f"I5: {breadth.get('level')}（上涨占比 {ar_txt} / 涨停 "
           f"{breadth.get('zt_count', 'n/a')}）")
    if ladder:
        txt += (f" | 梯队 1板{ladder.get('n_1board')}/2板{ladder.get('n_2board')}"
                f"/3板+{ladder.get('n_3plus')}（最高 {ladder.get('max_board')} 板）")
    return txt


