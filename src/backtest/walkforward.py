"""Walk-forward 样本外检验：滚动训练/测试窗口，训练段选出场参数、测试段评估。

目的（对应 F10）：避免"在一段历史上挑最优参数"的过拟合。
- 训练段：在参数网格中按夏普（交易数不足则惩罚）选最优；
- 测试段：用训练选出的参数跑一次，记录收益/超额；
- 汇总：各窗口正超额比例（框架 KPI #7：> 60%）。

用法（CLI 见 main.py walk-forward）。
"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional, Tuple

import pandas as pd

from src.backtest.engine import BacktestEngine
from src.backtest.replay import _prepare_replay, equal_weight_benchmark
from src.config import CONFIG
from src.data.cleaner import standardize_daily

logger = logging.getLogger(__name__)

# 训练段候选参数（含固定止损作为基线）
DEFAULT_GRID: List[Dict[str, object]] = [
    {"name": "fixed 5%/2R", "stop_mode": "fixed", "stop_loss_pct": 0.05,
     "take_profit_pct": 0.10, "atr_k": 2.0, "tp_r": 2.0},
    {"name": "fixed 7%/2R", "stop_mode": "fixed", "stop_loss_pct": 0.07,
     "take_profit_pct": 0.14, "atr_k": 2.0, "tp_r": 2.0},
    {"name": "atr k1.5/2R", "stop_mode": "atr", "stop_loss_pct": 0.05,
     "take_profit_pct": 0.10, "atr_k": 1.5, "tp_r": 2.0},
    {"name": "atr k2.0/2R", "stop_mode": "atr", "stop_loss_pct": 0.05,
     "take_profit_pct": 0.10, "atr_k": 2.0, "tp_r": 2.0},
    {"name": "atr k2.0/3R", "stop_mode": "atr", "stop_loss_pct": 0.05,
     "take_profit_pct": 0.10, "atr_k": 2.0, "tp_r": 3.0},
    {"name": "atr k2.5/2R", "stop_mode": "atr", "stop_loss_pct": 0.05,
     "take_profit_pct": 0.10, "atr_k": 2.5, "tp_r": 2.0},
]


def _slice_daily(daily_map: Dict[str, pd.DataFrame], start, end) -> Dict[str, pd.DataFrame]:
    """按日期截取行情（保留至少 15 行，避免指标无法计算）。"""
    out: Dict[str, pd.DataFrame] = {}
    for code, raw in daily_map.items():
        d = standardize_daily(raw)
        if d is None or d.empty:
            continue
        sub = d[(d["date"] >= start) & (d["date"] <= end)]
        if len(sub) >= 15:
            out[code] = sub.reset_index(drop=True)
    return out


def _slice_signals(signals: Optional[pd.DataFrame], start, end) -> pd.DataFrame:
    if signals is None or signals.empty:
        return pd.DataFrame(columns=["date", "code", "action"])
    s = signals.copy()
    s["date"] = pd.to_datetime(s["date"])
    return s[(s["date"] >= start) & (s["date"] <= end)].reset_index(drop=True)


def _run_variant(cfg, price_map, sig, cycle_frame, grid_item, hold, block) -> Dict[str, float]:
    res = BacktestEngine(cfg).run(
        price_data=price_map, signals=sig, daily_cycle=cycle_frame,
        max_hold_days=hold, stop_loss_pct=grid_item["stop_loss_pct"],
        take_profit_pct=grid_item["take_profit_pct"], stop_mode=grid_item["stop_mode"],
        atr_k=grid_item["atr_k"], tp_r=grid_item["tp_r"], block_limit_up_buy=block,
    )
    return res.metrics


def _score(metrics: Dict[str, float], min_trades: int) -> float:
    """训练段打分：交易数不足直接淘汰，否则用夏普。"""
    if float(metrics.get("n_trades", 0)) < min_trades:
        return -1e9
    sharpe = metrics.get("sharpe", 0.0)
    if sharpe is None or sharpe != sharpe:
        return -1.0
    return float(sharpe)


def walk_forward_exit(
    daily_map: Dict[str, pd.DataFrame],
    config: Optional[Dict] = None,
    train_months: int = 12,
    test_months: int = 6,
    step_months: int = 6,
    max_hold_days: int = 3,
    top_k: int = 3,
    min_board: int = 2,
    cycle_mode: str = "temperature",
    block_limit_up_buy: bool = True,
    grid: Optional[List[Dict[str, object]]] = None,
    min_train_trades: int = 10,
) -> Tuple[pd.DataFrame, Dict[str, object]]:
    """滚动训练/测试。返回 (明细表, 汇总)。"""
    cfg = config or CONFIG
    prep = _prepare_replay(daily_map, cfg, top_k=top_k, min_board=min_board, cycle_mode=cycle_mode)
    if prep is None:
        return pd.DataFrame(), {}
    signals, cycle_frame = prep["signals"], prep["cycle_frame"]

    cal = sorted({d for raw in daily_map.values() for d in standardize_daily(raw)["date"]})
    if len(cal) < 150:
        return pd.DataFrame(), {}
    last = pd.Timestamp(cal[-1])
    grid = list(grid or DEFAULT_GRID)

    rows: List[Dict[str, object]] = []
    cursor = pd.Timestamp(cal[0])
    while True:
        train_start = cursor
        train_end = train_start + pd.DateOffset(months=train_months)
        test_start = train_end
        test_end = min(test_start + pd.DateOffset(months=test_months), last)
        if train_end >= last or test_end <= test_start:
            break

        train_map = _slice_daily(daily_map, train_start, train_end - pd.Timedelta(days=1))
        test_map = _slice_daily(daily_map, test_start, test_end)
        if not train_map or not test_map:
            cursor += pd.DateOffset(months=step_months)
            continue

        train_sig = _slice_signals(signals, train_start, train_end - pd.Timedelta(days=1))
        test_sig = _slice_signals(signals, test_start, test_end)

        best_score, best_item, best_metrics = -1e18, grid[0], {}
        for item in grid:
            m = _run_variant(cfg, train_map, train_sig, cycle_frame, item,
                             max_hold_days, block_limit_up_buy)
            sc = _score(m, min_train_trades)
            if sc > best_score:
                best_score, best_item, best_metrics = sc, item, m

        oos = _run_variant(cfg, test_map, test_sig, cycle_frame, best_item,
                           max_hold_days, block_limit_up_buy)
        base = _run_variant(cfg, test_map, test_sig, cycle_frame, grid[0],
                            max_hold_days, block_limit_up_buy)
        bench = equal_weight_benchmark(test_map) or {}
        bench_ret = float(bench.get("total_return", 0.0)) if bench else 0.0

        rows.append({
            "train_start": train_start.date(),
            "train_end": (train_end - pd.Timedelta(days=1)).date(),
            "test_start": test_start.date(),
            "test_end": test_end.date(),
            "best_param": best_item["name"],
            "train_return": round(float(best_metrics.get("total_return", 0.0)), 4),
            "train_sharpe": round(float(best_metrics.get("sharpe", 0.0)), 3),
            "oos_return": round(float(oos.get("total_return", 0.0)), 4),
            "oos_excess": round(float(oos.get("total_return", 0.0)) - bench_ret, 4),
            "oos_sharpe": round(float(oos.get("sharpe", 0.0)), 3),
            "oos_pf": round(float(oos.get("profit_factor", 0.0)), 3),
            "oos_trades": int(oos.get("n_trades", 0)),
            "baseline_return": round(float(base.get("total_return", 0.0)), 4),
            "benchmark": round(bench_ret, 4),
        })
        cursor += pd.DateOffset(months=step_months)

    df = pd.DataFrame(rows)
    if df.empty:
        return df, {}
    summary: Dict[str, object] = {
        "windows": int(len(df)),
        "pos_excess_ratio": round(float((df["oos_excess"] > 0).mean()), 4),
        "mean_oos_return": round(float(df["oos_return"].mean()), 4),
        "mean_oos_excess": round(float(df["oos_excess"].mean()), 4),
        "mean_baseline_return": round(float(df["baseline_return"].mean()), 4),
        "param_counts": df["best_param"].value_counts().to_dict(),
    }
    return df, summary

