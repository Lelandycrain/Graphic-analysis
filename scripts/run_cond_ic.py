"""F2 条件 IC：在涨停池 / 触板池 / 弱转强池内部检验因子。

与全市场无条件 IC 的区别：只统计"候选池"内的横截面，回答"池内该选谁"。
输出：output/cond_ic_<start>_<end>.txt
"""
import os
import sys

import numpy as np
import pandas as pd

from src.data.cleaner import standardize_daily
from src.factors.technical import add_indicators
from src.utils import get_limit_pct

START = sys.argv[1] if len(sys.argv) > 1 else "2024-01-01"
END = sys.argv[2] if len(sys.argv) > 2 else "2026-11-06"
N = int(sys.argv[3]) if len(sys.argv) > 3 else 300
COST = 0.003

manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / N
codes = [manifest[int(i * step)] for i in range(N)]

FACTORS = ["ret_5d", "ret_20d", "turnover_5d", "amount_log",
           "vol_ratio", "amplitude_20d", "ma_spread", "dist_high60"]


def load(start, end):
    out = {}
    for code in codes:
        for p in (f"data/cache/bulk/{code}_20240101_20261106.pkl",
                  f"data/cache/bulk_hist/{code}.pkl"):
            if not os.path.exists(p):
                continue
            try:
                d = standardize_daily(pd.read_pickle(p))
            except Exception:  # noqa: BLE001
                continue
            d = d[(d["date"] >= start) & (d["date"] <= end)]
            if len(d) >= 60:
                out[code] = d.reset_index(drop=True)
                break
    return out


frames = []
for code, raw in load(START, END).items():
    d = add_indicators(standardize_daily(raw))
    lim = get_limit_pct(code) * 100.0
    close = d["close"]
    pct = d["pct_chg"] / 100.0
    prev = close.shift(1)
    gap = d["open"] / prev - 1.0

    is_lu = (d["pct_chg"] >= lim - 0.5) & (d["close"] >= d["high"] - 0.005)
    touched = d["high"] >= (prev * (1 + lim / 100.0)).round(2) - 0.005
    weak = (gap >= 0.015) & (d["close"] > d["open"]) & (pct > 0.02)
    liquid = d["amount"] >= 1e8

    f = pd.DataFrame({
        "date": d["date"], "code": code,
        "pool_lu": is_lu, "pool_touch": touched | is_lu, "pool_weak": weak,
        "ret_5d": close / close.shift(5) - 1.0,
        "ret_20d": close / close.shift(20) - 1.0,
        "turnover_5d": d["turnover"].rolling(5).mean(),
        "amount_log": np.log1p(d["amount"]),
        "vol_ratio": d["volume_ratio"],
        "amplitude_20d": (d["high"] - d["low"]).rolling(20).mean() / close,
        "ma_spread": close.rolling(5).mean() / close.rolling(20).mean() - 1.0,
        "dist_high60": close / d["high"].rolling(60, min_periods=30).max() - 1.0,
        "fwd1": (close.shift(-1) / close - 1 - COST).replace([np.inf, -np.inf], np.nan),
        "fwd3": (close.shift(-3) / close - 1 - COST).replace([np.inf, -np.inf], np.nan),
        "fwd5": (close.shift(-5) / close - 1 - COST).replace([np.inf, -np.inf], np.nan),
    })
    f = f[(f["pool_lu"] | f["pool_touch"] | f["pool_weak"]) & liquid & np.isfinite(f["fwd3"])]
    if not f.empty:
        frames.append(f)

if not frames:
    raise SystemExit("no data")
long = pd.concat(frames, ignore_index=True)
long["date"] = pd.to_datetime(long["date"])


def ic_series(sub: pd.DataFrame, factor: str, min_n: int = 6) -> pd.Series:
    """向量化日度 Rank IC（不依赖 scipy，口径同 factor_ic.rank_ic_series）。"""
    s = sub[["date", factor, "fwd3"]].dropna()
    if s.empty:
        return pd.Series(dtype=float)
    ranked = s.groupby("date")[[factor, "fwd3"]].rank()
    s = s.assign(rf=ranked[factor].to_numpy(), ry=ranked["fwd3"].to_numpy())
    g = s.groupby("date")
    s["df"] = s["rf"] - g["rf"].transform("mean")
    s["dy"] = s["ry"] - g["ry"].transform("mean")
    s["prod"] = s["df"] * s["dy"]
    s["df2"] = s["df"] ** 2
    s["dy2"] = s["dy"] ** 2
    agg = s.groupby("date").agg(prod=("prod", "sum"), df2=("df2", "sum"),
                                dy2=("dy2", "sum"), n=("prod", "size"))
    agg = agg[agg["n"] >= min_n]
    ic = agg["prod"] / np.sqrt(agg["df2"] * agg["dy2"])
    return ic.replace([np.inf, -np.inf], np.nan).dropna()


def ic_table(pool: str, label: str) -> pd.DataFrame:
    sub = long[long[pool]]
    rows = []
    for f in FACTORS:
        ics = ic_series(sub, f)
        if len(ics) < 30:
            continue
        mean, std = float(ics.mean()), float(ics.std(ddof=1))
        rows.append({"pool": label, "factor": f, "n_dates": len(ics),
                     "mean_ic": round(mean, 4),
                     "t": round(mean / std * np.sqrt(len(ics)), 2) if std > 0 else None,
                     "pos_ratio": round(float((ics > 0).mean()), 3)})
    if not rows:
        return pd.DataFrame(columns=["pool", "factor", "n_dates", "mean_ic", "t", "pos_ratio"])
    return pd.DataFrame(rows).sort_values("mean_ic")


tables = [
    ic_table("pool_lu", "涨停池"),
    ic_table("pool_touch", "触板池"),
]

# 弱转强池：每日样本太少 → 先按日去均值，再做 pooled Spearman
weak = long[long["pool_weak"]].copy()
weak["resid3"] = weak["fwd3"] - weak.groupby("date")["fwd3"].transform("mean")
pooled = []
for f in FACTORS:
    s = weak[[f, "resid3"]].dropna()
    if len(s) >= 100:
        pooled.append({"pool": "弱转强池", "factor": f, "n": len(s),
                       "pooled_ic": round(float(s[f].rank().corr(s["resid3"].rank())), 4)})
pooled_df = pd.DataFrame(pooled).sort_values("pooled_ic") if pooled else pd.DataFrame()

# 涨停池分层（fwd3）：换手/成交额/20日涨幅
layers = []
lu = long[long["pool_lu"]].copy()
for f in ("turnover_5d", "amount_log", "ret_20d"):
    sub = lu[["date", f, "fwd3"]].dropna()
    if sub.empty:
        continue
    q = np.ceil(sub.groupby("date")[f].rank(pct=True) * 5).clip(1, 5)
    means = sub.assign(q=q).groupby("q")["fwd3"].mean()
    layers.append({"factor": f, **{f"Q{int(k)}": round(float(v), 4) for k, v in means.items()}})

lines = [f"条件 IC | {START}~{END} | {N} 只 | 成本 {COST:.1%}",
         f"池规模: 涨停 {len(lu)}, 触板 {len(long[long['pool_touch']])}, 弱转强 {len(weak)}",
         "\n=== 涨停池：日度 Rank IC（对 fwd3）===", tables[0].to_string(index=False),
         "\n=== 触板池：日度 Rank IC（对 fwd3）===", tables[1].to_string(index=False),
         "\n=== 弱转强池：pooled Rank IC（按日去均值）===",
         (pooled_df.to_string(index=False) if not pooled_df.empty else "样本不足"),
         "\n=== 涨停池五分组 fwd3（Q5=因子最高）===",
         pd.DataFrame(layers).to_string(index=False) if layers else "样本不足"]
out = "\n".join(lines)
path = f"output/cond_ic_{START}_{END}.txt"
open(path, "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
