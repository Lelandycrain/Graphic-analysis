# -*- coding: utf-8 -*-
"""持仓账本（纸面交易）：T+1 可用量、FIFO 成本、库存股、持仓数上限、ST 单日额度。

设计要点（对应开发计划「阶段 7」，与 `src/backtest/engine.py` 的回测口径一致）：
    * **T+1**：当日买入的份额当日不可卖 → `sellable(code, date)` 只统计 `lot.date < date` 的 lot；
    * **库存股（变相日内）**：上一交易日及更早买入的份额即为"库存"，当日可先卖后买回，
      从而在不违反 T+1 的前提下实现统计意义上的日内；
    * **持仓数上限**：默认 **含库存股**（`count_inventory=True`）——否则可用底仓绕过上限；
    * **ST 单日买入额度**：沪/深 ≤50 万股、北交所 ≤20 万股（doc 16.1 / 上交所 4.4.10、深 4.5.4、北 4.5.4）；
    * **成本法**：FIFO（先买先卖），同时给出移动加权均价 `avg_cost` 供展示。

本模块只做账本与校验，**不判断行情**（涨跌停/一字/开板回封由调用方或 `paper_broker` 判定）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import pandas as pd


@dataclass
class Lot:
    """一笔买入形成的持仓批次。"""

    code: str
    shares: int
    price: float
    fee: float
    date: pd.Timestamp
    reason: str = ""

    @property
    def cost(self) -> float:
        """含费用的单位成本。"""
        return (self.price * self.shares + self.fee) / self.shares if self.shares else 0.0


@dataclass
class PositionBook:
    """持仓账本。"""

    max_positions: int = 4
    count_inventory: bool = True
    cash: float = 0.0
    lots: Dict[str, List[Lot]] = field(default_factory=dict)
    closed: List[Dict[str, Any]] = field(default_factory=list)     # 已实现卖出记录
    rejected: List[Dict[str, Any]] = field(default_factory=list)   # 拒单记录（便于归因）
    _st_bought: Dict[str, int] = field(default_factory=dict)       # "code|YYYYMMDD" -> 当日已买股数

    # ---------------- 查询 ----------------
    def hold_codes(self, date: Optional[pd.Timestamp] = None) -> List[str]:
        """当前持有（份额 > 0）的代码；`count_inventory=False` 时排除当日买入。"""
        out = []
        for code, lots in self.lots.items():
            if not lots:
                continue
            if date is not None and not self.count_inventory:
                if all(pd.Timestamp(x.date) >= pd.Timestamp(date) for x in lots):
                    continue
            out.append(code)
        return out

    def n_positions(self, date: Optional[pd.Timestamp] = None) -> int:
        return len(self.hold_codes(date))

    def shares(self, code: str) -> int:
        return sum(x.shares for x in self.lots.get(code, []))

    def sellable(self, code: str, date: pd.Timestamp) -> int:
        """T+1：只有**买入日早于 date** 的批次可卖（当日买入不可卖）。"""
        d = pd.Timestamp(date)
        return sum(x.shares for x in self.lots.get(code, []) if pd.Timestamp(x.date) < d)

    def inventory_shares(self, code: str, date: pd.Timestamp) -> int:
        """库存股 = 可卖份额（上一交易日及更早买入）。"""
        return self.sellable(code, date)

    def avg_cost(self, code: str) -> float:
        lots = self.lots.get(code, [])
        sh = sum(x.shares for x in lots)
        if not sh:
            return 0.0
        return sum(x.cost * x.shares for x in lots) / sh

    def market_value(self, prices: Dict[str, float]) -> float:
        return sum(self.shares(c) * float(prices.get(c, 0.0) or 0.0) for c in self.lots)

    def equity(self, prices: Dict[str, float]) -> float:
        return self.cash + self.market_value(prices)

    # ---------------- 买入 ----------------
    def buy(self, code: str, shares: int, price: float, fee: float,
            date: pd.Timestamp, reason: str = "", is_st: bool = False,
            st_daily_limit: Optional[int] = None, lot_size: int = 100) -> Dict[str, Any]:
        """买入并登记批次。返回 {ok, reason, ...}；失败不改变账本。"""
        code = str(code).zfill(6)
        d = pd.Timestamp(date)
        shares = int(shares)
        if shares <= 0:
            return self._reject(code, d, "shares<=0")
        if int(lot_size) > 0 and shares % int(lot_size) != 0:
            return self._reject(code, d, "非 %d 股整数倍" % int(lot_size))
        cost = float(price) * shares + float(fee)
        if cost > self.cash + 1e-6:
            return self._reject(code, d, "现金不足")
        if code not in self.lots and self.n_positions(d) >= int(self.max_positions):
            return self._reject(code, d, "持仓数上限 %d" % int(self.max_positions))
        key = "%s|%s" % (code, d.strftime("%Y%m%d"))
        if is_st and st_daily_limit and self._st_bought.get(key, 0) + shares > int(st_daily_limit):
            return self._reject(code, d, "ST 单日买入额度 %d" % int(st_daily_limit))

        self.cash -= cost
        self.lots.setdefault(code, []).append(
            Lot(code=code, shares=shares, price=float(price), fee=float(fee), date=d, reason=reason)
        )
        if is_st and st_daily_limit:
            self._st_bought[key] = self._st_bought.get(key, 0) + shares
        return {"ok": True, "code": code, "shares": shares, "price": float(price),
                "fee": float(fee), "date": d}

    # ---------------- 卖出 ----------------
    def sell(self, code: str, shares: int, price: float, fee: float,
             date: pd.Timestamp, reason: str = "") -> Dict[str, Any]:
        """FIFO 卖出。T+1 校验：不可卖当日买入的份额。"""
        code = str(code).zfill(6)
        d = pd.Timestamp(date)
        shares = int(shares)
        can = self.sellable(code, d)
        if shares <= 0:
            return self._reject(code, d, "shares<=0")
        if shares > can:
            return self._reject(code, d, "可卖不足（T+1）：可卖 %d / 请求 %d" % (can, shares))

        lots = self.lots.get(code, [])
        left, cost_sum, consumed = shares, 0.0, []
        for lot in lots:
            if left <= 0:
                break
            if pd.Timestamp(lot.date) >= d:      # 当日买入，不可卖
                continue
            take = min(lot.shares, left)
            cost_sum += lot.cost * take
            lot.shares -= take
            left -= take
            consumed.append({"date": str(lot.date.date()), "shares": take, "cost": lot.cost})
        self.lots[code] = [x for x in lots if x.shares > 0]
        if not self.lots[code]:
            self.lots.pop(code, None)

        proceeds = float(price) * shares
        self.cash += proceeds - float(fee)
        rec = {"code": code, "shares": shares, "price": float(price), "fee": float(fee),
               "date": d, "pnl": proceeds - float(fee) - cost_sum,
               "cost": cost_sum / shares if shares else 0.0,
               "reason": reason, "lots": consumed}
        self.closed.append(rec)
        return {"ok": True, **rec}

    # ---------------- 辅助 ----------------
    def _reject(self, code: str, date: pd.Timestamp, why: str) -> Dict[str, Any]:
        rec = {"code": code, "date": date, "reason": why}
        self.rejected.append(rec)
        return {"ok": False, **rec}

    def snapshot(self, date: pd.Timestamp, prices: Optional[Dict[str, float]] = None) -> pd.DataFrame:
        """持仓快照：份额 / 可卖（T+1）/ 库存股 / 均价 / 市值 / 浮盈。"""
        prices = prices or {}
        rows = []
        for code, lots in self.lots.items():
            sh = sum(x.shares for x in lots)
            if sh <= 0:
                continue
            px = float(prices.get(code, 0.0) or 0.0)
            avg = self.avg_cost(code)
            rows.append({"code": code, "shares": sh,
                         "sellable": self.sellable(code, date),
                         "inventory": self.inventory_shares(code, date),
                         "avg_cost": round(avg, 4), "price": px,
                         "market_value": round(px * sh, 2),
                         "unrealized": round((px - avg) * sh, 2) if px else 0.0,
                         "lots": len(lots),
                         "first_buy": min(str(x.date.date()) for x in lots)})
        return pd.DataFrame(rows)
