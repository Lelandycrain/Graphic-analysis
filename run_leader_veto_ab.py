"""F5 否决层 A/B：entry 信号（弱转强 3-5%）叠加 leader_veto 前后对比。

用法: py run_leader_veto_ab.py 600
输出: output/leader_veto_ab.txt
"""
import copy
import os
import sys

import pandas as pd

from src.backtest.engine import BacktestEngine
from src.backtest.replay import equal_weight_benchmark
from src.config import CONFIG
from src.research.overlay import build_ths_cap
from src.strategy.entry_scan import scan_entries

N = int(sys.argv[1]) if len(sys.argv) > 1 else 600
PERIODS = [("IS 2024-2026", "2024-01-01", "2026-11-06"),
           ("OOS 2022-2023", "2022-01-01", "2023-12-31")]
MANIFEST = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
STEP = len(MANIFEST) / N
CODES = [MANIFEST[int(i * STEP)] for i in range(N)]
NEW = "data/cache/bulk/{c}_20240101_20261106.pkl"
OLD = "data/cache/bulk_hist/{c}.pkl"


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

rows = []
for label, start, end in PERIODS:
    daily = load(start, end)
    if not daily:
        rows.append(f"{label}: 无数据")
        continue
    bench = equal_weight_benchmark(daily)
    b = float(bench.get("total_return", 0.0)) if bench else 0.0
    rows.append(f"[{label}] 股票 {len(daily)} | 基准 {b:+.2%}")
    for veto in (False, True):
        sig = scan_entries(daily, top_k=3, gap_range=(0.03, 0.05), state_gate=False,
                           market_filter=False, leader_veto=veto)
        if sig.empty:
            rows.append(f"  veto={veto}: 无信号")
            continue
        price = {c: daily[c] for c in set(sig["code"]) if c in daily}
        res = BacktestEngine(CFG).run(
            price_data=price, signals=sig, daily_cycle=None,
            max_hold_days=5, stop_loss_pct=0.08, take_profit_pct=0.50,
            block_limit_up_buy=True, cap_series=CAP,
        )
        m = res.metrics
        rows.append(
            f"  veto={str(veto):5s} | 信号 {len(sig):4d} | 交易 {int(m['n_trades']):4d} | "
            f"收益 {m['total_return']:+7.2%} | 回撤 {m['max_drawdown']:7.2%} | "
            f"Sharpe {m['sharpe']:+.2f} | 胜率 {m['win_rate']:.2%} | "
            f"PF {m['profit_factor']:.2f} | 超额 {m['total_return'] - b:+.2%}"
        )
    rows.append("")

out = "\n".join(rows)
open("output/leader_veto_ab.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
