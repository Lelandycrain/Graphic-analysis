"""龙头识别因子：连板梯队、市场总龙头、板块龙头、角色分类。"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import pandas as pd

logger = logging.getLogger(__name__)


def _col(df: pd.DataFrame, candidates) -> Optional[str]:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def build_limit_up_ladder(zt_df: pd.DataFrame) -> pd.DataFrame:
    """构建连板梯队（按连板数、首封时间排序）。

    统一列: code, name, board_count, seal_fund, first_seal_time,
            broken_times, industry, pct_chg
    """
    if zt_df is None or zt_df.empty:
        return pd.DataFrame()
    df = zt_df.copy()
    code_col = _col(df, ["代码", "code"])
    name_col = _col(df, ["名称", "name"])
    board_col = _col(df, ["连板数", "连续涨停天数"])
    seal_col = _col(df, ["封板资金", "封单资金"])
    time_col = _col(df, ["首次封板时间", "首封时间"])
    broken_col = _col(df, ["炸板次数"])
    industry_col = _col(df, ["所属行业", "行业"])
    pct_col = _col(df, ["涨跌幅"])

    out = pd.DataFrame()
    out["code"] = df[code_col].astype(str).str.zfill(6) if code_col else ""
    out["name"] = df[name_col].astype(str) if name_col else ""
    out["board_count"] = pd.to_numeric(df[board_col], errors="coerce").fillna(1).astype(int) if board_col else 1
    out["seal_fund"] = pd.to_numeric(df[seal_col], errors="coerce") if seal_col else float("nan")
    out["first_seal_time"] = df[time_col].astype(str) if time_col else ""
    out["broken_times"] = pd.to_numeric(df[broken_col], errors="coerce").fillna(0).astype(int) if broken_col else 0
    out["industry"] = df[industry_col].astype(str) if industry_col else ""
    out["pct_chg"] = pd.to_numeric(df[pct_col], errors="coerce") if pct_col else float("nan")

    out = out.sort_values(["board_count", "first_seal_time"], ascending=[False, True]).reset_index(drop=True)
    return out


def market_dragon(ladder: pd.DataFrame) -> Optional[pd.Series]:
    """市场总龙头：连板数最高，且首封时间最早。"""
    if ladder is None or ladder.empty:
        return None
    top_board = ladder["board_count"].max()
    same = ladder[ladder["board_count"] == top_board].sort_values("first_seal_time")
    return same.iloc[0]


def sector_dragon(ladder: pd.DataFrame, industry: str) -> Optional[pd.Series]:
    """某板块内龙头：板块内连板数最高、首封最早。"""
    if ladder is None or ladder.empty or not industry:
        return None
    sub = ladder[ladder["industry"] == industry]
    if sub.empty:
        return None
    top_board = sub["board_count"].max()
    same = sub[sub["board_count"] == top_board].sort_values("first_seal_time")
    return same.iloc[0]


def leader_indicators(row: pd.Series, market_max_board: int) -> Dict[str, Any]:
    """计算单个标的的龙头指标与角色。"""
    board = int(row.get("board_count", 1) or 1)
    first_time = str(row.get("first_seal_time", "") or "")
    broken = int(row.get("broken_times", 0) or 0)
    seal = row.get("seal_fund", float("nan"))

    # 一字龙/秒板：首封时间在 09:30 前
    t = "".join(ch for ch in first_time if ch.isdigit())
    early = False
    if len(t) >= 4:
        try:
            hhmm = int(t[:4]) if len(t) >= 6 else int(t)
            early = hhmm <= 930 if hhmm > 100 else True
        except Exception:  # noqa: BLE001
            early = False

    # 角色分类
    if board == market_max_board and board >= 3:
        role = "市场总龙头/高度龙"
    elif early and broken == 0 and board >= 2:
        role = "一字龙"
    elif board >= 2:
        role = "板块龙头/连板龙"
    else:
        role = "跟风/首板"

    return {
        "board_count": board,
        "first_seal_time": first_time,
        "is_early_seal": early,
        "broken_times": broken,
        "seal_fund": None if pd.isna(seal) else float(seal),
        "is_market_leader": board == market_max_board and market_max_board >= 3,
        "role": role,
    }


def leader_score(row: pd.Series, market_max_board: int) -> float:
    """龙头综合评分（0~100），用于排序选强。"""
    ind = leader_indicators(row, market_max_board)
    score = 0.0
    score += min(40, ind["board_count"] * 8)          # 连板高度
    if ind["is_early_seal"]:
        score += 20                                     # 封板早
    score += max(0, 15 - ind["broken_times"] * 5)       # 炸板惩罚
    if ind["seal_fund"]:
        score += min(15, (ind["seal_fund"] / 1e8) * 3)  # 封单资金
    if ind["is_market_leader"]:
        score += 10
    return round(min(100.0, score), 2)


def rank_leaders(zt_df: pd.DataFrame) -> pd.DataFrame:
    """对当日涨停池做龙头排序，返回带角色与评分的表。"""
    ladder = build_limit_up_ladder(zt_df)
    if ladder.empty:
        return ladder
    max_board = int(ladder["board_count"].max())
    ladder["role"] = [leader_indicators(r, max_board)["role"] for _, r in ladder.iterrows()]
    ladder["leader_score"] = [leader_score(r, max_board) for _, r in ladder.iterrows()]
    return ladder.sort_values("leader_score", ascending=False).reset_index(drop=True)
