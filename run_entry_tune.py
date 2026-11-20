"""F2 重构版调参：固定信号集（弱转强 + 高开3-5%），只扫仓位/出场。

目的：
  1) 降回撤：THS 仓位档位、最大持仓数；
  2) 提 PF：止盈 20/30/50%、止损 5/8%、持有 5/8 天、时间止损。

输出：output/entry_tune.csv / .txt
"""
import copy

import pandas as pd

from src.backtest.engine import BacktestEngine
from src.backtest.replay import (
    _prepare_replay,
    equal_weight_benchmark,
)
from src.config import CONFIG
from src.data.bulk import BulkDownloader
from src.research.overlay import build_ths_cap
from src.strategy.entry_scan import state_from_992

N = 300
START, END = "20240101", "20261106"

manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / N
codes = [manifest[int(i * step)] for i in range(N)]
bd = BulkDownloader(start_date=START, end_date=END, max_workers=1)
daily = {c: bd.load_cached(c) for c in codes}
daily = {c: d for c, d in daily.items() if d is not None and not d.empty}
print(f"加载 {len(daily)} 只", flush=True)

ths = pd.read_csv("output/ths_hist.csv")
cap_blend = build_ths_cap(ths, mode="blend")
cap_q = build_ths_cap(ths, mode="q_hyst")
state = state_from_992(ths)

prep = _prepare_replay(
    daily, CONFIG, top_k=3, min_board=1, cycle_mode="temperature",
    signal_mode="entry", state_by_date=state,
    entry_gap=(0.03, 0.05), state_gate=False,
)
signals = prep["signals"]
cycle = prep["cycle_frame"]
bench = equal_weight_benchmark(daily)
bench_ret = float(bench.get("total_return", 0.0)) if bench else 0.0
print(f"信号 {len(signals)} | 基准 {bench_ret:+.2%}", flush=True)

grid = [
    {"name": "mp2 TP20 stop8", "hold": 5, "tp": 0.20, "stop": 0.08, "cap": cap_blend, "max_pos": 2},
    {"name": "mp2 TP30 stop8", "hold": 5, "tp": 0.30, "stop": 0.08, "cap": cap_blend, "max_pos": 2},
    {"name": "mp2 TP50 stop8", "hold": 5, "tp": 0.50, "stop": 0.08, "cap": cap_blend, "max_pos": 2},
]

rows = []
for g in grid:
    cfg = copy.deepcopy(CONFIG)
    if g.get("max_pos"):
        cfg["position"]["max_positions"] = int(g["max_pos"])
    res = BacktestEngine(cfg).run(
        price_data=daily, signals=signals, daily_cycle=cycle,
        max_hold_days=g["hold"], stop_loss_pct=g["stop"], take_profit_pct=g["tp"],
        time_stop_days=g.get("time_stop", 0),
        block_limit_up_buy=True, cap_series=g["cap"],
    )
    m = res.metrics
    rows.append({
        "name": g["name"], "hold": g["hold"], "tp": g["tp"], "stop": g["stop"],
        "max_pos": g.get("max_pos", CONFIG["position"]["max_positions"]),
        "time_stop": g.get("time_stop", 0),
        "total_return": m["total_return"], "annual_return": m["annual_return"],
        "max_drawdown": m["max_drawdown"], "sharpe": m["sharpe"],
        "win_rate": m["win_rate"], "profit_factor": m["profit_factor"],
        "n_trades": m["n_trades"], "avg_hold_days": m["avg_hold_days"],
        "excess": round(m["total_return"] - bench_ret, 4),
    })
    print(f"  {g['name']:<18} -> {m['total_return']:+.2%} | DD {m['max_drawdown']:.2%} "
          f"| PF {m['profit_factor']:.2f} | T {int(m['n_trades'])}", flush=True)

df = pd.DataFrame(rows)
df.to_csv("output/entry_tune.csv", index=False, encoding="utf-8-sig")
txt = df.to_string(index=False)
open("output/entry_tune.txt", "w", encoding="utf-8").write(txt + "\n")
try:
    print(txt)
except UnicodeEncodeError:
    pass
