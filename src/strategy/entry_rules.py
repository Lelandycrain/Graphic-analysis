"""F2 买点与节点：四型买点识别 + 盈亏比闸门 + 三层节点检查。

日线代理（无分钟数据时的近似）：
    打板   : 收盘封涨停（非一字）——现实中板上买入，收盘价不可得（F8），单独标记
    半路   : 涨幅 3~7% + 量比 ≥1.5 + 站上 MA5（盘中/收盘买入）
    低吸   : 回踩 MA5 不破 + 缩量 + 站上 MA20
    弱转强 : 高开 ≥1.5% + 收阳 + 涨幅 >2%

节点（三层）：
    大盘节点：指数 5 日收益 > -2%（不在下跌趋势里逆势做）
    板块节点：板块 5 日相对强度 RS > 0
    个股节点：位置 = close/MA20 - 1，低吸要求 < 15%（不追高位）
"""
from __future__ import annotations

from typing import Dict, Optional

import pandas as pd

from src.factors.technical import add_indicators
from src.utils import get_limit_pct

BUY_POINTS = ("打板", "半路", "低吸", "弱转强")


def classify_buy_point(df: pd.DataFrame, code: str = "") -> Dict[str, object]:
    """判断最新一根 K 线属于哪种买点（以及是否可成交）。"""
    out = add_indicators(df)
    if out.empty or len(out) < 25:
        return {"type": None, "tradable": False, "reason": "数据不足"}

    r, prev = out.iloc[-1], out.iloc[-2]
    lim = get_limit_pct(code) * 100.0
    pct = float(r.get("pct_chg", 0.0) or 0.0) / 100.0
    vr = r.get("volume_ratio")
    ma5, ma20 = r.get("ma5"), r.get("ma20")
    is_lu = bool(pct >= lim / 100.0 - 0.005 and r["close"] >= r["high"] - 0.005)
    yizi = bool(is_lu and abs(float(r["high"]) - float(r["low"])) < 1e-9)

    if is_lu:
        return {"type": "打板", "tradable": False,
                "reason": "收盘封涨停，按收盘价买不进（F8）"}
    if pd.notna(ma5) and 0.03 <= pct <= 0.07 and pd.notna(vr) and vr >= 1.5 \
            and float(r["close"]) > float(ma5):
        return {"type": "半路", "tradable": True, "reason": "涨幅中段+放量"}
    if pd.notna(ma5) and pd.notna(ma20) \
            and float(r["low"]) <= float(ma5) * 1.01 \
            and float(r["close"]) >= float(ma5) * 0.99 \
            and float(r["close"]) > float(ma20) \
            and pd.notna(vr) and float(vr) < 0.9:
        return {"type": "低吸", "tradable": True, "reason": "回踩MA5不破+缩量"}
    if float(r["open"]) >= float(prev["close"]) * 1.015 \
            and float(r["close"]) > float(r["open"]) and pct > 0.02:
        return {"type": "弱转强", "tradable": True, "reason": "高开收阳"}
    return {"type": None, "tradable": False, "reason": "未触发四型"}


def rr_gate(
    entry: float,
    stop: float,
    target: float,
    min_rr: float = 2.0,
) -> Dict[str, object]:
    """盈亏比闸门：要求 (target-entry)/(entry-stop) ≥ min_rr。"""
    if not (entry > stop > 0) or target <= entry:
        return {"allow": False, "rr": 0.0, "reason": "价格关系非法"}
    rr = (target - entry) / (entry - stop)
    return {"allow": bool(rr >= min_rr), "rr": round(rr, 2),
            "reason": f"盈亏比 {rr:.2f} {'≥' if rr >= min_rr else '<'} {min_rr}"}


# 买点 × 情绪状态 的允许矩阵：(是否允许, 仓位系数)
# 依据 300 只 × 2024-2026 的日线代理实测（见 run_entry_types.py）
TYPE_STATE_ALLOW: Dict[str, Dict[str, tuple]] = {
    "弱转强": {"热": (True, 1.0), "中": (False, 0.0), "冷": (False, 0.0)},
    "半路": {"热": (True, 0.5), "中": (False, 0.0), "冷": (False, 0.0)},
    "低吸": {"热": (True, 0.5), "中": (True, 0.5), "冷": (False, 0.0)},
    # 打板必须另行通过 F8（可成交）检查
    "打板": {"热": (True, 1.0), "中": (True, 1.0), "冷": (True, 1.0)},
}


def entry_gate(
    buy_type: Optional[str],
    state: str,
    node_ok: bool = True,
    rr_ok: bool = True,
    tradable: bool = True,
) -> Dict[str, object]:
    """单笔入场总闸门：买点类型 × 情绪状态 × 节点 × 盈亏比 × 可成交。"""
    if buy_type not in TYPE_STATE_ALLOW:
        return {"allow": False, "size_factor": 0.0, "reason": "未触发四型买点"}
    if not tradable:
        return {"allow": False, "size_factor": 0.0, "reason": "不可成交（F8）"}
    allowed, factor = TYPE_STATE_ALLOW[buy_type].get(state, (False, 0.0))
    if not allowed:
        return {"allow": False, "size_factor": 0.0,
                "reason": f"{buy_type} 在 {state} 状态不允许"}
    if not node_ok:
        return {"allow": False, "size_factor": 0.0, "reason": "三层节点未通过"}
    if not rr_ok:
        return {"allow": False, "size_factor": 0.0, "reason": "盈亏比 < 2"}
    return {"allow": True, "size_factor": factor,
            "reason": f"{buy_type}@ {state}，系数 {factor:.1f}"}


def node_check(
    market_ret5: Optional[float] = None,
    sector_rs5: Optional[float] = None,
    stock_pos20: Optional[float] = None,
    buy_type: Optional[str] = None,
) -> Dict[str, object]:
    """三层节点检查（返回值用于过滤或降档）。"""
    checks = {}
    if market_ret5 is not None:
        checks["market"] = bool(market_ret5 > -0.02)
    if sector_rs5 is not None:
        checks["sector"] = bool(sector_rs5 > 0)
    if stock_pos20 is not None:
        # 低吸/弱转强要求不在高位；打板/半路不额外限制
        limit = 0.15 if buy_type in ("低吸", "弱转强") else 1.0
        checks["stock"] = bool(stock_pos20 < limit)
    return {"checks": checks, "allow": all(checks.values()) if checks else False}
