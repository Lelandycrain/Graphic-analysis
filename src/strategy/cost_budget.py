"""X5 交易成本与换手：把成本算到分，并据此判断"哪些买点还活着"。

[与已有模块的关系]
    `src/research/cost_model.py` 已有：往返费率、最低佣金、冲击成本、年摩擦率、成本占比。
    本模块只补三个 X5 专用的判断量：
        ① **名义往返成本**（佣金+印花+过户，不含滑点）
        ② **盈亏平衡滑点**（单边滑点多大时，这个买点就变负期望）
        ③ **最小可行毛收益**（要让"成本占毛期望 ≤ 30%"，毛收益至少多少）

[2026 年 A 股成本口径]
    佣金：双边万 2.5（0.025%/边），最低 5 元
    印花税：**卖出单边 0.05%**（2023-08-28 起减半）
    过户费：双边 0.001%（万 0.1）
    → 名义往返 = 2×0.025% + 0.05% + 2×0.001% = **0.102%**
    滑点：单边千 1 是"温和"假设；**打板抢单**可能 50~100bp，必须单列
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from src.config import CONFIG
from src.research.cost_model import annual_friction_rate, cost_share, net_return

COMMISSION = 0.00025     # 单边万 2.5
STAMP = 0.0005           # 卖出单边千 0.5
TRANSFER = 0.00001       # 单边万 0.1
SLIPPAGE_MILD = 0.001    # 单边千 1（温和）
SLIPPAGE_BOARD = 0.008   # 单边千 8（打板抢单，偏保守）


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("cost_budget") or {}))


def nominal_cost(commission: float = COMMISSION, stamp: float = STAMP,
                 transfer: float = TRANSFER) -> Dict[str, float]:
    """**不含滑点**的往返成本（这是"确定的、可算的"部分）。"""
    total = 2 * commission + stamp + 2 * transfer
    return {"commission": round(2 * commission, 6), "stamp": round(stamp, 6),
            "transfer": round(2 * transfer, 6), "total": round(total, 6)}


def total_cost(slippage: float = SLIPPAGE_MILD,
               commission: float = COMMISSION, stamp: float = STAMP,
               transfer: float = TRANSFER) -> float:
    """往返总成本 = 名义 + 2×单边滑点。"""
    return round(nominal_cost(commission, stamp, transfer)["total"] + 2 * slippage, 6)


def breakeven_slippage(gross: float, commission: float = COMMISSION,
                       stamp: float = STAMP, transfer: float = TRANSFER) -> float:
    """**单边**可承受的最大滑点：净期望 = gross − 名义 − 2×slippage = 0。

    这是最有用的一条：它直接告出"这个买点能容忍多差的成交"。
    """
    base = nominal_cost(commission, stamp, transfer)["total"]
    return round(max(0.0, (float(gross) - base) / 2.0), 6)


def min_gross_for_share(share: float = 0.30, slippage: float = SLIPPAGE_MILD,
                        commission: float = COMMISSION, stamp: float = STAMP,
                        transfer: float = TRANSFER) -> float:
    """要满足"成本占毛收益 ≤ share"，毛收益至少是多少。"""
    c = total_cost(slippage, commission, stamp, transfer)
    return round(c / max(1e-9, float(share)), 6)


def assess(gross: float, slippage: float = SLIPPAGE_MILD,
           config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """对一个买点的毛期望做成本体检。"""
    c = _cfg(config)
    max_share = float(c.get("max_cost_share", 0.30))
    cost = total_cost(slippage)
    net = net_return(gross, cost)
    share = cost_share(gross, cost)
    be = breakeven_slippage(gross)
    return {"gross": round(float(gross), 4), "cost": round(cost, 4),
            "net": round(net, 4), "cost_share": round(share, 4),
            "breakeven_slippage": be,
            "alive": bool(net > 0),
            "passes_share_rule": bool(share <= max_share),
            "verdict": ("可用" if net > 0 and share <= max_share
                        else "净期望为正但成本占比过高" if net > 0 else "成本吃掉全部收益")}


def friction_table(trades_per_day: float, position_frac: float = 0.30,
                   slippage: float = SLIPPAGE_MILD, days: int = 250) -> Dict[str, float]:
    """年摩擦率：给定"每天几笔 + 平均仓位"。"""
    c = total_cost(slippage)
    n = float(trades_per_day) * float(days)
    return {"trades_per_year": n, "cost_per_trade": c,
            "annual_friction": round(annual_friction_rate(n, position_frac, c), 4)}


def format_cost_line(res: Mapping[str, Any]) -> str:
    if not res:
        return "X5: 数据缺失"
    return (f"X5: 毛 {res.get('gross', 0):+.2%} − 成本 {res.get('cost', 0):.2%} = "
            f"净 {res.get('net', 0):+.2%}（成本占毛 {res.get('cost_share', 0):.0%}，"
            f"盈亏平衡滑点 {res.get('breakeven_slippage', 0):.2%}/边）")
