"""仓位管理：按情绪周期定总仓位、单票上限、风险定仓、止损。"""
from __future__ import annotations

import logging
from typing import Dict, Optional

from src.config import CONFIG

logger = logging.getLogger(__name__)


class PositionSizer:
    """仓位计算器。"""

    def __init__(self, config: Optional[Dict] = None):
        self.cfg = (config or CONFIG)["position"]

    def total_cap_for_cycle(self, cycle: str) -> float:
        """该情绪阶段允许的总仓位上限（0~1）。"""
        return float(self.cfg["cycle_cap"].get(cycle, 0.0))

    def is_allowed(self, cycle: str) -> bool:
        """退潮期禁止开新仓。"""
        return self.total_cap_for_cycle(cycle) > 0

    def size(
        self,
        capital: float,
        price: float,
        cycle: str,
        stop_loss_pct: Optional[float] = None,
    ) -> int:
        """计算可买股数（整手 100 股）。

        综合约束:
            - 情绪周期总仓位上限
            - 单票上限
            - 单笔最大亏损 / 止损幅度
        """
        cap = self.total_cap_for_cycle(cycle)
        if cap <= 0 or price <= 0:
            return 0
        sl = stop_loss_pct or float(self.cfg["stop_loss_pct"])
        if sl <= 0:
            sl = 0.05
        risk_based_value = capital * float(self.cfg["max_loss_per_trade"]) / sl
        cap_based_value = capital * min(cap, float(self.cfg["max_single_position"]))
        value = min(risk_based_value, cap_based_value)
        shares = int(value / price / 100) * 100
        return max(shares, 0)

    def should_stop_loss(self, entry_price: float, current_price: float) -> bool:
        """是否触发止损。"""
        if entry_price <= 0:
            return False
        return (current_price / entry_price - 1.0) <= -float(self.cfg["stop_loss_pct"])

    def take_profit_ratio(self, entry_price: float, current_price: float) -> float:
        """建议止盈比例（0~1），按浮盈分档。"""
        if entry_price <= 0:
            return 0.0
        pnl = current_price / entry_price - 1.0
        if pnl >= 0.20:
            return 1.0
        if pnl >= 0.10:
            return 0.5
        return 0.0
