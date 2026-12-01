"""X0 后续：**同源 walk-forward**（只用 2024-2026 文件，内部切分样本内/外）。

为什么这样做：本机 2019-2023 缓存充足但 2024-2026 只有少量；
若跨缓存做样本内/外，会混入两套不同的数据源。
**在同一份 2024-2026 数据内部切分**，才是干净的 walk-forward。

  IS  = 2024-01-01 ~ 2025-06-30
  OOS = 2025-07-01 ~ 2026-11-20
输出：output/walkforward_report.txt
"""
from __future__ import annotations

import os
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.factors.status import board_count_series  # noqa: E402
from src.utils import get_limit_pct  # noqa: E402

CACHE = ROOT / "data" / "cache" / "bulk_hist"
OUT = ROOT / "output" / "walkforward_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)
IS_END = pd.Timestamp("2025-06-30")
TAG = "20240101_20261120"

t0 = time.time()
files = sorted(f for f in os.listdir(CACHE) if f.endswith(f"_{TAG}.pkl"))
lines = ["=" * 90, f"X0 同源 Walk-forward（{len(files)} 只，2024-2026 内部切分）", "=" * 90]

recs = []
for fn in files:
    code = fn.split("_")[0]
    try:
        d = pd.read_pickle(CACHE / fn)
    except Exception:  # noqa: BLE001
        continue
    if d is None or len(d) < 80 or "pct_chg" not in d.columns:
        continue
    idx = pd.DatetimeIndex(pd.to_datetime(d["date"], errors="coerce"))
    pct = pd.Series(pd.to_numeric(d["pct_chg"], errors="coerce").to_numpy(), index=idx)
    cl = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idx)
    hi = pd.Series(pd.to_numeric(d["high"], errors="coerce").to_numpy(), index=idx)
    b = board_count_series(d, code)
    if b.empty:
        continue
    lim = get_limit_pct(code) * 100.0 - 0.5
    zt = np.flatnonzero((pct.to_numpy() >= lim) & (cl.to_numpy() >= hi.to_numpy() - 0.005))
    lo60 = cl.rolling(60, min_periods=20).min()
    hi60 = cl.rolling(60, min_periods=20).max()
    pos = (cl - lo60) / (hi60 - lo60).replace(0, np.nan)
    for i in zt:
        if i < 61 or i + 3 >= len(cl):
            continue
        path = cl.iloc[i + 1:i + 4].to_numpy()
        recs.append({"date": idx[i], "code": code, "board": float(b.iloc[i]),
                     "pos60": float(pos.iloc[i]) if pd.notna(pos.iloc[i]) else np.nan,
                     "r1": (cl.iloc[i + 1] / cl.iloc[i] - 1) * 100,
                     "r3": (cl.iloc[i + 3] / cl.iloc[i] - 1) * 100,
                     "mdd3": (float(path.min()) / cl.iloc[i] - 1) * 100 if len(path) else np.nan})
df = pd.DataFrame(recs)
lines.append(f"股票 {len(files)} 个，涨停样本 {len(df)} 个（耗时 {time.time()-t0:.0f}s）")
if df.empty:
    OUT.write_text("\n".join(lines), encoding="utf-8")
    sys.exit(0)

is_df = df[df["date"] <= IS_END]
oos = df[df["date"] > IS_END]
lines.append(f"样本内(2024-01~2025-06) n={len(is_df)} ｜ 样本外(2025-07~2026-11) n={len(oos)}")


def st(v):
    v = pd.Series(v).dropna().to_numpy(float)
    if len(v) < 15:
        return None
    q5 = np.percentile(v, 5)
    return {"n": len(v), "mean": v.mean(), "wr": (v > 0).mean(),
            "cvar5": v[v <= q5].mean(),
            "dt": None}


def leader_gap(sub):
    lead, follow = [], []
    for _, g in sub.groupby("date"):
        if len(g) < 2:
            continue
        mx = g["board"].max()
        lead.append(g.loc[g["board"] >= mx, "r1"].mean())
        follow.append(g.loc[g["board"] <= 1, "r1"].mean())
    a, b_ = pd.Series(lead).dropna(), pd.Series(follow).dropna()
    if len(a) < 8 or len(b_) < 8:
        return None
    return float(a.mean() - b_.mean())


def pos_gap(sub):
    h = sub.loc[sub["pos60"] >= 0.8, "r1"].dropna()
    l = sub.loc[sub["pos60"] < 0.5, "r1"].dropna()
    if len(h) < 15 or len(l) < 15:
        return None
    return float(h.mean() - l.mean())


def cvar_gain(sub):
    a, k = st(sub["r1"]), st(sub[sub["pos60"].fillna(0) < 0.8]["r1"])
    if not a or not k:
        return None
    return float(k["cvar5"] - a["cvar5"])


lines.append("\n### 四项核心结论的样本内外对比")
lines.append("  结论                        样本内      样本外      判定")
rows = []
a, b_ = st(is_df["r1"]), st(oos["r1"])
if a and b_:
    rows.append(("打板 T+1 期望", a["mean"], b_["mean"]))
for name, fn in (("龙头 − 跟风", leader_gap), ("高位 − 低位", pos_gap),
                 ("排雷 CVaR 改善", cvar_gain)):
    v1, v2 = fn(is_df), fn(oos)
    if v1 is not None and v2 is not None:
        rows.append((name, v1, v2))

for name, v1, v2 in rows:
    same = (v1 > 0) == (v2 > 0)
    verdict = "✅ 保持" if same else "❌ **翻转**"
    lines.append(f"  {name:<24s} {v1:+8.2f}%  {v2:+8.2f}%   {verdict}")

lines.append(f"\n### 样本外分档细节（n={len(oos)}）")
if b_:
    lines.append(f"  打板 T+1：均值 {b_['mean']:+.2f}%、胜率 {b_['wr']:.1%}、CVaR5% {b_['cvar5']:+.2f}%")
for name, fn in (("龙头 − 跟风", leader_gap), ("高位 − 低位", pos_gap),
                 ("排雷 CVaR 改善", cvar_gain)):
    v = fn(oos)
    if v is not None:
        lines.append(f"  {name}：{v:+.2f}%")

lines.append("\n### 判定规则")
lines.append("  样本外 n<150 → **只作方向参考**，不能升 ★★★")
lines.append("  样本外符号翻转 → 该结论降为 ★（只当倾向）")
lines.append(f"  当前样本外 n={len(oos)} → "
             + ("**有效对比**" if len(oos) >= 150 else "**样本偏小，仅参考**"))

lines.append(f"\n总耗时 {time.time()-t0:.0f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("WF_REPORT_READY", flush=True)
