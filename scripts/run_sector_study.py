"""F4 实测：板块相对强度（RS）是否真的提供"弹性/接力"。

板块：code_industry.json 的行业层级（v[2]），等权合成板块指数。
样本：1200 只等距抽样，2024-2026。
输出：output/sector_study.txt
"""
import json
import os
import sys

import numpy as np
import pandas as pd

from src.data.cleaner import standardize_daily

N = int(sys.argv[1]) if len(sys.argv) > 1 else 1200
START = sys.argv[2] if len(sys.argv) > 2 else "2024-01-01"
END = sys.argv[3] if len(sys.argv) > 3 else "2026-11-06"
MIN_STOCKS = 5

manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / N
codes = [manifest[int(i * step)] for i in range(N)]
ind = json.load(open("data/cache/code_industry.json", encoding="utf-8"))

rows = []
for code in codes:
    meta = ind.get(code)
    if not meta or len(meta) < 3:
        continue
    sector = meta[2]
    for p in (f"data/cache/bulk/{code}_20240101_20261106.pkl",
              f"data/cache/bulk_hist/{code}.pkl"):
        if not os.path.exists(p):
            continue
        try:
            d = standardize_daily(pd.read_pickle(p))
        except Exception:  # noqa: BLE001
            continue
        d = d[(d["date"] >= START) & (d["date"] <= END)]
        if len(d) < 60:
            continue
        rows.append(d.assign(code=code, sector=sector))
        break

long = pd.concat(rows, ignore_index=True)
long["pct"] = pd.to_numeric(long["pct_chg"], errors="coerce") / 100.0
long = long.dropna(subset=["pct"])

grp = long.groupby(["date", "sector"])["pct"]
sret = grp.mean().unstack()
scnt = grp.size().unstack()
sret = sret.where(scnt >= MIN_STOCKS)
mkt = long.groupby("date")["pct"].mean()

snav = (1.0 + sret).cumprod()
mnav = (1.0 + mkt).cumprod()
rs5 = (snav / snav.shift(5) - 1.0).sub(mnav / mnav.shift(5) - 1.0, axis=0)
fwd3 = (snav.shift(-3) / snav - 1.0).sub(mnav.shift(-3) / mnav - 1.0, axis=0)

# 1) 日度横截面 IC：RS_5 预测板块未来 3 日超额
ics, quint = [], {i: [] for i in range(1, 6)}
for d in rs5.index[:-3]:
    x, y = rs5.loc[d], fwd3.loc[d]
    pair = pd.DataFrame({"x": x, "y": y}).dropna()
    if len(pair) >= 10:
        ics.append(pair["x"].rank().corr(pair["y"].rank()))
        q = np.ceil(pair["x"].rank(pct=True) * 5).clip(1, 5)
        for i in range(1, 6):
            v = pair.loc[q == i, "y"]
            if len(v):
                quint[i].append(float(v.mean()))
ic = pd.Series(ics).dropna()
qmeans = {f"Q{i}": round(float(np.mean(v)), 4) for i, v in quint.items() if v}

# 2) 持续性：RS 排名的自相关（t vs t-5）
persist = []
for i in range(5, len(rs5)):
    a, b = rs5.iloc[i - 5], rs5.iloc[i]
    pair = pd.DataFrame({"a": a, "b": b}).dropna()
    if len(pair) >= 10:
        persist.append(pair["a"].rank().corr(pair["b"].rank()))
persist = pd.Series(persist).dropna()

# 3) 个股层面：板块 RS 分组 → 个股未来 3 日超额
long2 = long.copy()
long2["close"] = pd.to_numeric(long2["close"], errors="coerce")
long2 = long2.sort_values(["code", "date"])
long2["fwd3_stock"] = long2.groupby("code")["close"].transform(
    lambda s: s.shift(-3) / s - 1.0) - 0.003
long2 = long2.merge(rs5.stack().rename("rs5").reset_index(),
                    on=["date", "sector"], how="left")
long2 = long2[long2["fwd3_stock"].notna() & long2["rs5"].notna() & (long2["amount"] >= 1e8)]
long2["rs_q"] = long2.groupby("date")["rs5"].transform(
    lambda s: np.ceil(s.rank(pct=True) * 5).clip(1, 5))
stock_q = long2.groupby(["date", "rs_q"])["fwd3_stock"].mean().groupby("rs_q").mean()

lines = [
    f"板块研究 | {START}~{END} | 股票 {long['code'].nunique()} | 板块 {sret.shape[1]} | 每板块≥{MIN_STOCKS}只",
    f"板块日收益样本: {int(scnt.where(scnt >= MIN_STOCKS).sum().sum())} 个(板块×日)",
    "",
    "=== 板块 RS_5 预测未来 3 日超额（日度横截面 IC）===",
    f"n_dates={len(ic)}, mean_ic={ic.mean():+.4f}, t={ic.mean()/ic.std(ddof=1)*np.sqrt(len(ic)):+.2f}, "
    f"IC>0={float((ic > 0).mean()):.1%}",
    "五分组未来 3 日超额: " + ", ".join(f"{k}={v:+.2%}" for k, v in qmeans.items()),
    "",
    "=== RS 排名持续性（t vs t−5）===",
    f"mean_rank_corr={persist.mean():+.3f}, n={len(persist)}",
    "",
    "=== 个股层面：按所属板块 RS 五分位（Q5=最强板块）===",
    stock_q.rename("mean_fwd3").round(4).to_string(),
]
out = "\n".join(lines)
open("output/sector_study.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
