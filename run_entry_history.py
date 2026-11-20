"""F2 切片的全市场历史检验（2019-2026，事件级）。

数据：data/cache/bulk_hist/{code}.pkl（2019-2023）+ data/cache/bulk/{code}_2024...pkl（2024-2026）
输出：output/entry_history.txt

只做事件级（每只股票逐日判定买点 → T+1/3/5/10），不建全市场面板，内存友好。
"""
import os
import sys

import numpy as np
import pandas as pd

from src.data.cleaner import standardize_daily
from src.factors.technical import add_indicators
from src.utils import get_limit_pct

LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 0  # 0=全市场
COST = 0.003

manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
if 0 < LIMIT < len(manifest):
    step = len(manifest) / LIMIT
    codes = [manifest[int(i * step)] for i in range(LIMIT)]
else:
    codes = manifest

TYPE_YEAR = {}   # (type, year) -> [n, sum3, win3, sum5, sum10]
SLICE_YEAR = {}  # year -> [n, sum3, win3, sum5, sum10]  弱转强 + gap3-5
BASE_YEAR = {}   # year -> [n, sum3]


def _acc(store, key, fwd3, fwd5, fwd10):
    rec = store.setdefault(key, [0, 0.0, 0, 0.0, 0.0])
    rec[0] += 1
    rec[1] += float(fwd3)
    rec[2] += int(fwd3 > 0)
    rec[3] += float(fwd5)
    rec[4] += float(fwd10)


def load_full(code: str):
    frames = []
    for p in (f"data/cache/bulk_hist/{code}.pkl",
              f"data/cache/bulk/{code}_20240101_20261106.pkl"):
        if not os.path.exists(p):
            continue
        try:
            frames.append(standardize_daily(pd.read_pickle(p)))
        except Exception:  # noqa: BLE001
            continue
    if not frames:
        return None
    d = pd.concat(frames, ignore_index=True).drop_duplicates("date").sort_values("date")
    d = d[d["close"] > 0]
    return d.reset_index(drop=True)


n_ok = 0
for i, code in enumerate(codes, 1):
    d = load_full(code)
    if d is None or len(d) < 60:
        continue
    d = add_indicators(d)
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

    fwd = {h: (d["close"].shift(-h) / d["close"] - 1 - COST).replace([np.inf, -np.inf], np.nan)
           for h in (1, 3, 5, 10)}
    liquid = d["amount"] >= 1e8
    year = d["date"].dt.year
    gap = d["open"] / d["close"].shift(1) - 1.0

    valid_base = liquid & np.isfinite(fwd[3])
    base = fwd[3][valid_base]
    for y, v in base.groupby(year[valid_base]):
        rec = BASE_YEAR.setdefault(int(y), [0, 0.0])
        rec[0] += len(v)
        rec[1] += float(v.sum())

    mask = typ.notna() & np.isfinite(fwd[3]) & liquid
    if mask.any():
        sub_t, sub_y, sub_f = typ[mask], year[mask], fwd[3][mask]
        sub5, sub10 = fwd[5][mask], fwd[10][mask]
        for t, y, a, b, c in zip(sub_t, sub_y, sub_f, sub5, sub10):
            _acc(TYPE_YEAR, (t, int(y)), a, b, c)
        w = mask & (typ == "弱转强") & gap.between(0.03, 0.05)
        for y, a, b, c in zip(year[w], fwd[3][w], fwd[5][w], fwd[10][w]):
            _acc(SLICE_YEAR, int(y), a, b, c)
    n_ok += 1
    if i % 500 == 0:
        print(f"  {i}/{len(codes)} ok={n_ok}", flush=True)

rows = []
for (t, y), (n, s3, w3, s5, s10) in TYPE_YEAR.items():
    rows.append({"type": t, "year": y, "n": n, "fwd3": s3 / n, "win": w3 / n,
                 "fwd5": s5 / n, "fwd10": s10 / n,
                 "period": "2019-2021" if y <= 2021 else ("2022-2023" if y <= 2023 else "2024-2026")})
df = pd.DataFrame(rows)

per = (df.groupby(["period", "type"])
       .apply(lambda g: pd.Series({"n": g["n"].sum(),
                                   "fwd3": (g["fwd3"] * g["n"]).sum() / g["n"].sum(),
                                   "win": (g["win"] * g["n"]).sum() / g["n"].sum(),
                                   "fwd5": (g["fwd5"] * g["n"]).sum() / g["n"].sum()}),
              include_groups=False)
       .reset_index())

sl = pd.DataFrame([{"year": y, "n": v[0], "fwd3": v[1] / v[0], "win": v[2] / v[0],
                    "fwd5": v[3] / v[0], "fwd10": v[4] / v[0]} for y, v in SLICE_YEAR.items()]
                 ).sort_values("year")
ba = pd.DataFrame([{"year": y, "n": v[0], "fwd3": v[1] / v[0]} for y, v in BASE_YEAR.items()]
                 ).sort_values("year")

lines = [f"全市场历史检验 | 股票 {n_ok} 只 | 2019-2026 | 成本 {COST:.1%}",
         "\n=== 四型 × 时期 ===", per.round(4).to_string(index=False),
         "\n=== 基线（全部可成交日，T+3）===", ba.round(4).to_string(index=False),
         "\n=== 弱转强 + 高开3-5%：逐年 ===", sl.round(4).to_string(index=False)]
out = "\n".join(lines)
open("output/entry_history.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
