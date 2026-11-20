"""绩效指标：年化、最大回撤、夏普、胜率、盈亏比、平均持有天数。"""
from __future__ import annotations

import logging
from typing import Dict, List

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def _pair_hold_days(trades: pd.DataFrame) -> List[float]:
    """由买入/卖出记录配对计算持有天数（自然日近似）。"""
    if trades is None or trades.empty:
        return []
    days: List[float] = []
    open_buy: Dict[str, pd.Timestamp] = {}
    for _, r in trades.sort_values("date").iterrows():
        code = str(r["code"])
        if r["action"] == "buy":
            open_buy[code] = pd.to_datetime(r["date"])
        elif r["action"] == "sell" and code in open_buy:
            days.append((pd.to_datetime(r["date"]) - open_buy.pop(code)).days)
    return days


def compute_metrics(
    equity_curve: pd.DataFrame,
    trades: pd.DataFrame,
    initial_capital: float,
) -> Dict[str, float]:
    metrics: Dict[str, float] = {
        "total_return": 0.0,
        "annual_return": 0.0,
        "max_drawdown": 0.0,
        "sharpe": 0.0,
        "win_rate": 0.0,
        "profit_factor": 0.0,
        "n_trades": 0,
        "avg_hold_days": 0.0,
    }
    if equity_curve is None or equity_curve.empty:
        return metrics

    eq = equity_curve.copy()
    eq["date"] = pd.to_datetime(eq["date"])
    eq = eq.sort_values("date").reset_index(drop=True)
    equity = eq["equity"].astype(float)

    final = float(equity.iloc[-1])
    metrics["total_return"] = final / initial_capital - 1.0 if initial_capital > 0 else 0.0

    n_days = max(len(eq), 1)
    if n_days > 0 and initial_capital > 0 and final > 0:
        years = n_days / 252.0
        if years > 0:
            metrics["annual_return"] = (final / initial_capital) ** (1 / years) - 1.0

    cummax = equity.cummax()
    drawdown = equity / cummax - 1.0
    metrics["max_drawdown"] = float(drawdown.min())

    daily_ret = equity.pct_change().dropna()
    if len(daily_ret) > 1 and daily_ret.std() > 0:
        metrics["sharpe"] = float(daily_ret.mean() / daily_ret.std() * np.sqrt(252))

    if trades is not None and not trades.empty:
        sells = trades[trades["action"] == "sell"].copy()
        metrics["n_trades"] = int(len(sells))
        if len(sells) > 0:
            pnl = sells["pnl"].astype(float)
            wins = pnl[pnl > 0]
            losses = pnl[pnl < 0]
            metrics["win_rate"] = float(len(wins) / len(pnl)) if len(pnl) else 0.0
            gp = float(wins.sum())
            gl = float(abs(losses.sum()))
            metrics["profit_factor"] = float(gp / gl) if gl > 0 else (float("inf") if gp > 0 else 0.0)
        hold = _pair_hold_days(trades)
        if hold:
            metrics["avg_hold_days"] = float(np.mean(hold))

    return metrics
