"""F6 仓位与风险预算：纯函数层（可单测、可复用）。

设计原则：每个函数只回答"仓位乘数是多少"，不做 IO、不依赖 config，
由调用方（引擎 / 策略 / CLI）组合。
"""

from __future__ import annotations

from typing import Dict, Iterable, Optional


def kelly_fraction(p: float, b: float, cap: float = 0.25) -> float:
    """凯利比例 f* = p − (1−p)/b，并做分数凯利上限。

    b = 盈亏比（E[W]/E[L]）。b ≤ 0 或期望为负时返回 0。
    """
    if b <= 0 or not (0.0 <= p <= 1.0):
        return 0.0
    f = p - (1.0 - p) / b
    return max(0.0, min(f, float(cap)))


def risk_based_fraction(risk_pct: float, stop_pct: float) -> float:
    """风险定仓：单笔最大亏损占资金比例 / 止损幅度。

    例：risk 2%、stop 8% → 0.25（即 25% 资金）。
    """
    stop_pct = float(stop_pct)
    if stop_pct <= 0:
        return 0.0
    return max(0.0, float(risk_pct)) / stop_pct


def vol_target_fraction(target_vol: float, realized_vol: float,
                        cap: float = 1.0, floor: float = 0.0) -> float:
    """波动率目标：目标波动 / 实际波动，夹在 [floor, cap]。"""
    realized_vol = float(realized_vol or 0.0)
    if realized_vol <= 0:
        return float(cap)
    return max(float(floor), min(float(target_vol) / realized_vol, float(cap)))


def drawdown_scale(dd: float, halve_at: float = 0.15, halt_at: float = 0.25) -> float:
    """回撤熔断：dd 为负值（如 −0.18）。

    ≥ halt_at 的回撤 → 0（停止开新仓）
    ≥ halve_at 的回撤 → 0.5（仓位减半）
    其余 → 1.0
    """
    dd = float(dd)
    if dd <= -abs(float(halt_at)):
        return 0.0
    if dd <= -abs(float(halve_at)):
        return 0.5
    return 1.0


def sector_room(counts: Dict[str, int], sector: str,
                limit: Optional[int]) -> bool:
    """单板块暴露上限：还能不能再开同板块的一只。"""
    if limit is None:
        return True
    return int(counts.get(sector, 0)) < int(limit)


def count_sectors(codes: Iterable[str], sector_map: Optional[Dict[str, str]]) -> Dict[str, int]:
    """统计当前持仓的板块分布（未知板块计为 "未知"）。"""
    counts: Dict[str, int] = {}
    for code in codes:
        sec = (sector_map or {}).get(code, "未知")
        counts[sec] = counts.get(sec, 0) + 1
    return counts


def combine_caps(*caps: Optional[float]) -> float:
    """多约束取最小值（None 视为不约束）。"""
    vals = [float(c) for c in caps if c is not None]
    return min(vals) if vals else 1.0
