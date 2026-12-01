"""X1 验证：市场状态（指数环境）→ 指数收益 & 涨停接力；状态 × 情绪 二维。

口径：
  * 状态只用**当日及之前**数据（MA20/MA60 + 20 日波动分位 + 5 日跌幅）
  * 指数收益 T+5/T+20 从信号日收盘起算
  * 涨停接力：300 只缓存的涨停事件，T+1 从涨停日收盘起算
  * 一律**按日 cluster**（同日多股高度相关）
输出：output/market_state_study_report.txt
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

from src.factors.market_state import market_state_series  # noqa: E402
from src.factors.status import board_count_series  # noqa: E402

IDX = ROOT / "data" / "cache" / "index_sh000001.pkl"
OUT = ROOT / "output" / "market_state_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)
CACHE = ROOT / "data" / "cache" / "bulk_hist"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 300

t0 = time.time()
lines = ["=" * 88, "X1 市场状态与情绪周期 —— 状态这一半的可测部分", "=" * 88]

if not IDX.exists():
    OUT.write_text("\n".join(lines + ["缺 data/cache/index_sh000001.pkl"]), encoding="utf-8")
    sys.exit(0)
idx = pd.read_pickle(IDX)
close = pd.to_numeric(idx["close"], errors="coerce").dropna()
st = market_state_series(close)
lines.append(f"指数 {close.index.min():%Y-%m-%d} ~ {close.index.max():%Y-%m-%d}"
             f"（{len(close)} 行）；有效状态 {int((st['state'] != 'unknown').sum())} 天")
lines.append(f"当前状态：{st['state'].iloc[-1]}"
             f"（MA20 {st['ma20'].iloc[-1]:.0f} / MA60 {st['ma60'].iloc[-1]:.0f}"
             f" / 波动分位 {st['vol_pct'].iloc[-1]:.0%}）")
lines.append(f"状态分布：{st['state'].value_counts().to_dict()}")


def welch(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 3 or len(b) < 3:
        return float("nan")
    den = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
    return float("nan") if den == 0 else (a.mean() - b.mean()) / den


# A) 状态 → 指数未来收益
lines.append("\n### A) 状态 → 指数未来收益（逐日，按状态分组）")
for h in (5, 20):
    fwd = (close.shift(-h) / close - 1) * 100
    df = pd.DataFrame({"s": st["state"], "f": fwd}).dropna()
    lines.append(f"\n  T+{h}：")
    for s in ("up", "range", "down", "panic"):
        g = df.loc[df["s"] == s, "f"]
        if len(g) < 5:
            lines.append(f"    {s:6s} n={len(g)}（样本不足）")
            continue
        lines.append(f"    {s:6s} n={len(g):5d} 均值 {g.mean():+6.2f}%"
                     f"（胜率 {(g > 0).mean():5.1%}，中位 {g.median():+5.2f}%）")
    a = df.loc[df["s"] == "up", "f"].to_numpy()
    b = df.loc[df["s"] == "down", "f"].to_numpy()
    if len(a) > 5 and len(b) > 5:
        lines.append(f"    up − down = {a.mean() - b.mean():+.2f}% | t={welch(a, b):+.2f}")

# B) 状态 → 涨停接力
lines.append("\n### B) 状态 → 涨停接力 T+1（300 只事件，按日 cluster）")
man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
if len(codes) > N:
    step = len(codes) / float(N)
    codes = [codes[int(i * step)] for i in range(N)]
listing = {}
for fn in os.listdir(CACHE):
    if fn.endswith(".pkl"):
        listing.setdefault(fn.split("_")[0].split(".")[0], []).append(fn)

rows = []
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
    idxd = pd.DatetimeIndex(pd.to_datetime(d["date"]))
    cl = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idxd)
    zt = b[b > 0]
    for dt in zt.index:
        pos = cl.index.searchsorted(dt)
        if pos >= len(cl) - 1:
            continue
        rows.append({"date": dt, "r1": (cl.iloc[pos + 1] / cl.iloc[pos] - 1) * 100})
ev = pd.DataFrame(rows)
if ev.empty:
    lines.append("  无涨停事件")
else:
    ev["state"] = ev["date"].map(st["state"])
    ev = ev.dropna(subset=["state"])
    lines.append(f"  事件 {len(ev)} 个，覆盖 {ev['date'].nunique()} 个交易日")
    daily_by = {}
    for s in ("up", "range", "down", "panic"):
        g = ev[ev["state"] == s]
        if len(g) < 20:
            lines.append(f"    {s:6s} n={len(g)}（样本不足）")
            continue
        daily = g.groupby("date")["r1"].mean()
        daily_by[s] = daily
        lines.append(f"    {s:6s} n={len(g):5d} 逐事件 {g['r1'].mean():+6.2f}%"
                     f"（胜率 {(g['r1'] > 0).mean():5.1%}）｜ 按日 {daily.mean():+6.2f}%"
                     f"（{len(daily)} 天）")
    if "up" in daily_by and "range" in daily_by:
        a, b = daily_by["up"].to_numpy(), daily_by["range"].to_numpy()
        d = a.mean() - b.mean()
        t = d / np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
        lines.append(f"    **up − range = {d:+.2f}%（t={t:+.2f}）** ← 震荡市接力最差的量化依据")
    if "down" in daily_by and "range" in daily_by:
        a, b = daily_by["down"].to_numpy(), daily_by["range"].to_numpy()
        d = a.mean() - b.mean()
        t = d / np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
        lines.append(f"    down − range = {d:+.2f}%（t={t:+.2f}）")

# C) 二维：状态 × 情绪（用当日涨停家数三档近似阶段）
lines.append("\n### C) 二维：状态 × 情绪热度（涨停家数三档）→ 接力 T+1")
if not ev.empty:
    per_day = ev.groupby("date").agg(n_zt=("r1", "size"), r1=("r1", "mean"),
                                     state=("state", "first")).dropna(subset=["r1"])
    if len(per_day) > 50:
        per_day["heat"] = pd.cut(per_day["n_zt"].rank(pct=True),
                                 [0, 0.33, 0.67, 1.0], labels=["冷", "中", "热"])
        tbl = per_day.pivot_table(index="heat", columns="state", values="r1",
                                  aggfunc="mean", observed=True)
        cnt = per_day.pivot_table(index="heat", columns="state", values="r1",
                                  aggfunc="size", observed=True)
        lines.append("  平均 T+1（%）｜括号为天数")
        for h in tbl.index:
            cells = []
            for s in ("up", "range", "down", "panic"):
                if s in tbl.columns and pd.notna(tbl.loc[h, s]):
                    cells.append(f"{s}={tbl.loc[h, s]:+.2f}%({int(cnt.loc[h, s])})")
            lines.append(f"    {str(h):2s}: " + "  ".join(cells))
        lines.append("  → 读法：**空仓区** = 状态 down/panic × 热度热（高位补跌）")

lines.append(f"\n总耗时 {time.time()-t0:.0f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("STATE_REPORT_READY", flush=True)
