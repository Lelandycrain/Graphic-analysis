"""回测引擎：日线、T+1、涨跌停、手续费、印花税、滑点。

输入:
    price_data: {code: 标准日线 DataFrame}
    signals:    DataFrame[date, code, action(buy/sell), 可选 weight]
    daily_cycle: 可选 DataFrame[date, cycle]，用于按情绪周期限制总仓位
"""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import pandas as pd

from src.config import CONFIG
from src.data.cleaner import standardize_daily
from src.strategy.exit_rules import atr_stop_and_target
from src.strategy.portfolio import (
    count_sectors,
    drawdown_scale,
    risk_based_fraction,
    sector_room,
)
from src.strategy.position import PositionSizer
from src.utils import get_limit_pct
from src.strategy.trading_rules import round_price

logger = logging.getLogger(__name__)


@dataclass
class Position:
    code: str
    shares: int
    cost: float
    buy_date: Optional[pd.Timestamp] = None
    stop_pct: float = 0.05          # 入场时确定的止损幅度（F3）
    take_profit_pct: float = 0.10   # 入场时确定的止盈幅度（R 倍数）
    max_high: float = 0.0           # 持有期内最高价，供时间/移动止损使用


@dataclass
class BacktestResult:
    equity_curve: pd.DataFrame
    trades: pd.DataFrame
    metrics: Dict[str, float] = field(default_factory=dict)


def _limit_price(prev_close: float, pct: float, up: bool = True) -> float:
    if not prev_close or prev_close <= 0:
        return float("nan")
    factor = (1 + pct) if up else (1 - pct)
    return round_price(prev_close * factor)


def check_lookahead(price_data: Dict[str, pd.DataFrame], signals: pd.DataFrame) -> List[str]:
    """前视偏差自检（开发计划「阶段 5」）。

    只报**能确定**的问题，不做价格层面的推断：
      1. 信号引用了行情里不存在的股票（无法成交 → 多数是数据没对齐）；
      2. 信号日**晚于**该股最后一根 K 线（用了未来数据）；
      3. 信号日**早于**该股第一根 K 线（窗口不足，因子多半是 NaN）。
    返回人类可读的问题列表（空列表 = 通过）。
    """
    issues: List[str] = []
    if signals is None or signals.empty:
        return issues
    sig = signals.copy()
    sig["date"] = pd.to_datetime(sig["date"], errors="coerce")
    sig = sig.dropna(subset=["date"])
    sig["code"] = sig["code"].astype(str).str.zfill(6)
    missing = {c for c in sig["code"].unique() if c not in price_data}
    if missing:
        issues.append("信号含 %d 只无行情股票（示例：%s）"
                      % (len(missing), ", ".join(sorted(missing)[:3])))
    late = early = 0
    for code, g in sig.groupby("code"):
        df = price_data.get(code)
        if df is None or df.empty:
            continue
        d = df.copy()
        d["date"] = pd.to_datetime(d["date"])
        first, last = d["date"].min(), d["date"].max()
        if (g["date"] > last).any():
            late += 1
        if (g["date"] < first).any():
            early += 1
    if late:
        issues.append("%d 只股票存在**晚于最后一根 K 线**的信号日（前视偏差）" % late)
    if early:
        issues.append("%d 只股票存在**早于第一根 K 线**的信号日（窗口不足）" % early)
    return issues


class BacktestEngine:
    def __init__(self, config: Optional[Dict] = None, names: Optional[Dict[str, str]] = None):
        self.config = config or CONFIG
        self.names = names or {}          # code -> 名称（ST/退市判定用；缺省则按板块口径）
        self.bt = self.config["backtest"]
        self.sizer = PositionSizer(self.config)

    # ------------------------------------------------------------------
    @staticmethod
    def _prev_close(df: pd.DataFrame, dt) -> Optional[float]:
        sub = df.loc[:dt]
        if len(sub) < 2:
            return None
        return float(sub["close"].iloc[-2])

    @staticmethod
    def _is_yizi_limit_up(row: pd.Series, prev: Optional[float], lim: float) -> bool:
        if prev is None:
            return False
        up = _limit_price(prev, lim, True)
        one_price = row["high"] == row["low"]
        return bool(one_price and row["close"] >= up - 1e-6)

    @staticmethod
    def _is_limit_up_close(row: pd.Series, prev: Optional[float], lim: float) -> bool:
        """收盘价封在涨停（按收盘价买不进）。"""
        if prev is None:
            return False
        up = _limit_price(prev, lim, True)
        return bool(row["close"] >= up - 1e-6)

    @staticmethod
    def _is_limit_down(row: pd.Series, prev: Optional[float], lim: float) -> bool:
        if prev is None:
            return False
        down = _limit_price(prev, lim, False)
        one_price = row["high"] == row["low"]
        return bool(one_price and row["close"] <= down + 1e-6)

    @staticmethod
    def _positions_value(positions: Dict[str, Position], panel: Dict[str, pd.DataFrame], dt) -> float:
        val = 0.0
        for code, pos in positions.items():
            if code not in panel:
                continue
            s = panel[code]
            if dt in s.index:
                val += float(s.loc[dt, "close"]) * pos.shares
            else:
                # 停牌/无当日数据：用最近一个交易日收盘价估值（避免持仓被当 0 计）
                sub = s.loc[:dt]
                if not sub.empty:
                    val += float(sub["close"].iloc[-1]) * pos.shares
        return val

    # ------------------------------------------------------------------
    def run(
        self,
        price_data: Dict[str, pd.DataFrame],
        signals: pd.DataFrame,
        daily_cycle: Optional[pd.DataFrame] = None,
        initial_capital: Optional[float] = None,
        max_hold_days: int = 5,
        stop_loss_pct: Optional[float] = None,
        take_profit_pct: float = 0.10,
        stop_mode: str = "fixed",
        atr_k: float = 2.0,
        tp_r: float = 2.0,
        time_stop_days: int = 0,
        use_auto_exit: bool = True,
        block_limit_up_buy: bool = True,
        cap_series: Optional[pd.DataFrame] = None,
        risk_per_trade: Optional[float] = None,
        dd_halve: Optional[float] = None,
        dd_halt: Optional[float] = None,
        sector_map: Optional[Dict[str, str]] = None,
        max_per_sector: Optional[int] = None,
        entry_price_mode: str = "close",
        allow_open_board_rebuy: bool = False,
        warn_lookahead: bool = True,
    ) -> BacktestResult:
        """回测主循环。

        stop_mode:
            "fixed" : 所有标的使用同一个 stop_loss_pct（v1 口径）
            "atr"   : 入场时按 k×ATR20/close 计算止损，止盈 = tp_r × R（F3）
        time_stop_days:
            >0 时：持有满 N 天仍亏损则离场（不占用短线仓位）
        cap_series:
            可选 DataFrame[date, cap]，用外部情绪仓位覆盖 cycle_cap（取 min，退潮仍为 0）
        risk_per_trade:
            风险定仓：单笔最大亏损占权益比例（与止损幅度共同决定仓位，取 min 约束）
        dd_halve / dd_halt:
            回撤熔断：回撤达 dd_halve 时新仓减半，达 dd_halt 时停止开新仓
        sector_map / max_per_sector:
            单板块暴露上限（同一板块最多持有 N 只）
        entry_price_mode:
            "close" 按信号日收盘价成交（乐观，封板时买不进）
            "open"  按当日开盘价成交（配合把信号移到次日，模拟 T+1 竞价/开盘执行，F8）
        allow_open_board_rebuy:
            True 时"收盘封涨停但盘中开过板"的票**允许成交**（开板回封可成交）——
            按涨停价买入；默认 False 保持旧口径（封板即买不进）。
        warn_lookahead:
            True 时在回测开始前跑 `check_lookahead`，有问题只 warning 不中断。
        """
        if warn_lookahead:
            for _issue in check_lookahead(price_data, signals):
                logger.warning("[前视偏差] %s", _issue)
        initial = float(initial_capital or self.config["position"]["total_capital"])
        cash = initial
        positions: Dict[str, Position] = {}
        trades: List[Dict] = []
        equity_rows: List[Dict] = []

        panel: Dict[str, pd.DataFrame] = {}
        all_dates = set()
        for code, df in price_data.items():
            d = standardize_daily(df)
            if d.empty:
                continue
            d = d.set_index("date").sort_index()
            panel[code] = d
            all_dates |= set(d.index)
        dates = sorted(all_dates)
        if not dates:
            return BacktestResult(pd.DataFrame(), pd.DataFrame(), {})

        sig_map: Dict[pd.Timestamp, List[tuple]] = defaultdict(list)
        if signals is not None and not signals.empty:
            for _, r in signals.iterrows():
                act = str(r.get("action", "")).lower()
                if act in ("buy", "sell"):
                    sig_map[pd.to_datetime(r["date"])].append(
                        (str(r["code"]).zfill(6), act, r.get("weight"))
                    )
        cycle_map: Dict[pd.Timestamp, str] = {}
        if daily_cycle is not None and not daily_cycle.empty:
            for _, r in daily_cycle.iterrows():
                cycle_map[pd.to_datetime(r["date"])] = str(r.get("cycle", ""))

        ext_cap: Dict[pd.Timestamp, float] = {}
        if cap_series is not None and not cap_series.empty:
            cs = cap_series.copy()
            cs["date"] = pd.to_datetime(cs["date"])
            for _, r in cs.iterrows():
                try:
                    ext_cap[pd.to_datetime(r["date"])] = float(r["cap"])
                except (TypeError, ValueError):
                    continue

        max_single = float(self.config["position"]["max_single_position"])
        max_positions = int(self.config["position"]["max_positions"])
        commission = float(self.bt["commission_rate"])
        stamp = float(self.bt["stamp_duty"])
        slip = float(self.bt["slippage"])
        sl = float(stop_loss_pct) if stop_loss_pct is not None else float(self.config["position"]["stop_loss_pct"])
        peak_equity = initial

        for dt in dates:
            cycle = cycle_map.get(dt, "fermentation")
            cap = self.sizer.total_cap_for_cycle(cycle)
            if dt in ext_cap:
                cap = min(cap, ext_cap[dt])

            # ---- 自动离场：止损 / 止盈 / 到期 / 退潮 ----
            if use_auto_exit:
                for code in list(positions.keys()):
                    pos = positions[code]
                    if pos.buy_date is not None and pos.buy_date >= dt:  # T+1
                        continue
                    if code not in panel or dt not in panel[code].index:
                        continue
                    row = panel[code].loc[dt]
                    prev = self._prev_close(panel[code], dt)
                    lim = get_limit_pct(code, name=self.names.get(code, ""))
                    if self._is_limit_down(row, prev, lim):
                        continue
                    px = float(row["close"])
                    pnl = (px / pos.cost - 1.0) if pos.cost > 0 else 0.0
                    hold_days = int(panel[code].loc[pos.buy_date:dt].shape[0]) - 1 if pos.buy_date is not None else 0
                    pos.max_high = max(pos.max_high, float(row["high"]))
                    stop_pct = float(pos.stop_pct) if pos.stop_pct else sl
                    tp_pct = float(pos.take_profit_pct) if pos.take_profit_pct else float(take_profit_pct)
                    reason = None
                    if pnl <= -stop_pct:
                        reason = "止损"
                    elif cycle == "retreat":
                        reason = "退潮"
                    elif pnl >= tp_pct:
                        reason = "止盈"
                    elif time_stop_days > 0 and hold_days >= time_stop_days and pnl <= 0:
                        reason = "时间止损"
                    elif hold_days >= max_hold_days:
                        reason = "到期"
                    if reason:
                        sell_px = px * (1 - slip)
                        proceeds = sell_px * pos.shares
                        fee = proceeds * (commission + stamp)
                        cash += proceeds - fee
                        trades.append({
                            "date": dt, "code": code, "action": "sell",
                            "price": round(sell_px, 3), "shares": pos.shares,
                            "amount": round(proceeds, 2), "fee": round(fee, 2),
                            "pnl": round((sell_px - pos.cost) * pos.shares - fee, 2),
                            "reason": reason,
                        })
                        del positions[code]

            # ---- 卖出（显式信号） ----
            for code, act, _w in sig_map.get(dt, []):
                if act != "sell" or code not in positions:
                    continue
                pos = positions[code]
                if pos.buy_date is not None and pos.buy_date >= dt:  # T+1
                    continue
                if code not in panel or dt not in panel[code].index:
                    continue
                row = panel[code].loc[dt]
                prev = self._prev_close(panel[code], dt)
                lim = get_limit_pct(code, name=self.names.get(code, ""))
                if self._is_limit_down(row, prev, lim):
                    continue  # 跌停一字卖不出
                px = float(row["close"]) * (1 - slip)
                proceeds = px * pos.shares
                fee = proceeds * (commission + stamp)
                cash += proceeds - fee
                trades.append({
                    "date": dt, "code": code, "action": "sell",
                    "price": round(px, 3), "shares": pos.shares,
                    "amount": round(proceeds, 2), "fee": round(fee, 2),
                    "pnl": round((px - pos.cost) * pos.shares - fee, 2),
                })
                del positions[code]

            # ---- 买入（F6：仓位/RR/回撤熔断/板块暴露） ----
            equity_now = cash + self._positions_value(positions, panel, dt)
            peak_equity = max(peak_equity, equity_now)
            cur_dd = (equity_now / peak_equity - 1.0) if peak_equity > 0 else 0.0
            dd_mult = 1.0
            if dd_halve is not None or dd_halt is not None:
                dd_mult = drawdown_scale(cur_dd, halve_at=dd_halve or 0.15,
                                         halt_at=dd_halt or 0.25)
            if cap > 0 and dd_mult > 0:
                sec_counts = count_sectors(positions.keys(), sector_map)
                for code, act, weight in sig_map.get(dt, []):
                    if act != "buy" or code in positions:
                        continue
                    if len(positions) >= max_positions:
                        break
                    if code not in panel or dt not in panel[code].index:
                        continue
                    if max_per_sector is not None and sector_map is not None:
                        sec = sector_map.get(code, "未知")
                        if not sector_room(sec_counts, sec, max_per_sector):
                            continue
                    row = panel[code].loc[dt]
                    prev = self._prev_close(panel[code], dt)
                    lim = get_limit_pct(code, name=self.names.get(code, ""))
                    if self._is_yizi_limit_up(row, prev, lim):
                        continue  # 一字板买不进
                    buy_px_override = None
                    if block_limit_up_buy and self._is_limit_up_close(row, prev, lim):
                        # 收盘封涨停。若盘中开过板（low < 涨停价）→ 开板回封可成交（按涨停价）
                        up_px = _limit_price(prev, lim, True) if prev else float("nan")
                        opened = (prev is not None and row["low"] < up_px - 1e-6)
                        if allow_open_board_rebuy and opened:
                            buy_px_override = float(up_px)
                        else:
                            continue  # 收盘封涨停，按收盘价买不进（F8）
                    px = float(row["close"]) * (1 + slip)
                    if str(entry_price_mode).lower() == "open":
                        px = float(row["open"]) * (1 + slip)
                    if buy_px_override is not None:
                        px = buy_px_override
                    if px <= 0:
                        continue

                    # 先定止损（F3），再据此定仓位（F6 风险定仓）
                    stop_i = sl
                    tp_i = float(take_profit_pct)
                    if str(stop_mode).lower() == "atr":
                        sub = panel[code].loc[:dt]
                        stop_i, tp_i = atr_stop_and_target(
                            sub, code, k=atr_k, r_multiple=tp_r, default_stop=sl
                        )
                    stop_i = float(stop_i or sl)

                    base_frac = min(cap / max_positions, max_single)
                    if weight is not None:
                        try:
                            base_frac = min(float(weight), max_single)
                        except Exception:  # noqa: BLE001
                            pass
                    if risk_per_trade:
                        base_frac = min(base_frac, risk_based_fraction(risk_per_trade, stop_i))
                    per = equity_now * base_frac * dd_mult
                    alloc = min(per, cash)
                    shares = int(alloc / px / 100) * 100
                    if shares <= 0:
                        continue
                    cost = px * shares
                    fee = cost * commission
                    cash -= cost + fee
                    positions[code] = Position(
                        code, shares, px, dt,
                        stop_pct=stop_i, take_profit_pct=tp_i,
                        max_high=float(row["high"]),
                    )
                    if sector_map is not None:
                        sec_bought = sector_map.get(code, "未知")
                        sec_counts[sec_bought] = sec_counts.get(sec_bought, 0) + 1
                    trades.append({
                        "date": dt, "code": code, "action": "buy",
                        "price": round(px, 3), "shares": shares,
                        "amount": round(cost, 2), "fee": round(fee, 2), "pnl": 0.0,
                    })

            # ---- 记录 ----
            pos_val = self._positions_value(positions, panel, dt)
            equity_rows.append({
                "date": dt, "cash": round(cash, 2), "positions_value": round(pos_val, 2),
                "equity": round(cash + pos_val, 2), "n_positions": len(positions), "cycle": cycle,
            })

        equity_curve = pd.DataFrame(equity_rows)
        trades_df = pd.DataFrame(trades)
        from src.backtest.metrics import compute_metrics
        metrics = compute_metrics(equity_curve, trades_df, initial)
        return BacktestResult(equity_curve, trades_df, metrics)
