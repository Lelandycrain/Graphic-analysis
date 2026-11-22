"""C6 验证：涨停梯队内部的"地位溢价"（龙头 vs 跟风）。

三个问题：
  A) **连板数** → 次日/次 3 日收益：连板越高是否越强？
  B) **同日横截面**：当日**龙头（连板最高）** vs **跟风（首板）** → T+1/T+3 差
  C) 成交额排序：首板里"成交额前 20%" vs 其余（中军 vs 跟风）

口径：
  * 涨停阈值按板块（10/20/30%，容差 0.5%），连板 = 连续涨停天数
  * 事件日 = 涨停当日；收益从**次日收盘**起算（T+1 = close[D+1]/close[D]−1）
  * **按日 cluster**：同一天多只涨停股高度相关，先按日求均值再比较
输出：output/status_study_report.txt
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

N = int(sys.argv[1]) if len(sys.argv) > 1 else 200
OUT = ROOT / "output" / "status_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)
CACHE = ROOT / "data" / "cache" / "bulk_hist"

man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
if len(codes) > N:
    step = len(codes) / float(N)
    codes = [codes[int(i * step)] for i in range(N)]

listing = {}
for fn in os.listdir(CACHE):
    if fn.endswith(".pkl"):
        listing.setdefault(fn.split("_")[0].split(".")[0], []).append(fn)

t0 = time.time()
lines = ["=" * 88, f"C6 地位与辨识度 —— 涨停梯队内部的溢价归属（N={len(codes)}）", "=" * 88]

rows = []
n_ok = 0
for c in codes:
    fs = sorted(listing.get(c, []))
    if not fs:
        continue
    try:
        d = pd.read_pickle(CACHE / fs[-1])
    except Exception:  # noqa: BLE001
        continue
    if d is None or d.empty or "pct_chg" not in d.columns or "close" not in d.columns:
        continue
    b = board_count_series(d, c)
    if b.empty:
        continue
    idx = pd.DatetimeIndex(pd.to_datetime(d["date"]))
    close = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idx)
    amt = (pd.to_numeric(d["amount"], errors="coerce").to_numpy()
           if "amount" in d.columns else np.full(len(idx), np.nan))
    zt = b[b > 0]
    if zt.empty:
        continue
    for dt, bc in zt.items():
        pos = close.index.searchsorted(dt)
        if pos >= len(close) - 3:
            continue
        r1 = (close.iloc[pos + 1] / close.iloc[pos] - 1) * 100
        r3 = (close.iloc[pos + 3] / close.iloc[pos] - 1) * 100
        rows.append({"date": dt, "code": c, "board": float(bc),
                     "amount": amt[pos], "r1": r1, "r3": r3})
    n_ok += 1
lines.append(f"可用股票 {n_ok} 只，涨停事件 {len(rows)} 个（耗时 {time.time()-t0:.0f}s）")

ev = pd.DataFrame(rows)
if ev.empty:
    OUT.write_text("\n".join(lines + ["无事件"]), encoding="utf-8")
    print("STATUS_DONE", flush=True)
    sys.exit(0)


def welch(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 3 or len(b) < 3:
        return float("nan")
    den = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
    return float("nan") if den == 0 else (a.mean() - b.mean()) / den


# A) 连板数分档
lines.append("\n### A) 连板数 → 次日收益（逐事件 + 按日 cluster）")
ev["bk"] = pd.cut(ev["board"], [0, 1, 2, 3, 99], labels=["首板", "2板", "3板", "4板+"])
for b_, g in ev.groupby("bk", observed=True):
    daily = g.groupby("date")["r1"].mean().dropna()
    lines.append(f"  {str(b_):5s} n={len(g):5d} 原始 T+1 {g['r1'].mean():+6.2f}%"
                 f"（胜率 {(g['r1'] > 0).mean():5.1%}）｜ 按日均 {daily.mean():+6.2f}%"
                 f"（{len(daily)} 天）｜ T+3 {g['r3'].mean():+6.2f}%")
first = ev.loc[ev["bk"] == "首板", "r1"].dropna()
high = ev.loc[ev["board"] >= 3, "r1"].dropna()
if len(first) > 20 and len(high) > 10:
    lines.append(f"  3板+ − 首板 = {high.mean() - first.mean():+.2f}% | t={welch(high, first):+.2f}")

# B) 同日横截面：龙头 vs 跟风
lines.append("\n### B) 同日横截面：龙头（连板最高）vs 跟风（首板且非最高）")
ev["is_leader"] = ev.groupby("date")["board"].transform(lambda s: s >= s.max())
lead = ev[ev["is_leader"]].groupby("date")["r1"].mean().dropna()
follow = ev[(~ev["is_leader"]) & (ev["board"] <= 1)].groupby("date")["r1"].mean().dropna()
lines.append(f"  龙头 按日均值 {lead.mean():+6.2f}%（{len(lead)} 天）")
lines.append(f"  跟风 按日均值 {follow.mean():+6.2f}%（{len(follow)} 天）")
if len(lead) > 10 and len(follow) > 10:
    diff = lead.mean() - follow.mean()
    t = diff / np.sqrt(lead.var(ddof=1) / len(lead) + follow.var(ddof=1) / len(follow))
    lines.append(f"  **龙头 − 跟风 = {diff:+.2f}%（t={t:+.2f}）**")

# C) 首板内部按成交额分
lines.append("\n### C) 首板内部：成交额前 20%（中军）vs 其余（跟风）")
f = ev[(ev["board"] <= 1) & ev["amount"].notna()].copy()
if len(f) > 50:
    f["rk"] = f.groupby("date")["amount"].rank(pct=True)
    top = f[f["rk"] >= 0.8].groupby("date")["r1"].mean().dropna()
    bot = f[f["rk"] < 0.8].groupby("date")["r1"].mean().dropna()
    lines.append(f"  前 20% {top.mean():+6.2f}%（{len(top)} 天） vs 其余 {bot.mean():+6.2f}%"
                 f"（{len(bot)} 天）")
    if len(top) > 10 and len(bot) > 10:
        diff = top.mean() - bot.mean()
        t = diff / np.sqrt(top.var(ddof=1) / len(top) + bot.var(ddof=1) / len(bot))
        lines.append(f"  **差 = {diff:+.2f}%（t={t:+.2f}）**")
else:
    lines.append("  样本不足（缺 amount 列或事件太少）")

lines.append(f"\n总耗时 {time.time()-t0:.0f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("STATUS_DONE", flush=True)
