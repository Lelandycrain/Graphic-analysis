"""同花顺情绪指数代理面板（F1 实战口径）。

日频输入（同花顺 App 直接读数，单位 %）：
    883992 昨日非ST打板（非一字，可交易）   daban
    883987 昨日非ST炸板                     zhaban
    883986 昨日非ST涨停表现（含一字，可选） zt
    883404 同花顺情绪指数（混合池，可选）   extreme

派生：
    打板赔率 = daban − zhaban      （封板相对炸板的溢价）
    一字溢价 = zt − daban          （含一字与可交易口径的差）
    分界线   = extreme 的正负       （极端资金净方向）

复刻分解（300 只 × 688 天，见 run_ths_proxy.py）：
    封住且非一字 986n : +1.444%
    炸板       987   : −0.531%
    事前集合   992   : +0.833%
    含一字     986   : +1.772%
    （注：复刻口径会把 986−992 放大；真实指数复核见下）

真实同花顺指数复核（2022-03~2026-11，1118 天，见 run_ths_hist.py）：
    883992 均值 +0.867%，P20 −0.77 / P40 +0.32 / P60 +1.35 / P80 +2.46
    打板赔率 992−987 均值 +1.008pp（P20 −0.54 / P80 +2.53）
    一字偏差 986−992 均值 +0.050pp（P20 −1.63 / P80 +1.59）→ 两口径水平接近
    高度有效性 988−992 均值 +0.631pp
    883404：>0 → 次日 +1.244%/胜率 75.9%；<0 → 次日 +0.417%/胜率 57.5%
    五分位 Q1→Q5：+0.497% → +1.435%，胜率 60.7% → 76.1%
    周期：最佳正弦 R²=1.18%，ACF(1)=0.169，AR 样本外 R²=+0.025 → 无钟表周期

阈值一律取真实分位（不是复刻）。
"""
from __future__ import annotations

from typing import Dict, List, Optional

import pandas as pd

from src.config import CONFIG

# 分位阈值（%，来自真实 883992，2022-2026，1118 天）
DABAN_P20, DABAN_P40, DABAN_P60, DABAN_P80 = -0.77, 0.32, 1.35, 2.46
ODDS_MIN, ODDS_STRONG = 0.0, 1.47
YIZI_P80 = 1.59
EXTREME_P20 = -1.29

STAGE_TO_BUCKET = {"ice": 1, "weak": 2, "neutral": 3, "strong": 4, "climax": 5}


def bucket_caps(config: Optional[Dict] = None) -> Dict[int, float]:
    """5 档仓位上限，唯一来源：config.position.bucket_cap。"""
    raw = ((config or CONFIG).get("position", {}) or {}).get("bucket_cap", {}) or {}
    caps: Dict[int, float] = {}
    for k, v in raw.items():
        try:
            caps[int(k)] = float(v)
        except (TypeError, ValueError):
            continue
    return caps or {1: 0.2, 2: 0.3, 3: 0.5, 4: 0.7, 5: 0.8}


def stage_cap(stage: str, config: Optional[Dict] = None) -> float:
    return float(bucket_caps(config).get(STAGE_TO_BUCKET.get(stage, 1), 0.0))


STAGE_CAP = {s: bucket_caps()[b] for s, b in STAGE_TO_BUCKET.items()}
STAGE_LABEL = {
    "ice": "冰点/亏钱效应",
    "weak": "偏弱",
    "neutral": "中性",
    "strong": "偏强（发酵）",
    "climax": "高潮（只减不加）",
}


def ths_stage(daban: float) -> str:
    """按 883992 的分位划分状态。"""
    if daban < DABAN_P20:
        return "ice"
    if daban < DABAN_P40:
        return "weak"
    if daban < DABAN_P60:
        return "neutral"
    if daban < DABAN_P80:
        return "strong"
    return "climax"


def regime_flags(
    panel: pd.DataFrame,
    window: int = 20,
    min_periods: int = 10,
) -> pd.DataFrame:
    """市场 regime 开关（只用当日及以前数据）。

    返回 DataFrame[date, g1, g2, g3]：
        g1: 近 window 日 883992 均值 > 0（打板整体赚钱）
        g2: 近 window 日 883404 为正的天数占比 > 0.5（极端资金净流入居多）
        g3: g1 且 g2
    """
    d = panel.copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d.sort_values("date").set_index("date")
    s992 = pd.to_numeric(d.get("883992"), errors="coerce")
    x404 = pd.to_numeric(d.get("883404"), errors="coerce")
    g1 = (s992.rolling(window, min_periods=min_periods).mean() > 0)
    g2 = ((x404 > 0).astype(float).rolling(window, min_periods=min_periods).mean() > 0.5)
    out = pd.DataFrame({"g1": g1, "g2": g2})
    out["g3"] = out["g1"] & out["g2"]
    return out.fillna(False).reset_index()


def ths_gate(
    daban: float,
    zhaban: float,
    zt: Optional[float] = None,
    extreme: Optional[float] = None,
    config: Optional[Dict] = None,
) -> Dict[str, object]:
    """把 3~4 个同花顺读数转成仓位与打板权限。"""
    daban, zhaban = float(daban), float(zhaban)
    odds = daban - zhaban
    yizi = None if zt is None else float(zt) - daban
    stage = ths_stage(daban)
    cap = stage_cap(stage, config)
    notes: List[str] = []

    # 打板权限：只在"中性/偏强"且赔率为正时允许
    allow_daban = stage in ("neutral", "strong") and odds >= ODDS_MIN
    if stage == "climax":
        notes.append("高潮：只减不加，禁止新开打板")
    elif stage == "ice":
        notes.append("冰点：只做低吸/首板试错，禁止打板")
    elif stage == "weak":
        notes.append("偏弱：只做低吸/半路，禁止打板")
    if odds < ODDS_MIN:
        notes.append(f"打板赔率 {odds:+.2f} < 0：封板不如炸板，禁打板")
    elif odds < ODDS_STRONG:
        notes.append(f"打板赔率 {odds:+.2f} 偏低：只做低吸/半路")

    # 一字溢价：溢价集中在一字板时降一档
    if yizi is not None:
        if yizi > YIZI_P80:
            cap *= 0.7
            notes.append(f"一字溢价 {yizi:+.2f} > {YIZI_P80}：溢价集中在一字板，打板降一档")
        elif yizi < 0:
            notes.append(f"一字溢价 {yizi:+.2f}：溢价扩散到非一字，可交易性好")

    size_factor = 1.0
    if extreme is not None:
        x = float(extreme)
        if x < EXTREME_P20:
            size_factor = 0.5
            cap *= 0.8
            notes.append(f"404={x:+.2f} < {EXTREME_P20}：极端资金净流出，仓位减半 + 打板降档")
        elif x < 0:
            cap *= 0.8
            notes.append(f"404={x:+.2f} < 0：极端资金净流出，打板降档")
        else:
            notes.append(f"404={x:+.2f} > 0：极端资金净流入（分界线上方）")

    return {
        "daban": round(daban, 3),
        "zhaban": round(zhaban, 3),
        "zt": None if zt is None else round(float(zt), 3),
        "extreme": None if extreme is None else round(float(extreme), 3),
        "board_odds": round(odds, 3),
        "yizi_premium": None if yizi is None else round(yizi, 3),
        "stage": stage,
        "stage_label": STAGE_LABEL[stage],
        "cap": round(cap, 3),
        "allow_daban": bool(allow_daban),
        "size_factor": size_factor,
        "notes": notes,
    }
