"""X1 市场状态与情绪周期。

[与第 7 章的去重（关键）]
    情绪周期（ice/repair/fermentation/climax/divergence/retreat）与温度 T **已在**
    `src/factors/sentiment.py` + `src/strategy/emotion_cycle.py` 落地，
    并已用 `stage_performance` 做过验证 -> **X1 不重复实现情绪阶段**。

    本模块只补 **市场状态**（指数环境）这一半，并给出**二维联合表**：
        状态（指数趋势 × 波动）  ×  阶段（情绪温度）  →  总开关 `cycle_cap`

[为什么必须拆成两半]
    情绪 = "今天赚钱效应好不好"（微观、日内变化）
    状态 = "大盘处在什么环境"（中观、周级变化）
    两者会背离：**情绪火热 + 大盘破位** = 最容易亏钱的组合（题材在退潮的指数里补跌）。

[市场状态四档（全部向量化，日线即可算）]
    up      : close > MA60 且 MA20 > MA60          -> 趋势向上
    range   : 其余（在 MA60 上下 5% 内震荡）
    down    : close < MA60 且 MA20 < MA60          -> 趋势向下
    panic   : 20 日波动率分位 >= 90% 且 5 日跌幅 <= -5% -> 恐慌段
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG

logger = logging.getLogger(__name__)

STATES = ("up", "range", "down", "panic")

STATE_TEXT: Dict[str, str] = {
    "up": "趋势向上：可做接力、可隔夜",
    "range": "区间震荡：只做龙头与低吸，缩短持有",
    "down": "趋势向下：**只做超跌反弹，不留隔夜**",
    "panic": "恐慌段：**空仓或极轻仓**，等修复信号",
}

STATE_CAP: Dict[str, float] = {"up": 1.0, "range": 0.7, "down": 0.9, "panic": 0.3}

# ⚠️ 这张表是**实测校准**的结果，而且**刻意做得很温和**，原因如下：
#    A) 状态对**指数自身收益没有预测力**：
#         T+5 up−down = +0.33%（t=1.03）；T+20 = +0.38%（t=0.62）→ 只是方向一致，不显著
#       -> 绝不能拿状态去择时指数。
#    B) 状态对**涨停接力**有"接近显著"的方向性（T+1，按日 cluster）：
#         up +3.29%(118 天) ｜ down +2.63%(73 天) ｜ range +1.65%(900 天) ｜ panic −0.91%(10 天)
#         **up − range = +1.64%（t=1.86）**；down − range = +0.98%（t=1.34）
#       -> 关键不是"涨还是跌"，而是**"有没有趋势"**：up/down 都好，range（震荡）最差。
#    C) **panic**（波动分位≥90% + 5 日跌≥5%）接力为负（−0.91%），但样本仅 10 天
#       -> 只给 0.3，不当硬否决。
#    => 本层仓位差异很小（1.0 / 0.7 / 0.9 / 0.3），
#       **真正的总开关仍是情绪阶段 `cycle_cap`（第 7 章，已单独验证）**。

STAGES = ("ice", "repair", "fermentation", "climax", "divergence", "retreat")

# 二维联合表：`cycle_cap = min(状态上限, 阶段上限)`
STAGE_CAP: Dict[str, float] = {
    "ice": 0.3, "repair": 0.7, "fermentation": 1.0,
    "climax": 0.6, "divergence": 0.4, "retreat": 0.0,
}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("market_state") or {}))


def market_state_series(close: pd.Series,
                        vol_window: int = 20,
                        vol_pct_window: int = 250,
                        config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """逐日市场状态（只用过去数据，无未来函数）。

    返回列：`ma20` / `ma60` / `vol20` / `vol_pct` / `ret5` / `state`。
    """
    c = pd.to_numeric(close, errors="coerce").dropna().sort_index()
    if len(c) < 80:
        return pd.DataFrame()
    cfg = _cfg(config)
    panic_vol = float(cfg.get("panic_vol_pct", 0.90))
    panic_drop = float(cfg.get("panic_drop5", -0.05))

    ma20 = c.rolling(20).mean()
    ma60 = c.rolling(60).mean()
    ret = c.pct_change()
    vol20 = ret.rolling(vol_window).std() * np.sqrt(250)
    vol_pct = vol20.rolling(vol_pct_window, min_periods=60).rank(pct=True)
    ret5 = c.pct_change(5)
    band = c / ma60 - 1.0
    band_thr = float(cfg.get("band", 0.05))

    out = pd.DataFrame({"ma20": ma20, "ma60": ma60, "vol20": vol20,
                        "vol_pct": vol_pct, "ret5": ret5, "band": band}, index=c.index)
    # 判定顺序：panic -> 区间（|band|<=5%，与 MA 排列无关）-> 上行 -> 下行 -> 其余算区间
    # 之所以先判区间：横盘时 MA20/MA60 会因相位而交替穿越，
    # 只按"双均线排列"会把横盘误判成 up/down（单测踩到过）。
    state = np.where(
        (vol_pct >= panic_vol) & (ret5 <= panic_drop), "panic",
        np.where(band.abs() <= band_thr, "range",
                 np.where((band > 0) & (ma20 > ma60), "up",
                          np.where((band < 0) & (ma20 < ma60), "down", "range"))))
    out["state"] = pd.Series(state, index=c.index)
    # 数据不足（MA60 未成形）标 unknown
    out.loc[ma60.isna() | vol_pct.isna(), "state"] = "unknown"
    return out


def state_cap(state: str, config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """市场状态 → 仓位上限乘数（**本层唯一允许改仓位的因素**）。"""
    cfg = _cfg(config)
    mult = dict(cfg.get("caps") or STATE_CAP)
    s = (state or "unknown").lower()
    m = float(mult.get(s, 0.5))
    return {"state": s, "cap_mult": m, "text": STATE_TEXT.get(s, "状态未知：保守处理")}


def joint_cap(state: str, stage: Optional[str] = None,
              config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """**状态 × 阶段** 二维联合 → 总开关（取两者更严）。

    为什么取 min 而不是相乘：两者高度相关（大盘破位往往伴随退潮），
    相乘会**重复打折**（M2 已实证过这种做法的代价）。
    """
    sc = state_cap(state, config=config)
    st = (stage or "").lower()
    stage_mult = STAGE_CAP.get(st, 1.0) if st in STAGE_CAP else 1.0
    m = min(sc["cap_mult"], stage_mult)
    reasons = [f"状态 {sc['state']} → ×{sc['cap_mult']:.1f}"]
    if st in STAGE_CAP:
        reasons.append(f"阶段 {st} → ×{stage_mult:.1f}")
    else:
        reasons.append("阶段未知 → 不折减")
    return {"state": sc["state"], "stage": st or None, "cap_mult": round(m, 3),
            "text": f"{sc['text']}", "reasons": reasons}


def format_state_line(res: Mapping[str, Any]) -> str:
    if not res:
        return "X1: 数据缺失"
    st = res.get("state", "unknown")
    cap = res.get("cap_mult")
    cap_txt = "n/a" if cap is None else f"×{cap:.2f}"
    extra = res.get("reasons") or []
    tail = ("｜" + "；".join(extra)) if extra else ""
    return f"X1: {st}（cap {cap_txt}）{tail}"
