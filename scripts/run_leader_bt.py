"""F5 龙头池策略回测：scan_leaders → 引擎（F3 出场 + F1/THS 仓位）。

用法: py run_leader_bt.py 1000 2024-01-01 2026-11-06
输出: output/leader_bt_<start>_<end>.txt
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
from src.strategy.entry_scan import scan_leaders

N = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
START = sys.argv[2] if len(sys.argv) > 2 else "2024-01-01"
END = sys.argv[3] if len(sys.argv) > 3 else "2026-11-06"

manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / N
codes = [manifest[int(i * step)] for i in range(N)]
ind = json.load(open("data/cache/code_industry.json", encoding="utf-8"))
sector_map = {c: (ind.get(c) or ["", "", "未知"])[2] for c in codes}

daily = {}
for code in codes:
    for p in (f"data/cache/bulk/{code}_20240101_20261106.pkl",
              f"data/cache/bulk_hist/{code}.pkl"):
        if not os.path.exists(p):
            continue
        try:
            d = pd.read_pickle(p)
        except Exception:  # noqa: BLE001
            continue
        d["date"] = pd.to_datetime(d["date"])
        d = d[(d["date"] >= START) & (d["date"] <= END)]
        if len(d) >= 60:
            daily[code] = d.reset_index(drop=True)
            break
print(f"加载 {len(daily)} 只 ({START}~{END})", flush=True)

sig = scan_leaders(daily, sector_map=sector_map, top_k=3, min_score=40.0)
print(f"信号 {len(sig)} | 涉及股票 {sig['code'].nunique()}", flush=True)
if sig.empty:
    raise SystemExit("无信号")

traded = set(sig["code"])
price_data = {c: daily[c] for c in traded if c in daily}
ths = pd.read_csv("output/ths_hist.csv")
cap = build_ths_cap(ths, mode="blend")
cfg = copy.deepcopy(CONFIG)
cfg["position"]["max_positions"] = 2

res = BacktestEngine(cfg).run(
    price_data=price_data, signals=sig, daily_cycle=None,
    max_hold_days=5, stop_loss_pct=0.08, take_profit_pct=0.50,
    block_limit_up_buy=True, cap_series=cap,
)
m = res.metrics
bench = equal_weight_benchmark(daily)
b = float(bench.get("total_return", 0.0)) if bench else 0.0

lines = [
    f"F5 龙头池回测 | {START}~{END} | 股票 {len(daily)} | 信号 {len(sig)} | 交易 {int(m['n_trades'])}",
    f"总收益 {m['total_return']:+.2%} | 年化 {m['annual_return']:+.2%} | 回撤 {m['max_drawdown']:.2%}",
    f"Sharpe {m['sharpe']:.2f} | 胜率 {m['win_rate']:.2%} | PF {m['profit_factor']:.2f} | 均持 {m['avg_hold_days']:.2f}",
    f"基准(同池等权) {b:+.2%} | 超额 {m['total_return'] - b:+.2%}",
]
out = "\n".join(lines)
path = f"output/leader_bt_{START}_{END}.txt"
open(path, "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
