"""X6 可成交性与流动性：**打板的 α 全部来自"封板前成交"**。

[X6 的实测（`run_liquidity_study.py`，232 只 / 3003 个涨停样本）]
    T+1 开盘跳空：均值 **+2.69%**、中位 +1.95%、高开占比 70.5%（75% 分位 +5.12%）
    一字板（买不进）：**6.9%**，其 T+1 收盘 +10.75%（**纸面收益**）
    口径① T 收盘买（=封板价）：均值 **+2.37%**、胜率 60.1%（但这是"理想成交"）
    口径② T+1 开盘买：均值 **−0.24%**（剔一字板 −0.26%）；持有 T+2 −0.36%、T+3 **−0.72%**
    3 日内出现跌停（卖不掉）：**14.1%**
    容量：涨停日成交额中位 3.03 亿 → 1% 参与率 **≈303 万/笔**（10% 分位 ≈60 万）

[结论（本模块的两个判断量）]
    ① **最大可接受入场溢价** = 毛期望 − 成本
       打板：2.37% − 0.102% = **2.27%**；一旦入场价（相对 T 收盘）超过它，就必亏
       而**平均高开 2.69% > 2.27%** → **滑到次日开盘即负期望**（−0.26%）
    ② **可成交判定**：`gap <= max_premium` 才算"能按计划价格上车"
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from src.config import CONFIG

# 实测：打板 T+1 开盘跳空（滑点的实证）
MEASURED_GAP_MEAN = 0.0269      # +2.69%
MEASURED_GAP_MEDIAN = 0.0195    # +1.95%
YIZI_RATIO = 0.069              # 一字板比例
LIMIT_DOWN_3D = 0.141           # 3 日内跌停比例


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("tradability") or {}))


def max_entry_premium(gross: float, cost: float = 0.00102) -> float:
    """**最大可接受入场溢价**（相对信号日收盘）。

    打板：gross=+2.37%（封板价买入的毛期望）、cost=0.102% → 2.27%
    """
    return round(max(0.0, float(gross) - float(cost)), 4)


def is_fillable(gap: float, cap: float) -> Dict[str, Any]:
    """按计划的入场溢价能否成交（gap = T+1 开盘相对 T 收盘的跳空）。"""
    ok = float(gap) <= float(cap)
    return {"gap": round(float(gap), 4), "cap": round(float(cap), 4), "fillable": bool(ok),
            "text": ("可成交" if ok else "溢价过高：放弃或降低仓位")}


def capacity(order_value: float, daily_amount: float,
             participation: float = 0.01) -> Dict[str, Any]:
    """容量：单票可买金额上限（成交额 × 参与率）。"""
    if daily_amount <= 0:
        return {"max_value": 0.0, "participation": participation, "ok": False,
                "text": "无成交额数据"}
    cap = float(daily_amount) * float(participation)
    return {"max_value": round(cap, 2), "participation": participation,
            "ok": bool(float(order_value) <= cap),
            "text": ("容量充足" if float(order_value) <= cap else "超出容量：需拆单或换票")}


def assess_tradability(gross: float, gap: float,
                       daily_amount: float = 0.0, order_value: float = 0.0,
                       config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """一体化：入场溢价是否可接受 + 容量是否够。"""
    c = _cfg(config)
    cost = float(c.get("cost", 0.00102))
    cap = max_entry_premium(gross, cost)
    f = is_fillable(gap, cap)
    out = {"gross": round(float(gross), 4), "cost": cost, "max_premium": cap, **f,
           "live": bool(f["fillable"] and gross > cost)}
    if daily_amount > 0:
        out.update(capacity(order_value, daily_amount,
                            float(c.get("participation", 0.01))))
    out["text"] = (f"{out['text']}｜"
                   + ("毛期望为正且溢价可接受" if out["live"] else "不可做（溢价或期望不达标）"))
    return out


def format_tradability_line(res: Mapping[str, Any]) -> str:
    if not res:
        return "X6: 数据缺失"
    return (f"X6: 毛 {res.get('gross', 0):+.2%} ｜ 最大入场溢价 "
            f"{res.get('max_premium', 0):.2%} ｜ 实际跳空 {res.get('gap', 0):+.2%}"
            f" → {'可成交' if res.get('fillable') else '不可成交'}")
