"""F5 实测：涨停池内的"地位/辨识度/卡位"代理 → 未来 3 日收益。

代理：
    地位   board（连板高度）
    辨识度 lu20（近20日涨停次数）
    卡位   sec_rank（板块内连板排名）、gap_to_top（与最高板的身位差）
    位置   ret20（20日涨幅）
输出：output/leader_study.txt
"""
import json
import os
import sys

import numpy as np
import pandas as pd

from src.data.cleaner import standardize_daily
from src.utils import get_limit_pct

N = int(sys.argv[1]) if len(sys.argv) > 1 else 600
START = sys.argv[2] if len(sys.argv) > 2 else "2024-01-01"
END = sys.argv[3] if len(sys.argv) > 3 else "2026-11-06"
COST = 0.003

manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / N
codes = [manifest[int(i * step)] for i in range(N)]
ind = json.load(open("data/cache/code_industry.json", encoding="utf-8"))

frames = []
for code in codes:
    meta = ind.get(code)
    if not meta or len(meta) < 3:
        continue
    sector = meta[2]
    path = f"data/cache/bulk/{code}_20240101_20261106.pkl"
    if not os.path.exists(path):
        continue
    try:
        d = standardize_daily(pd.read_pickle(path))
    except Exception:  # noqa: BLE001
        continue
    d = d[(d["date"] >= START) & (d["date"] <= END)].reset_index(drop=True)
    if len(d) < 60:
        continue
    lim = get_limit_pct(code) * 100.0
    is_lu = (d["pct_chg"] >= lim - 0.5) & (d["close"] >= d["high"] - 0.005)
    lu = is_lu.astype(int)
    board = lu.groupby((lu == 0).cumsum()).cumsum()
    lu20 = lu.rolling(20).sum()
    ret20 = d["close"] / d["close"].shift(20) - 1.0
    fwd3 = (d["close"].shift(-3) / d["close"] - 1.0 - COST).replace([np.inf, -np.inf], np.nan)
    sub = pd.DataFrame({
        "date": d["date"], "code": code, "sector": sector,
        "board": board, "lu20": lu20, "ret20": ret20,
        "amount": d["amount"], "fwd3": fwd3,
        "is_lu": is_lu,
    })
    sub = sub[sub["is_lu"] & sub["fwd3"].notna() & (sub["amount"] >= 1e8)]
    if not sub.empty:
        frames.append(sub)

long = pd.concat(frames, ignore_index=True)
long["date"] = pd.to_datetime(long["date"])

long["max_board"] = long.groupby("date")["board"].transform("max")
long["gap_to_top"] = long["max_board"] - long["board"]
long["sec_rank"] = long.groupby(["date", "sector"])["board"].rank(ascending=False, method="min")
long["_cnt"] = long.groupby(["date", "sector"])["code"].transform("count")
long = long[long["_cnt"] >= 3]

long["lu_q"] = long.groupby("date")["lu20"].transform(
    lambda s: np.ceil(s.rank(pct=True) * 5).clip(1, 5))
long["pos_q"] = long.groupby("date")["ret20"].transform(
    lambda s: np.ceil(s.rank(pct=True) * 5).clip(1, 5))


def grp_stats(col, labels=None):
    g = long.groupby(col)["fwd3"].agg(n="size", mean="mean",
                                      win=lambda v: (v > 0).mean(),
                                      med="median")
    return g.round(4)


def ic(factor):
    s = long[["date", factor, "fwd3"]].dropna()
    r = s.groupby("date")[[factor, "fwd3"]].rank()
    s = s.assign(rf=r[factor].to_numpy(), ry=r["fwd3"].to_numpy())
    g = s.groupby("date")
    s["df"] = s["rf"] - g["rf"].transform("mean")
    s["dy"] = s["ry"] - g["ry"].transform("mean")
    s["p"] = s["df"] * s["dy"]
    s["d2"] = s["df"] ** 2
    s["y2"] = s["dy"] ** 2
    agg = s.groupby("date").agg(p=("p", "sum"), d2=("d2", "sum"), y2=("y2", "sum"), n=("p", "size"))
    agg = agg[agg["n"] >= 6]
    out = agg["p"] / np.sqrt(agg["d2"] * agg["y2"])
    out = out.replace([np.inf, -np.inf], np.nan).dropna()
    return len(out), out.mean(), out.mean() / out.std(ddof=1) * np.sqrt(len(out)) if len(out) > 1 else np.nan


lines = [f"涨停池地位研究 | {START}~{END} | {N} 只 | 涨停样本 {len(long)} | 成本 {COST:.1%}",
         "", "=== 连板高度 ===", grp_stats("board").to_string(),
         "", "=== 近20日涨停次数（辨识度）===", grp_stats("lu20").to_string(),
         "", "=== 板块内连板排名（1=最高）===",
         grp_stats("sec_rank").head(5).to_string(),
         "", "=== 与最高板的身位差 ===", grp_stats("gap_to_top").head(5).to_string()]

for f in ("board", "lu20", "sec_rank", "gap_to_top", "ret20"):
    n, m, t = ic(f)
    lines.append(f"IC {f}: n_dates={n}, mean_ic={m:+.4f}, t={t:+.2f}")

# 地位 × 位置
lines += ["", "=== 连板高度 × 20日涨幅分位（fwd3）===",
          long.pivot_table(index="board", columns="pos_q", values="fwd3", aggfunc="mean").round(4).to_string()]

out = "\n".join(lines)
open("output/leader_study.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
