"""F2 实测：四型买点（日线代理）的 T+1/T+3 收益，以及和情绪状态（992）的交互。

输入：data/cache/bulk（300 只等距样本）、output/ths_hist.csv
输出：output/entry_types_summary.txt
"""
import numpy as np
import pandas as pd

from src.data.bulk import BulkDownloader
from src.data.cleaner import standardize_daily
from src.factors.technical import add_indicators
from src.utils import get_limit_pct

N = 300
START, END = "20240101", "20261106"
COST = 0.003  # 往返 0.30%

manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / N
codes = [manifest[int(i * step)] for i in range(N)]
bd = BulkDownloader(start_date=START, end_date=END, max_workers=1)
daily = {c: bd.load_cached(c) for c in codes}
daily = {c: d for c, d in daily.items() if d is not None and not d.empty}

ths = pd.read_csv("output/ths_hist.csv", parse_dates=["date"])[["date", "883992"]]

frames, base_fwd = [], []
for code, raw in daily.items():
    d = add_indicators(standardize_daily(raw))
    if d is None or len(d) < 40:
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

    fwd1 = d["close"].shift(-1) / d["close"] - 1 - COST
    fwd3 = d["close"].shift(-3) / d["close"] - 1 - COST
    liquid = d["amount"] >= 1e8
    base_fwd.append(fwd3[liquid].dropna())

    gap = d["open"] / d["close"].shift(1) - 1.0
    cpos = (d["close"] - d["low"]) / (d["high"] - d["low"]).replace(0, np.nan)
    sub = pd.DataFrame({"date": d["date"], "type": typ, "fwd1": fwd1, "fwd3": fwd3,
                        "gap": gap, "cpos": cpos})
    sub = sub[sub["type"].notna() & sub["fwd3"].notna() & liquid]
    frames.append(sub)

long = pd.concat(frames, ignore_index=True)
base = pd.concat(base_fwd, ignore_index=True)

long = long.merge(ths, on="date", how="left")
long["state"] = pd.cut(long["883992"], [-9, -0.77, 1.35, 9],
                       labels=["冷(<P20)", "中", "热(>P60)"])

summ = (long.groupby("type")
        .agg(n=("fwd3", "size"), fwd1=("fwd1", "mean"),
             fwd3=("fwd3", "mean"), median3=("fwd3", "median"),
             win=("fwd3", lambda v: (v > 0).mean()))
        .sort_values("fwd3", ascending=False))
by_state = (long.groupby(["type", "state"], observed=True)
            .agg(n=("fwd3", "size"), fwd3=("fwd3", "mean"),
                 win=("fwd3", lambda v: (v > 0).mean())))

lines = [
    f"样本: {len(daily)} 只 | {START}~{END} | 成本 {COST:.1%} | 流动性成交额≥1亿",
    f"基线（全部可成交日 T+3）: n={len(base)}, 均值={base.mean():+.3%}, 胜率={(base > 0).mean():.1%}",
    "",
    "=== 四型买点（T+1 / T+3，已扣成本）===",
    summ.round(4).to_string(),
    "",
    "注：打板按收盘价不可成交（F8），仅供对照；可执行的是后三型。",
    "",
    "=== 按情绪状态（992：冷/中/热）===",
    by_state.round(4).to_string(),
]

# 弱转强：竞价高开幅度（gap）与收盘位置（分时承接代理）
weak = long[long["type"] == "弱转强"].copy()
if not weak.empty:
    weak["gap_b"] = pd.cut(weak["gap"], [0.015, 0.03, 0.05, 1.0],
                           labels=["高开1.5-3%", "3-5%", ">5%"])
    weak["cpos_b"] = pd.cut(weak["cpos"], [-0.01, 0.5, 0.8, 1.01],
                            labels=["收盘<0.5", "0.5-0.8", ">0.8"])
    lines += [
        "",
        "=== 弱转强：按竞价高开幅度（T+3）===",
        weak.groupby("gap_b", observed=True)["fwd3"].agg(
            n="size", mean="mean", win=lambda v: (v > 0).mean()).round(4).to_string(),
        "",
        "=== 弱转强：按收盘位置（分时承接代理，T+3）===",
        weak.groupby("cpos_b", observed=True)["fwd3"].agg(
            n="size", mean="mean", win=lambda v: (v > 0).mean()).round(4).to_string(),
    ]

out = "\n".join(lines)
open("output/entry_types_summary.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
