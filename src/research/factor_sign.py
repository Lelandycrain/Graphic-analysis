"""因子方向体检：判断一个因子应该"正向用、反向用，还是直接剔除"。

背景（docs 第 13.2 节 + 研究结果_v3）：
    v3 因子检验显示动量/换手/成交额类在 1~5 日为**负 IC**，因此
    A2（5 日涨幅）、A5（涨停基因）、A6（换手）不能照抄权重，必须先做方向体检。

判据：
    |mean_ic| >= 0.02 且 |t| >= 2 才算有效；
    再看分层（q1..q5）是否单调，方向与 IC 一致才可用于打分。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from src.research.factor_ic import FACTORS, ic_summary, layer_returns

logger = logging.getLogger(__name__)

IC_MIN = 0.02
T_MIN = 2.0


def monotonic_score(layer: pd.DataFrame) -> Optional[float]:
    """分层收益与分位数的秩相关（越接近 ±1 越单调）。"""
    if layer is None or layer.empty or len(layer) < 2:
        return None
    q = layer["quantile"].to_numpy(dtype=float)
    y = layer["mean_excess"].to_numpy(dtype=float)
    if np.allclose(y, y[0]):
        return 0.0
    rq = pd.Series(q).rank().to_numpy()
    ry = pd.Series(y).rank().to_numpy()
    return float(np.corrcoef(rq, ry)[0, 1])


def direction_of(mean_ic: Optional[float], t_stat: Optional[float], mono: Optional[float]) -> str:
    """给出方向结论。"""
    if mean_ic is None or t_stat is None:
        return "样本不足"
    if abs(mean_ic) < IC_MIN or abs(t_stat) < T_MIN:
        return "无效（噪音）"
    sign_ic = 1 if mean_ic > 0 else -1
    if mono is not None and abs(mono) >= 0.6 and (mono > 0) != (sign_ic > 0):
        return "方向不稳（分层不单调）"
    return "正向（动量/强者恒强）" if sign_ic > 0 else "反向（均值回复/弱者反弹）"


def action_of(direction: str) -> str:
    if direction.startswith("正向"):
        return "保留：按原方向打分"
    if direction.startswith("反向"):
        return "反向使用：因子取负号（或按低分位选股）"
    if direction.startswith("方向不稳"):
        return "弃用：方向不一致，改用其它因子"
    if direction.startswith("无效"):
        return "剔除：不进评分"
    return "待补样本"


def sign_study(
    panel: pd.DataFrame,
    factors: Optional[Sequence[str]] = None,
    horizons: Sequence[int] = (1, 3, 5),
    min_n: int = 20,
    q: int = 5,
) -> pd.DataFrame:
    """输出：每个 factor × horizon 的 IC / t / 单调性 / 方向 / 建议动作。"""
    factors = list(factors or FACTORS.keys())
    ic = ic_summary(panel, factors=factors, horizons=horizons, min_n=min_n)
    if ic.empty:
        return pd.DataFrame()

    rows: List[Dict[str, Any]] = []
    for _, r in ic.iterrows():
        f, h = str(r["factor"]), int(r["horizon"])
        layer = layer_returns(panel, f, horizon=h, q=q)
        mono = monotonic_score(layer)
        spread = None
        if layer is not None and not layer.empty:
            spread = float(layer["mean_excess"].iloc[-1] - layer["mean_excess"].iloc[0])
        direction = direction_of(r.get("mean_ic"), r.get("t_stat"), mono)
        rows.append({
            "factor": f,
            "horizon": h,
            "mean_ic": r.get("mean_ic"),
            "t_stat": r.get("t_stat"),
            "pos_ratio": r.get("pos_ratio"),
            "mono": None if mono is None else round(mono, 3),
            "spread_q5_q1": None if spread is None else round(spread, 5),
            "direction": direction,
            "action": action_of(direction),
        })
    return pd.DataFrame(rows).sort_values(["horizon", "factor"]).reset_index(drop=True)


def summarize_by_factor(study: pd.DataFrame) -> pd.DataFrame:
    """跨周期汇总：一个因子在多个 horizon 上是否同向（一致性越高越可信）。"""
    if study is None or study.empty:
        return pd.DataFrame()
    rows = []
    for f, grp in study.groupby("factor"):
        dirs = grp["direction"].tolist()
        main = max(set(dirs), key=dirs.count)
        rows.append({
            "factor": f,
            "horizons": len(grp),
            "consistent": len(set(dirs)) == 1,
            "main_direction": main,
            "action": action_of(main),
            "mean_ic_avg": round(float(pd.to_numeric(grp["mean_ic"], errors="coerce").mean()), 4),
        })
    return pd.DataFrame(rows).sort_values("mean_ic_avg", ascending=False).reset_index(drop=True)
