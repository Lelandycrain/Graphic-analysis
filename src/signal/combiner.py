# -*- coding: utf-8 -*-
"""信号合成（signal combiner）：多因子 → 单一排序分 → 交易信号。

对应开发计划「阶段 4」。三种用法：
    1. **等权**（默认）：`combine(scores)` 不传权重时按因子数平均；
    2. **IC 加权**：`ic_weights(ic_by_factor)` 用历史 IC 给权重，样本不足自动退等权；
    3. **方向已知**：因子本身已调成"越高越好"（如 13.2 反向分）→ `sign="positive"`。

设计约束：
    * 一律**横截面标准化**（z-score）后再加权，避免量纲不同（1% 与 100 分）互相淹没；
    * 缺值不计入该只股票的分母（`Σw` 只累加非缺失项），与 `strong_score` 的归一化口径一致；
    * 权重为 0 或缺样本的因子**不参与**，不会静默当成 0 分拉低排名。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np


@dataclass
class Signal:
    """统一信号结构（回测 `engine` 与纸面 `paper_broker` 共用）。"""

    code: str
    date: str
    score: float
    side: str = "buy"                 # buy / sell
    source: str = ""
    meta: Dict[str, Any] = field(default_factory=dict)

    def as_row(self) -> Dict[str, Any]:
        row = {"code": self.code, "date": self.date,
               "action": self.side, "score": self.score, "source": self.source}
        row.update({k: v for k, v in self.meta.items() if k not in row})
        return row


def zscore(scores: Mapping[str, float]) -> Dict[str, float]:
    """横截面标准化；标准差为 0 或样本 < 2 时原样返回（只减均值）。"""
    vals = {k: float(v) for k, v in (scores or {}).items() if v is not None and not _isnan(v)}
    if not vals:
        return {}
    arr = np.array(list(vals.values()), dtype=float)
    mu = float(arr.mean())
    sd = float(arr.std(ddof=0))
    if len(arr) < 2 or sd < 1e-12:
        return {k: round(v - mu, 6) for k, v in vals.items()}
    return {k: round((v - mu) / sd, 6) for k, v in vals.items()}


def _isnan(x: Any) -> bool:
    try:
        return bool(np.isnan(float(x)))
    except (TypeError, ValueError):
        return True


def _ic_n(v: Any) -> Tuple[float, int]:
    """兼容 (ic, n) / {"ic":..,"n":..} / 纯 ic 三种写法。"""
    if isinstance(v, dict):
        return float(v.get("ic", 0.0) or 0.0), int(v.get("n", 0) or 0)
    if isinstance(v, (tuple, list)) and len(v) >= 2:
        return float(v[0] or 0.0), int(v[1] or 0)
    return float(v or 0.0), 10 ** 9          # 只给 ic 时视为样本充足


def ic_weights(ic_by_factor: Mapping[str, Any], min_samples: int = 60,
               sign: str = "auto") -> Dict[str, float]:
    """由 IC 生成权重。

    sign="auto"      : 权重 = IC（**带符号**）——因子原始方向未知时用它，负 IC 会自动反向；
    sign="positive"  : 权重 = |IC|——因子已调成"越高越好"时用它（如 13.2 反向分）；
    样本 < min_samples 或 IC 为 0 的因子权重为 0；全部为 0 → 退化为等权。
    """
    raw: Dict[str, float] = {}
    for name, v in (ic_by_factor or {}).items():
        ic, n = _ic_n(v)
        if n < int(min_samples) or abs(ic) < 1e-12:
            raw[name] = 0.0
            continue
        raw[name] = abs(ic) if str(sign).lower() == "positive" else ic
    total = sum(abs(v) for v in raw.values())
    if total < 1e-12:
        n_ok = len(raw) or 1
        return {k: round(1.0 / n_ok, 6) for k in raw}
    return {k: round(v / total, 6) for k, v in raw.items()}


def combine(scores_by_factor: Mapping[str, Mapping[str, float]],
            weights: Optional[Mapping[str, float]] = None,
            standardize: bool = True) -> Dict[str, float]:
    """多因子合成：每只股票 = Σ(权重 × 标准化分) / Σ(非缺失权重)。

    scores_by_factor: {"A1": {"000001": 0.8, ...}, "A2": {...}}
    返回 {code: 合成分}（未标准化回 0~1 时也是同量纲，可直接排序）。
    """
    if not scores_by_factor:
        return {}
    names = [k for k, v in scores_by_factor.items()
             if v and (weights is None or abs(float(weights.get(k, 0.0))) > 1e-12)]
    if not names:
        return {}
    if weights is None:
        w = {k: 1.0 / len(names) for k in names}
    else:
        tot = sum(abs(float(weights.get(k, 0.0))) for k in names)
        w = {k: (float(weights.get(k, 0.0)) / tot if tot else 1.0 / len(names)) for k in names}

    norm: Dict[str, Dict[str, float]] = {}
    for k in names:
        raw = {c: float(v) for c, v in (scores_by_factor.get(k) or {}).items()
               if v is not None and not _isnan(v)}
        norm[k] = zscore(raw) if standardize else raw

    codes: set = set()
    for k in names:
        codes |= set(norm[k].keys())
    out: Dict[str, float] = {}
    for c in codes:
        num = den = 0.0
        for k in names:
            if c in norm[k]:
                num += w[k] * norm[k][c]
                den += abs(w[k])
        if den > 1e-12:
            out[c] = round(num / den, 6)
    return out


def to_signals(scores: Mapping[str, float], date: str, top_n: int = 5,
               side: str = "buy", source: str = "",
               min_score: Optional[float] = None,
               ascending: bool = False) -> List[Signal]:
    """排序取前 N 生成信号（默认取分高的做多）。"""
    rows = [(c, float(s)) for c, s in (scores or {}).items() if s is not None and not _isnan(s)]
    if min_score is not None:
        rows = [(c, s) for c, s in rows if (s >= min_score if not ascending else s <= min_score)]
    rows.sort(key=lambda x: x[1], reverse=not ascending)
    return [Signal(code=str(c).zfill(6), date=str(date), score=round(s, 6),
                   side=side, source=source) for c, s in rows[:max(int(top_n), 0)]]


def rank_rows(scores: Mapping[str, float], date: str, top_n: int = 10) -> List[Dict[str, Any]]:
    """给日报用：[(rank, code, score)] 的扁平行。"""
    sigs = to_signals(scores, date, top_n=top_n)
    return [{"rank": i + 1, "code": s.code, "score": s.score, "date": s.date}
            for i, s in enumerate(sigs)]
