"""F6 仓位/风险预算 A/B：基准 vs 风险定仓 vs 回撤熔断 vs 板块暴露。

用法: py run_position_study.py 500
输出: output/position_study.txt
"""
import copy
import json
import os
import sys

import pandas as pd

from src.backtest.engine import BacktestEngine
from src.backtest.replay import equal_weight_benchmark
from src.config import CONFIG
from src.research.overlay import build_ths_cap
from src.strategy.entry_scan import scan_entries

N = int(sys.argv[1]) if len(sys.argv) > 1 else 500
PERIODS = [("IS 2024-2026", "2024-01-01", "2026-11-06"),
           ("OOS 2022-2023", "2022-01-01", "2023-12-31")]
MANIFEST = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
STEP = len(MANIFEST) / N
CODES = [MANIFEST[int(i * STEP)] for i in range(N)]
NEW = "data/cache/bulk/{c}_20240101_20261106.pkl"
OLD = "data/cache/bulk_hist/{c}.pkl"

IND = json.load(open("data/cache/code_industry.json", encoding="utf-8"))
SECTOR = {c: (IND.get(c) or ["", "", "未知"])[2] for c in CODES}


def load(start, end):
    daily = {}
    for code in CODES:
        for path in (NEW.format(c=code), OLD.format(c=code)):
            if not os.path.exists(path):
                continue
            try:
                d = pd.read_pickle(path)
            except Exception:  # noqa: BLE001
                continue
            if d is None or d.empty:
                continue
            d = d.copy()
            d["date"] = pd.to_datetime(d["date"])
            d = d[(d["date"] >= start) & (d["date"] <= end)]
            if len(d) >= 60:
                daily[code] = d.reset_index(drop=True)
                break
    return daily


THS = pd.read_csv("output/ths_hist.csv")
CAP = build_ths_cap(THS, mode="blend")
CFG = copy.deepcopy(CONFIG)
CFG["position"]["max_positions"] = 2

VARIANTS = [
    ("V0 基准 cap/2", {}),
    ("V1 风险2%", {"risk_per_trade": 0.02}),
    ("V2 +回撤熔断15/25", {"risk_per_trade": 0.02, "dd_halve": 0.15, "dd_halt": 0.25}),
    ("V3 +板块≤1", {"risk_per_trade": 0.02, "dd_halve": 0.15, "dd_halt": 0.25,
                    "sector_map": SECTOR, "max_per_sector": 1}),
]

rows = []


def flush():
    text = "\n".join(rows)
    open("output/position_study.txt", "w", encoding="utf-8").write(text + "\n")
    print(text, flush=True)


for label, start, end in PERIODS:
    daily = load(start, end)
    if not daily:
        rows.append(f"{label}: 无数据")
        continue
    bench = equal_weight_benchmark(daily)
    b = float(bench.get("total_return", 0.0)) if bench else 0.0
    sig = scan_entries(daily, top_k=3, gap_range=(0.03, 0.05), state_gate=False,
                       market_filter=False)
    price = {c: daily[c] for c in set(sig["code"]) if c in daily}
    rows.append(f"[{label}] 股票 {len(daily)} | 信号 {len(sig)} | 基准 {b:+.2%}")
    flush()
    for name, kw in VARIANTS:
        res = BacktestEngine(CFG).run(
            price_data=price, signals=sig, daily_cycle=None,
            max_hold_days=5, stop_loss_pct=0.08, take_profit_pct=0.50,
            block_limit_up_buy=True, cap_series=CAP, **kw,
        )
        m = res.metrics
        calmar = m["annual_return"] / abs(m["max_drawdown"]) if m["max_drawdown"] else 0.0
        rows.append(
            f"  {name:16s} | 交易 {int(m['n_trades']):4d} | 收益 {m['total_return']:+7.2%} | "
            f"回撤 {m['max_drawdown']:7.2%} | Calmar {calmar:5.2f} | Sharpe {m['sharpe']:+.2f} | "
            f"胜率 {m['win_rate']:.2%} | PF {m['profit_factor']:.2f} | 超额 {m['total_return'] - b:+.2%}"
        )
        flush()
    rows.append("")
    flush()

flush()
