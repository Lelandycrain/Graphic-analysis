"""F2 regime 条件化：用 992/404 的 regime 开关决定"切片何时启用"。

检验：
  1) 两个时期（2022-2023 OOS、2024-2026 IS）× 4 种开关（none/g1/g2/g3）
  2) 最佳开关的逐年表现（2022..2026）

输出：output/entry_regime.csv / .txt
"""
import copy
import os

import pandas as pd

from src.backtest.engine import BacktestEngine
from src.backtest.replay import equal_weight_benchmark
from src.config import CONFIG
from src.data.cleaner import standardize_daily
from src.factors.ths_proxy import regime_flags
from src.research.overlay import build_ths_cap
from src.strategy.entry_scan import scan_entries

N = 300
manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / N
CODES = [manifest[int(i * step)] for i in range(N)]

THS = pd.read_csv("output/ths_hist.csv")
GATES = regime_flags(THS).set_index("date")
CAP = build_ths_cap(THS, mode="blend")

CFG = copy.deepcopy(CONFIG)
CFG["position"]["max_positions"] = 2


def load(start, end):
    out = {}
    for code in CODES:
        for p in (f"data/cache/bulk/{code}_20240101_20261106.pkl",
                  f"data/cache/bulk_hist/{code}.pkl"):
            if not os.path.exists(p):
                continue
            try:
                d = standardize_daily(pd.read_pickle(p))
            except Exception:  # noqa: BLE001
                continue
            d = d[(d["date"] >= start) & (d["date"] <= end)]
            if len(d) >= 40:
                out[code] = d.reset_index(drop=True)
                break
    return out


def prep(start, end):
    daily = load(start, end)
    sig = scan_entries(daily, top_k=3, gap_range=(0.03, 0.05),
                       state_gate=False, market_filter=False)
    bench = equal_weight_benchmark(daily)
    return daily, sig, float(bench.get("total_return", 0.0)) if bench else 0.0


def run(daily, sig, bench_ret, gate):
    s = sig
    if gate != "none":
        s = s[s["date"].map(GATES[gate]).fillna(False)]
    res = BacktestEngine(CFG).run(
        price_data=daily, signals=s, daily_cycle=None,
        max_hold_days=5, stop_loss_pct=0.08, take_profit_pct=0.50,
        block_limit_up_buy=True, cap_series=CAP,
    )
    m = res.metrics
    return {"n_sig": len(s), "trades": m["n_trades"], "ret": m["total_return"],
            "dd": m["max_drawdown"], "sharpe": m["sharpe"], "pf": m["profit_factor"],
            "bench": bench_ret, "excess": m["total_return"] - bench_ret}


rows = []
periods = [("OOS", "2022-01-01", "2023-12-31"), ("IS", "2024-01-01", "2026-11-06")]
prepped = {name: prep(s, e) for name, s, e in periods}
for name, s, e in periods:
    daily, sig, bench = prepped[name]
    for g in ("none", "g1", "g2", "g3"):
        r = run(daily, sig, bench, g)
        rows.append({"period": name, "gate": g, **r})
        print(f"{name} gate={g:<4} -> {r['ret']:+.2%} | DD {r['dd']:.2%} | "
              f"PF {r['pf']:.2f} | 超额 {r['excess']:+.2%} | 交易 {int(r['trades'])}", flush=True)

df = pd.DataFrame(rows)
df.to_csv("output/entry_regime.csv", index=False, encoding="utf-8-sig")

# 选 gate：两个时期超额均值最高，且 OOS 超额 > -3%
score = df.groupby("gate")["excess"].mean()
oos = df[df["period"] == "OOS"].set_index("gate")["excess"]
cand = [g for g in score.index if oos.get(g, -9) > -0.03]
best = max(cand, key=lambda g: score[g]) if cand else "none"

yearly = []
for y in range(2022, 2027):
    s = f"{y}-01-01"
    e = min(f"{y}-12-31", "2026-11-06")
    daily, sig, bench = prep(s, e)
    r = run(daily, sig, bench, best)
    yearly.append({"year": y, "gate": best, **r})
ydf = pd.DataFrame(yearly)
ydf.to_csv("output/entry_regime_yearly.csv", index=False, encoding="utf-8-sig")

txt = ["=== 时期 × 开关 ===", df.round(4).to_string(index=False),
       f"\n最佳开关: {best}", "\n=== 逐年 ===", ydf.round(4).to_string(index=False)]
out = "\n".join(txt)
open("output/entry_regime.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
