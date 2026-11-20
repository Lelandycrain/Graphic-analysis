"""F5 地位/辨识度/卡位：日线代理特征 + 打分 + 单笔闸门。

实测依据（1500 只、涨停池 1720 样本、2024-2026，见 run_leader_study.py）：
    sec_rank=1  +2.46%   sec_rank=2  -0.50%   sec_rank=4  -6.92%
    board=1     +1.49%   board=2     -1.47%   board=3     -3.36%
    gap_to_top 1~2 最好（+1.56% / +2.83%），>=4 最差（-1.54%）
    ret20 IC = -0.113（t=-2.62）→ 位置必须惩罚
    lu20（近20日涨停次数）IC = +0.012 → 不作为因子
"""
from __future__ import annotations

from typing import Dict, List, Optional

import pandas as pd


def add_leader_features(
    zt_df: pd.DataFrame,
    sector_map: Optional[Dict[str, str]] = None,
    code_col: str = "代码",
    board_col: str = "连板数",
) -> pd.DataFrame:
    """给当日涨停池追加：sector / max_board / gap_to_top / sec_rank / sector_lu_count。

    sector_map: {code: sector}；为空时用 zt_df 自带的 "sector" 列。
    """
    if zt_df is None or zt_df.empty:
        return pd.DataFrame()
    df = zt_df.copy()
    board = pd.to_numeric(df[board_col], errors="coerce").fillna(1).astype(int)
    df["board"] = board
    if sector_map is not None:
        codes = df[code_col].astype(str).str.zfill(6)
        df["sector"] = codes.map(sector_map).fillna("未知")
    elif "sector" not in df.columns:
        df["sector"] = "未知"

    df["max_board"] = int(board.max())
    df["gap_to_top"] = df["max_board"] - df["board"]
    df["sec_rank"] = df.groupby("sector")["board"].rank(ascending=False, method="min")
    df["sector_lu_count"] = df.groupby("sector")["board"].transform("size")
    return df


def leader_score_v2(
    row: pd.Series,
    pos_pct: Optional[float] = None,
    deviation_level: str = "normal",
) -> Dict[str, object]:
    """地位打分（0~100）+ 扣分项，按实测权重。

    pos_pct: 20 日涨幅在当日全市场的分位（0~1）；None 视为中性。
    deviation_level: normal / warning / severe（来自 F9）。
    """
    score = 0.0
    reasons: List[str] = []
    sec_rank = int(row.get("sec_rank", 99) or 99)
    board = int(row.get("board", 1) or 1)
    gap = int(row.get("gap_to_top", 0) or 0)

    if sec_rank == 1:
        score += 40
        reasons.append("板块内第1")
    elif sec_rank == 2:
        score += 10
        reasons.append("板块内第2")
    else:
        reasons.append(f"板块内第{sec_rank}（跟风）")

    if board == 1:
        score += 20
        reasons.append("首板")
    elif board == 2:
        reasons.append("2板（实测负溢价）")
    else:
        score -= 20
        reasons.append(f"{board}板（拥挤）")

    if 1 <= gap <= 2:
        score += 20
        reasons.append(f"身位差{gap}")
    elif gap == 0:
        score += 10
        reasons.append("最高板")
    elif gap >= 4:
        score -= 20
        reasons.append(f"身位差{gap}（无辨识度）")

    if pos_pct is not None:
        if pos_pct < 0.60:
            score += 20
            reasons.append("位置低")
        elif pos_pct <= 0.80:
            reasons.append("位置中")
        else:
            score -= 20
            reasons.append("位置高")

    if deviation_level == "severe":
        return {"score": 0.0, "veto": True, "reasons": reasons + ["严重异动"]}
    if deviation_level == "warning":
        score -= 20
        reasons.append("异动预警")

    return {"score": round(float(score), 1), "veto": False, "reasons": reasons}


def leader_gate(
    row: pd.Series,
    pos_pct: Optional[float] = None,
    deviation_level: str = "normal",
    retreat: bool = False,
    min_score: float = 40.0,
) -> Dict[str, object]:
    """单笔地位闸门：返回 allow / size_factor / reasons。"""
    if retreat:
        return {"allow": False, "size_factor": 0.0, "score": 0.0,
                "reasons": ["F1 退潮：禁止"]}
    res = leader_score_v2(row, pos_pct=pos_pct, deviation_level=deviation_level)
    score = float(res["score"])
    reasons = list(res["reasons"])
    veto = bool(res["veto"])

    sec_rank = int(row.get("sec_rank", 99) or 99)
    board = int(row.get("board", 1) or 1)
    gap = int(row.get("gap_to_top", 0) or 0)
    if sec_rank >= 2 and board >= 2:
        veto = True
        reasons.append("跟风中位板（永久禁止）")
    if gap >= 4:
        veto = True
        reasons.append("身位差≥4（无辨识度）")
    if pos_pct is not None and pos_pct > 0.80:
        veto = True
        reasons.append("位置>80%分位")

    if veto:
        return {"allow": False, "size_factor": 0.0, "score": score, "reasons": reasons}
    if score < min_score:
        return {"allow": False, "size_factor": 0.0, "score": score, "reasons": reasons}
    factor = 1.0 if score >= 80 else 0.5
    return {"allow": True, "size_factor": factor, "score": score, "reasons": reasons}
