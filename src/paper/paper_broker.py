# -*- coding: utf-8 -*-
"""纸面撮合（paper broker）：把回测的成交口径搬到实盘/纸面账户。

与 `src/backtest/engine.py` **同一套口径**，差别只有两点（都在这里写死并说明）：
    1. **费用含最低佣金 5 元**（engine 只按费率算，小单会低估成本）——
       对应 `config.paper.min_fee`；要复现回测口径传 `min_fee=0`。
    2. **T+1 由 `PositionBook` 按批次 lot 强制**（engine 用 `buy_date >= dt` 判断），
       因此支持"先卖后买回"的库存股玩法。

成交判定（对应官方规则与 F8 口径）：
    * 买入：一字板（high==low==涨停价）**买不进**；
    * 买入：收盘封涨停但**盘中开过板**（low < 涨停价）→ **可成交**（"开板回封可成交"，
      成交价取涨停价——开板那一刻能买到的最优价就是涨停价）；
    * 买入：收盘封涨停且全天未开板 → 买不进；
    * 卖出：一字跌停（high==low==跌停价）**卖不出**；
    * 其余按 `entry_price_mode`（close/open）成交并加滑点。

本模块不做仓位决策（仓位由 `PositionSizer` 给），只回答"能不能成交、成交价多少"。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import pandas as pd

from src.config import CONFIG
from src.paper.position_book import PositionBook
from src.research.cost_model import effective_commission
from src.strategy.trading_rules import board_rules, price_limits, validate_order
from src.utils import get_limit_pct  # noqa: F401  (保留：与 engine 同源口径)


def _v(bar: Any, key: str, default: Optional[float] = None) -> Optional[float]:
    """从 dict / Series / 具名对象取字段，取不到或 NaN 返回 default。"""
    if bar is None:
        return default
    if isinstance(bar, dict):
        x = bar.get(key, default)
    elif isinstance(bar, pd.Series):
        x = bar.get(key, default)
    else:
        x = getattr(bar, key, default)
    try:
        if x is None or pd.isna(x):
            return default
        return float(x)
    except (TypeError, ValueError):
        return default


@dataclass
class PaperBroker:
    """纸面撮合器（组合 `PositionBook`）。"""

    config: Optional[Dict[str, Any]] = None
    book: Optional[PositionBook] = None
    names: Optional[Dict[str, str]] = None
    entry_price_mode: str = "close"          # close / open
    allow_open_board_rebuy: bool = True      # 开板回封可成交
    min_fee: Optional[float] = None

    def __post_init__(self) -> None:
        self.config = self.config or CONFIG
        self.names = self.names or {}
        pos = self.config.get("position", {})
        if self.book is None:
            self.book = PositionBook(
                max_positions=int(pos.get("max_positions", 4)),
                cash=float(pos.get("total_capital", 1_000_000)),
                count_inventory=True,
            )
        self.bt = self.config.get("backtest", {})
        self.paper_cfg = self.config.get("paper", {})
        self.commission = float(self.bt.get("commission_rate", 0.00025))
        self.stamp = float(self.bt.get("stamp_duty", 0.0005))
        self.slip = float(self.bt.get("slippage", 0.001))
        if self.min_fee is None:
            self.min_fee = float(self.paper_cfg.get("min_fee", 5.0))

    # ---------------- 价格 / 涨跌停 ----------------
    def limits(self, code: str, prev_close: float,
               listed_days: Optional[int] = None) -> Dict[str, Any]:
        return price_limits(prev_close, code, name=self.names.get(code, ""),
                            listed_days=listed_days, config=self.config)


    # ---------------- 能否成交 ----------------
    def can_buy(self, code: str, bar: Any, prev_close: float,
                listed_days: Optional[int] = None) -> Tuple[bool, str, float]:
        """返回 (可买, 原因, 成交价基准)。"""
        lim = self.limits(code, prev_close, listed_days)
        px = _v(bar, "close")
        hi, lo = _v(bar, "high"), _v(bar, "low")
        if px is None or px <= 0:
            return False, "无有效收盘价", 0.0
        up = lim.get("up")
        if up is None:                     # 无涨跌幅限制（新股前 N 日/退市整理首日）
            base = _v(bar, "open") if str(self.entry_price_mode).lower() == "open" else px
            return True, "无涨跌幅限制", float(base or px)
        up = float(up)
        yizi = (hi is not None and lo is not None
                and abs(hi - lo) < 1e-9 and px >= up - 1e-6)
        if yizi:
            return False, "一字涨停买不进", 0.0
        if px >= up - 1e-6:                # 收盘封在涨停
            opened = (lo is not None and lo < up - 1e-6)
            if opened and self.allow_open_board_rebuy:
                return True, "开板回封可成交（按涨停价）", up
            return False, "收盘封涨停买不进", 0.0
        base = _v(bar, "open") if str(self.entry_price_mode).lower() == "open" else px
        return True, "", float(base or px)

    def can_sell(self, code: str, bar: Any, prev_close: float,
                 listed_days: Optional[int] = None) -> Tuple[bool, str]:
        lim = self.limits(code, prev_close, listed_days)
        px = _v(bar, "close")
        hi, lo = _v(bar, "high"), _v(bar, "low")
        if px is None or px <= 0:
            return False, "无有效收盘价"
        dn = lim.get("down")
        if dn is None:
            return True, ""
        dn = float(dn)
        if hi is not None and lo is not None and abs(hi - lo) < 1e-9 and px <= dn + 1e-6:
            return False, "一字跌停卖不出"
        return True, ""

    # ---------------- 下单 ----------------
    def buy(self, code: str, date: Any, bar: Any, prev_close: float,
            shares: Optional[int] = None, target_value: Optional[float] = None,
            reason: str = "", listed_days: Optional[int] = None,
            is_st: bool = False) -> Dict[str, Any]:
        """买入。`shares` 与 `target_value` 二选一（都不给 → 用现金全买）。"""
        code = str(code).zfill(6)
        d = pd.Timestamp(date)
        ok, why, base = self.can_buy(code, bar, prev_close, listed_days)
        if not ok:
            return self.book._reject(code, d, why)

        lim = self.limits(code, prev_close, listed_days)
        up = lim.get("up")
        px = round(base * (1 + self.slip), 3)
        if up is not None:                      # 滑点不得把成交价推到涨停价之上
            px = min(px, float(up))
        r = board_rules(code, name=self.names.get(code, ""), listed_days=listed_days,
                        config=self.config)
        lot = int(r["lot_size"])
        if shares is None:
            budget = float(target_value) if target_value is not None else float(self.book.cash)
            shares = int(max(budget, 0) / px / lot) * lot
        shares = int(shares)
        if shares < lot:
            return self.book._reject(code, d, "不足最小申报数量 %d 股" % lot)

        ok2, reasons = validate_order(
            code, "buy", shares, px, prev_close, name=self.names.get(code, ""),
            listed_days=listed_days, config=self.config, order_type="limit",
            check_cage=False)   # 纸面按收盘/开盘价成交，不做价格笼子
        if not ok2:
            return self.book._reject(code, d, "；".join(reasons))

        amount = px * shares
        fee = float(effective_commission(amount, self.commission, self.min_fee or 0.0))
        st_limit = int(r["st_buy_daily_limit"]) if (is_st and r.get("st_buy_daily_limit")) else None
        res = self.book.buy(code, shares, px, fee, d, reason=reason,
                            is_st=is_st, st_daily_limit=st_limit, lot_size=1)
        if res.get("ok"):
            res.update({"price": px, "amount": round(amount, 2), "fee": round(fee, 2),
                        "fill": "open_board" if "开板" in why else "normal", "note": why})
        return res

    def sell(self, code: str, date: Any, bar: Any, prev_close: float,
             shares: Optional[int] = None, reason: str = "") -> Dict[str, Any]:
        """卖出。`shares` 缺省卖出全部可卖份额（T+1 后的）。"""
        code = str(code).zfill(6)
        d = pd.Timestamp(date)
        ok, why = self.can_sell(code, bar, prev_close)
        if not ok:
            return self.book._reject(code, d, why)
        lim = self.limits(code, prev_close)
        px = round(float(_v(bar, "close")) * (1 - self.slip), 3)
        if lim.get("down") is not None:          # 滑点不得把成交价压到跌停价之下
            px = max(px, float(lim["down"]))
        can = self.book.sellable(code, d)
        shares = can if shares is None else int(shares)
        if shares <= 0:
            return self.book._reject(code, d, "无可卖份额（T+1 或未持有）")
        amount = px * shares
        fee = (float(effective_commission(amount, self.commission, self.min_fee or 0.0))
               + amount * self.stamp)
        return self.book.sell(code, shares, px, fee, d, reason=reason)

    # ---------------- 估值 ----------------
    def mark(self, date: Any, prices: Dict[str, float]) -> Dict[str, float]:
        """当日权益快照。"""
        mv = self.book.market_value(prices)
        return {"cash": round(self.book.cash, 2), "market_value": round(mv, 2),
                "equity": round(self.book.cash + mv, 2),
                "n_positions": self.book.n_positions(pd.Timestamp(date))}
