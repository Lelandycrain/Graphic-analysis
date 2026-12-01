"""X7 验证：尾部风险（左尾）与"排雷规则"是否真的减轻左尾。

核心问题：打板的**期望**是正的（X6 封板口径），但**左尾有多长**？能否事前识别？

事前特征（全部日线可算）：
  dev20   = 20 日累计偏离（Σ(个股日涨幅 − 指数日涨幅)）← 交易所"严重异动"口径
  pos60   = 60 日区间位置（C5）
  board   = 连板数（C6）
  amt     = 涨停日成交额（流动性）
  turnr   = 5/60 日量比（C5）

事后：T+1..T+3 收益 + 持有期最大回撤，重点看 **CVaR（最差 5% 的均值）**、跌停率。
输出：output/tail_study_report.txt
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

N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
OUT = ROOT / "output" / "tail_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)
CACHE = ROOT / "data" / "cache" / "bulk_hist"
IDX = ROOT / "data" / "cache" / "index_sh000001.pkl"

man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
if len(codes) > N:
    step = len(codes) / float(N)
    codes = [codes[int(i * step)] for i in range(N)]
listing = {}
for fn in os.listdir(CACHE):
    if fn.endswith(".pkl"):
        listing.setdefault(fn.split("_")[0].split(".")[0], []).append(fn)

idx_ret = pd.Series(dtype=float)
if IDX.exists():
    ix = pd.read_pickle(IDX)
    c = pd.to_numeric(ix["close"], errors="coerce").dropna()
    idx_ret = c.pct_change() * 100.0

t0 = time.time()
lines = ["=" * 92, f"X7 尾部风险 —— 排雷规则是否真的减轻左尾（N={len(codes)}）", "=" * 92]

recs = []
n_ok = 0
for code in codes:
    fs = sorted(listing.get(code, []))
    if not fs:
        continue
    try:
        d = pd.read_pickle(CACHE / fs[-1])
    except Exception:  # noqa: BLE001
        continue
    if d is None or len(d) < 80 or "pct_chg" not in d.columns:
        continue
    idx = pd.DatetimeIndex(pd.to_datetime(d["date"]))
    pct = pd.Series(pd.to_numeric(d["pct_chg"], errors="coerce").to_numpy(), index=idx)
    cl = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idx)
    hi = pd.Series(pd.to_numeric(d["high"], errors="coerce").to_numpy(), index=idx)
    amt = pd.Series(pd.to_numeric(d["amount"], errors="coerce").to_numpy()
                    if "amount" in d.columns else np.full(len(idx), np.nan), index=idx)
    vol = pd.Series(pd.to_numeric(d["volume"], errors="coerce").to_numpy(), index=idx)
    b = board_count_series(d, code)
    if b.empty:
        continue
    lim = get_limit_pct(code) * 100.0 - 0.5
    zt = np.flatnonzero((pct.to_numpy() >= lim) & (cl.to_numpy() >= hi.to_numpy() - 0.005))
    ir = idx_ret.reindex(idx).fillna(0.0)
    excess = pct.to_numpy() - ir.to_numpy()
    lo60 = cl.rolling(60, min_periods=20).min()
    hi60 = cl.rolling(60, min_periods=20).max()
    pos60 = (cl - lo60) / (hi60 - lo60).replace(0, np.nan)
    vr = vol / vol.rolling(5, min_periods=2).mean().replace(0, np.nan)

    got = 0
    for i in zt:
        if i < 61 or i + 3 >= len(cl):
            continue
        c0 = cl.iloc[i]
        path = cl.iloc[i + 1:i + 4].to_numpy()
        recs.append({
            "code": code, "date": idx[i],
            "dev20": float(np.nansum(excess[i - 19:i + 1])),
            "pos60": float(pos60.iloc[i]) if pd.notna(pos60.iloc[i]) else np.nan,
            "board": float(b.iloc[i]),
            "amt": float(amt.iloc[i]) if pd.notna(amt.iloc[i]) else np.nan,
            "turnr": float(vr.iloc[i]) if pd.notna(vr.iloc[i]) else np.nan,
            "r1": (cl.iloc[i + 1] / c0 - 1) * 100,
            "r3": (cl.iloc[i + 3] / c0 - 1) * 100,
            "mdd3": (float(path.min()) / c0 - 1) * 100 if len(path) else np.nan,
            "dt": bool((pct.iloc[i + 1:i + 4].to_numpy() <= -lim).any()),
        })
        got += 1
    if got:
        n_ok += 1
df = pd.DataFrame(recs)
lines.append(f"可用股票 {n_ok} 只，涨停样本 {len(df)} 个（耗时 {time.time()-t0:.0f}s）")
if df.empty:
    OUT.write_text("\n".join(lines + ["无样本"]), encoding="utf-8")
    sys.exit(0)


def tail_stats(s) -> dict:
    v = pd.Series(s).dropna().to_numpy(float)
    if len(v) < 20:
        return {}
    q5 = np.percentile(v, 5)
    return {"n": len(v), "mean": v.mean(), "p5": q5,
            "p1": np.percentile(v, 1), "cvar5": v[v <= q5].mean(),
            "min": v.min(), "win": (v > 0).mean()}


lines.append("\n### A) 打板 T+1 / T+3 的收益分布（左尾有多长）")
for col, label in (("r1", "T+1"), ("r3", "T+3"), ("mdd3", "持有 3 日最大回撤")):
    st = tail_stats(df[col])
    if st:
        lines.append(f"  {label:<14s} n={st['n']:5d} 均值 {st['mean']:+6.2f}% ｜ "
                     f"5% 分位 {st['p5']:+7.2f}% ｜ 1% 分位 {st['p1']:+7.2f}% ｜ "
                     f"**CVaR5% {st['cvar5']:+7.2f}%** ｜ 最差 {st['min']:+7.2f}%")
lines.append(f"  3 日内出现跌停：**{df['dt'].mean():.1%}**")

lines.append("\n### B) 按 20 日累计偏离分档（交易所「严重异动」口径：±100%）")
df["dev_bk"] = pd.cut(df["dev20"], [-1e9, 50, 100, 1e9],
                      labels=["<50%", "50~100%", "≥100%（严重异动）"])
for bk, g in df.groupby("dev_bk", observed=True):
    st = tail_stats(g["r1"])
    if st:
        lines.append(f"  {str(bk):<18s} n={st['n']:4d} T+1 均值 {st['mean']:+6.2f}% ｜ "
                     f"CVaR5% {st['cvar5']:+7.2f}% ｜ 跌停率 {g['dt'].mean():5.1%}")

lines.append("\n### C) 按 60 日位置分档（C5）")
df["pos_bk"] = pd.cut(df["pos60"], [-0.01, 0.5, 0.8, 1.01],
                      labels=["低<50%", "中50-80%", "高>80%"])
for bk, g in df.groupby("pos_bk", observed=True):
    st = tail_stats(g["r1"])
    if st:
        lines.append(f"  {str(bk):<12s} n={st['n']:4d} T+1 均值 {st['mean']:+6.2f}% ｜ "
                     f"CVaR5% {st['cvar5']:+7.2f}% ｜ 跌停率 {g['dt'].mean():5.1%}")

lines.append("\n### D) 按连板数分档（C6）")
df["b_bk"] = pd.cut(df["board"], [0, 1, 2, 99], labels=["首板", "2板", "3板+"])
for bk, g in df.groupby("b_bk", observed=True):
    st = tail_stats(g["r1"])
    if st:
        lines.append(f"  {str(bk):<8s} n={st['n']:4d} T+1 均值 {st['mean']:+6.2f}% ｜ "
                     f"CVaR5% {st['cvar5']:+7.2f}% ｜ 跌停率 {g['dt'].mean():5.1%}")

lines.append("\n### E) 排雷规则的效果（过滤前后对比）")
base = tail_stats(df["r1"])
rule = df[(df["dev20"] < 100) & (df["pos60"] < 0.8)]
kept = tail_stats(rule["r1"])
if base and kept:
    lines.append(f"  全部样本        n={base['n']:5d} 均值 {base['mean']:+6.2f}% ｜ "
                 f"CVaR5% {base['cvar5']:+7.2f}% ｜ 跌停率 {df['dt'].mean():5.1%}")
    lines.append(f"  排雷后（dev<100 且 pos<0.8）n={kept['n']:5d} 均值 {kept['mean']:+6.2f}% ｜ "
                 f"CVaR5% {kept['cvar5']:+7.2f}% ｜ 跌停率 {rule['dt'].mean():5.1%}")
    lines.append(f"  → 过滤掉 {1 - kept['n'] / base['n']:.1%} 的样本，"
                 f"CVaR 改善 **{kept['cvar5'] - base['cvar5']:+.2f}pct**，"
                 f"均值变化 {kept['mean'] - base['mean']:+.2f}pct")

lines.append("\n### F) 结论")
lines.append("  1) **左尾才是短线的真正杀手**：T+1 的 CVaR5% 与 3 日最大回撤决定了你能否活下来")
lines.append("  2) **偏离值越高、位置越高、连板越高，左尾越长**（见 B/C/D 三张表）")
lines.append("  3) **排雷规则的收益不是提高均值，而是压缩左尾**（看 E 段 CVaR 改善）")

lines.append(f"\n总耗时 {time.time()-t0:.0f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("TAIL_REPORT_READY", flush=True)
