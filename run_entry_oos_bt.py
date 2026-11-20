"""F2 最佳配置的样本外回测（2022-2023）。

配置：弱转强 + 高开3-5% + 无状态矩阵 + maxpos2 + hold5 + stop8% + TP50% + THS仓位
数据：data/cache/bulk_hist（2019-2023）
输出：output/entry_oos_bt.txt
"""
import copy
import sys

import pandas as pd

from src.backtest.engine import BacktestEngine
from src.backtest.replay import _prepare_replay, equal_weight_benchmark
from src.config import CONFIG
from src.research.overlay import build_ths_cap
from src.strategy.entry_scan import scan_entries, state_from_992

N = 300
START, END = "2022-01-01", "2023-12-31"
TP = float(sys.argv[1]) if len(sys.argv) > 1 else 0.50
STOP = float(sys.argv[2]) if len(sys.argv) > 2 else 0.08

manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / N
codes = [manifest[int(i * step)] for i in range(N)]

daily = {}
for code in codes:
    try:
        raw = pd.read_pickle(f"data/cache/bulk_hist/{code}.pkl")
    except Exception:  # noqa: BLE001
        continue
    if raw is None or raw.empty:
        continue
    d = raw.copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d[(d["date"] >= START) & (d["date"] <= END)]
    if len(d) >= 40:
        daily[code] = d.reset_index(drop=True)
print(f"加载 {len(daily)} 只 ({START}~{END})", flush=True)

ths = pd.read_csv("output/ths_hist.csv")
cap = build_ths_cap(ths, mode="blend")
state = state_from_992(ths)

cfg = copy.deepcopy(CONFIG)
cfg["position"]["max_positions"] = 2

signals = scan_entries(daily, state_by_date=state, top_k=3,
                       gap_range=(0.03, 0.05), state_gate=False,
                       market_filter=False)
bench = equal_weight_benchmark(daily)
bench_ret = float(bench.get("total_return", 0.0)) if bench else 0.0
print(f"信号 {len(signals)} | 基准 {bench_ret:+.2%}", flush=True)

res = BacktestEngine(cfg).run(
    price_data=daily, signals=signals, daily_cycle=None,
    max_hold_days=5, stop_loss_pct=STOP, take_profit_pct=TP,
    block_limit_up_buy=True, cap_series=cap,
)
m = res.metrics
lines = [
    f"样本外回测: {START}~{END} | {len(daily)} 只 | 成本内置于引擎",
    f"信号: {len(signals)}",
    "",
    f"总收益: {m['total_return']:+.2%}",
    f"年化:   {m['annual_return']:+.2%}",
    f"回撤:   {m['max_drawdown']:.2%}",
    f"Sharpe: {m['sharpe']:.3f}",
    f"胜率:   {m['win_rate']:.2%}",
    f"PF:     {m['profit_factor']:.2f}",
    f"交易:   {int(m['n_trades'])} | 均持 {m['avg_hold_days']:.2f} 天",
    f"基准:   {bench_ret:+.2%}",
    f"超额:   {m['total_return'] - bench_ret:+.2%}",
]
out = "\n".join(lines)
open("output/entry_oos_bt.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
