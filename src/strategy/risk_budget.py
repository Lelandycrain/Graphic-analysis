"""X4 仓位与风险预算：凯利 / 风险预算法 / 蒙特卡洛回撤。

[与 X2/X3 实测的衔接]
    X3 实测（打板、T+3）：胜率 p≈48.4%，盈亏比 b≈1.59，止损 3%
    → 单次交易的**期望 = p·b − (1−p) = +25.4%（以"风险金额"为单位）**

[三个核心公式]
    1) 凯利（以**风险金额**为单位）：f* = (p·b − q) / b
       → 给的是"每笔最多亏总资金的百分比"，**不是仓位**
    2) 风险预算法：仓位 W = r / stop_pct            （r = 允许亏损占总资金比例）
    3) 单票上限：W ≤ max_single（如 30%）→ r ≤ max_single × stop_pct

    => **真正的约束是"单票上限"，不是凯利**：
       3% 止损 + 30% 上限 → 单笔风险只能 0.9%，而凯利建议 16% → 差 18 倍。

[为什么要蒙特卡洛]
    期望为正 ≠ 不会破产。回撤/破产概率取决于**分布形状与下注比例**，
    只能模拟，不能靠点估计。
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

import numpy as np

from src.config import CONFIG


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("risk_budget") or {}))


def kelly_risk(win_rate: float, rr: float) -> Dict[str, float]:
    """凯利：返回**每笔风险占资金的比例**（不是仓位）。

    rr = 盈亏比（平均盈利/平均亏损）。返回 `full` / `half` / `quarter`。
    """
    p = float(win_rate)
    q = 1.0 - p
    b = float(rr)
    if b <= 0:
        return {"full": 0.0, "half": 0.0, "quarter": 0.0, "edge": 0.0}
    edge = p * b - q
    f = edge / b
    f = max(0.0, min(1.0, f))
    return {"full": round(f, 4), "half": round(f / 2, 4),
            "quarter": round(f / 4, 4), "edge": round(edge, 4)}


def position_from_risk(risk_frac: float, stop_pct: float,
                       max_single: float = 0.30,
                       config: Optional[Mapping[str, Any]] = None) -> Dict[str, float]:
    """风险预算法：仓位 = 允许亏损 / 止损幅度，并受**单票上限**约束。"""
    c = _cfg(config)
    cap = float(c.get("max_single", max_single))
    stop = max(1e-6, float(stop_pct))
    raw = float(risk_frac) / stop
    w = min(raw, cap)
    return {"risk_frac": round(float(risk_frac), 4), "stop_pct": round(stop, 4),
            "weight_raw": round(raw, 4), "weight": round(w, 4),
            "capped": bool(raw > cap),
            "risk_after_cap": round(w * stop, 4)}


def simulate(win_rate: float, rr: float, n_trades: int = 200,
             risk_frac: float = 0.01, n_sims: int = 2000,
             seed: int = 0) -> Dict[str, float]:
    """蒙特卡洛：固定风险比例下单 `n_trades` 笔，统计终值与回撤。"""
    rng = np.random.default_rng(seed)
    r = float(risk_frac)
    wins = rng.random((n_sims, n_trades)) < float(win_rate)
    # 赢：+rr×r；输：−r（以资金比例计）
    pnl = np.where(wins, rr * r, -r)
    eq = np.cumprod(1.0 + pnl, axis=1)
    final = eq[:, -1]
    peak = np.maximum.accumulate(np.concatenate([np.ones((n_sims, 1)), eq], axis=1), axis=1)[:, 1:]
    dd = (eq / peak - 1.0).min(axis=1)
    ruin = float((eq.min(axis=1) <= 0.5).mean())
    return {"risk_frac": round(r, 4),
            "final_median": round(float(np.median(final)), 4),
            "final_p05": round(float(np.percentile(final, 5)), 4),
            "mdd_median": round(float(np.median(dd)), 4),
            "mdd_p05": round(float(np.percentile(dd, 5)), 4),
            "ruin_prob": round(ruin, 4),
            "geo_mean": round(float(np.exp(np.log(final).mean())), 4)}


def budget_sweep(win_rate: float, rr: float, risks: Optional[list] = None,
                 n_trades: int = 200, n_sims: int = 1000,
                 config: Optional[Mapping[str, Any]] = None) -> list:
    """扫不同单笔风险比例，返回每档的终值/回撤/破产率。"""
    if risks is None:
        risks = [0.0025, 0.005, 0.009, 0.01, 0.02, 0.05, 0.10, 0.16]
    out = []
    for r in risks:
        out.append(simulate(win_rate, rr, n_trades=n_trades, risk_frac=r,
                            n_sims=n_sims))
    return out


def recommend_risk(win_rate: float, rr: float, max_mdd: float = 0.20,
                   config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """在"回撤中位数不超过 max_mdd"的约束下，选终值几何均值最大的风险比例。"""
    c = _cfg(config)
    cap_risk = float(c.get("max_risk_per_trade", 0.01))
    res = [r for r in budget_sweep(win_rate, rr, config=config)
           if abs(r["mdd_median"]) <= max_mdd]
    if not res:
        return {"risk_frac": 0.0, "reason": "所有档位回撤都超过约束 -> 不做"}
    best = max(res, key=lambda x: x["geo_mean"])
    k = kelly_risk(win_rate, rr)
    # 注意：必须先展开 best 再覆盖 risk_frac，
    # 否则 `{...: ..., **best}` 里 best 的旧值会把约束后的值盖掉（踩过）
    out = dict(best)
    out["risk_frac"] = round(min(best["risk_frac"], cap_risk), 4)
    out.update({"kelly_full": k["full"], "constraint_mdd": max_mdd,
                "note": "取「回撤中位数 ≤ 约束」下的最优，且不超过单笔风险上限"})
    return out


def format_budget_line(rec: Mapping[str, Any]) -> str:
    if not rec:
        return "X4: 数据缺失"
    return (f"X4: 单笔风险 {rec.get('risk_frac', 0):.2%}"
            f"（终值中位 ×{rec.get('final_median', 0):.2f}，"
            f"回撤中位 {rec.get('mdd_median', 0):.1%}，"
            f"破产率 {rec.get('ruin_prob', 0):.2%}）")
