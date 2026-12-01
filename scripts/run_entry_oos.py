"""F2 样本外验证：2022-2023（与 in-sample 的 2024-2026 不重叠）。

数据：data/cache/bulk_hist/{code}.pkl（2019-2023）
状态：output/ths_hist.csv 的 883992（2022-03 起）
输出：output/entry_types_oos.txt
"""
import sys

import numpy as np
import pandas as pd

from src.data.cleaner import standardize_daily
from src.factors.technical import add_indicators
from src.utils import get_limit_pct

N = 300
START = sys.argv[1] if len(sys.argv) > 1 else "2022-01-01"
END = sys.argv[2] if len(sys.argv) > 2 else "2023-12-31"
COST = 0.003

manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / N
codes = [manifest[int(i * step)] for i in range(N)]

ths = pd.read_csv("output/ths_hist.csv", parse_dates=["date"])[["date", "883992"]]

frames, base = [], []
for code in codes:
    try:
        raw = pd.read_pickle(f"data/cache/bulk_hist/{code}.pkl")
    except Exception:  # noqa: BLE001
        continue
    d = add_indicators(standardize_daily(raw))
    d = d[(d["date"] >= START) & (d["date"] <= END)].reset_index(drop=True)
    if len(d) < 40:
        continue
    lim = get_limit_pct(code) * 100.0
    pct = d["pct_chg"] / 100.0
    vr = d["volume_ratio"]
    is_lu = (d["pct_chg"] >= lim - 0.5) & (d["close"] >= d["high"] - 0.005)
    yizi = is_lu & ((d["high"] - d["low"]).abs() < 1e-9)

    typ = pd.Series(None, index=d.index, dtype=object)
    typ[(pct >= 0.03) & (pct <= 0.07) & (vr >= 1.5) & (d["close"] > d["ma5"])] = "半路"
    typ[(d["low"] <= d["ma5"] * 1.01) & (d["close"] >= d["ma5"] * 0.99)
        & (d["close"] > d["ma20"]) & (vr < 0.9)] = "低吸"
    typ[(d["open"] >= d["close"].shift(1) * 1.015) & (d["close"] > d["open"]) & (pct > 0.02)] = "弱转强"
    typ[is_lu & ~yizi] = "打板"

    out = pd.DataFrame({"date": d["date"], "type": typ})
    for h in (1, 3, 5, 10):
        out[f"fwd{h}"] = d["close"].shift(-h) / d["close"] - 1 - COST
    gap = d["open"] / d["close"].shift(1) - 1.0
    cpos = (d["close"] - d["low"]) / (d["high"] - d["low"]).replace(0, np.nan)
    out["gap"], out["cpos"] = gap, cpos
    liquid = d["amount"] >= 1e8
    out = out[out["type"].notna() & out["fwd3"].notna() & liquid]
    frames.append(out)
    base.append(out["fwd3"])

long = pd.concat(frames, ignore_index=True)
base = pd.concat(base, ignore_index=True)
long = long.merge(ths, on="date", how="left")
long["state"] = pd.cut(long["883992"], [-9, -0.77, 1.35, 9],
                       labels=["冷", "中", "热"])

agg = {f"fwd{h}": (f"fwd{h}", "mean") for h in (1, 3, 5, 10)}
summ = (long.groupby("type").agg(n=("fwd3", "size"), **agg,
                                 win=("fwd3", lambda v: (v > 0).mean()))
        .sort_values("fwd3", ascending=False))
by_state = (long.groupby(["type", "state"], observed=True)
            .agg(n=("fwd3", "size"), fwd3=("fwd3", "mean"),
                 win=("fwd3", lambda v: (v > 0).mean())))

weak = long[long["type"] == "弱转强"].copy()
weak["gap_b"] = pd.cut(weak["gap"], [0.015, 0.03, 0.05, 1.0],
                       labels=["1.5-3%", "3-5%", ">5%"])
weak["cpos_b"] = pd.cut(weak["cpos"], [-0.01, 0.5, 0.8, 1.01],
                        labels=["<0.5", "0.5-0.8", ">0.8"])
gap_tab = weak.groupby("gap_b", observed=True).agg(
    n=("fwd3", "size"), fwd3=("fwd3", "mean"), fwd5=("fwd5", "mean"),
    fwd10=("fwd10", "mean"), win=("fwd3", lambda v: (v > 0).mean()))
cpos_tab = weak.groupby("cpos_b", observed=True).agg(
    n=("fwd3", "size"), fwd3=("fwd3", "mean"), fwd5=("fwd5", "mean"),
    fwd10=("fwd10", "mean"), win=("fwd3", lambda v: (v > 0).mean()))

# 最佳切片：热 + 高开 3-5% + 收盘<0.5，看更长持有
best = weak[(weak["state"] == "热") & (weak["gap"].between(0.03, 0.05))
            & (weak["cpos"] < 0.5)]
lines = [
    f"样本外: {START}~{END} | {len(codes)} 只抽样 | 成本 {COST:.1%}",
    f"基线 T+3: n={len(base)}, 均值={base.mean():+.3%}, 胜率={(base > 0).mean():.1%}",
    "",
    "=== 四型（T+1/3/5/10，已扣成本）===",
    summ.round(4).to_string(),
    "",
    "=== 四型 × 状态（T+3）===",
    by_state.round(4).to_string(),
    "",
    "=== 弱转强 × 高开幅度（T+3/5/10）===",
    gap_tab.round(4).to_string(),
    "",
    "=== 弱转强 × 收盘位置（T+3/5/10）===",
    cpos_tab.round(4).to_string(),
    "",
    f"=== 最佳切片（热 + 高开3-5% + 收盘<0.5）: n={len(best)} ===",
    best[["fwd1", "fwd3", "fwd5", "fwd10"]].mean().round(4).to_string(),
]
out = "\n".join(lines)
out_path = f"output/entry_types_oos_{START}_{END}.txt"
open(out_path, "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
