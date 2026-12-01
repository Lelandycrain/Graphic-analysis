"""X3 验证：持有期 / 止损 / 止盈 参数扫描（用"打板"样本，因为它是唯一正期望买点）。

三个问题：
  A) **持有期曲线**：T+1..T+10 的均值 / 胜率 / 盈亏比 → 该持几天？
  B) **固定止损 × 持有天数** → 期望矩阵
  C) **2×ATR 止损** vs 固定 5%
  D) **2R 止盈**是否改善期望

模拟口径（必须写清，否则结论不可信）：
  * 入场：打板当日收盘价（实盘买不进，此处仅作**相对比较**）
  * 止损：第 k 日 `low <= entry×(1-stop)` → 按**止损价**成交（保守，不假设跳空）
  * 到期：无触发则按第 hold 日收盘离场
输出：output/exit_study_report.txt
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

from src.utils import get_limit_pct  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 120
OUT = ROOT / "output" / "exit_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)
CACHE = ROOT / "data" / "cache" / "bulk_hist"
HMAX = 10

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
lines = ["=" * 92, f"X3 卖出与持有 —— 参数扫描（打板样本，N={len(codes)}）", "=" * 92]

paths = []
n_ok = 0
for c in codes:
    fs = sorted(listing.get(c, []))
    if not fs:
        continue
    try:
        d = pd.read_pickle(CACHE / fs[-1])
    except Exception:  # noqa: BLE001
        continue
    if d is None or len(d) < 60 or "pct_chg" not in d.columns:
        continue
    pct = pd.to_numeric(d["pct_chg"], errors="coerce").to_numpy()
    cl = pd.to_numeric(d["close"], errors="coerce").to_numpy()
    lo = pd.to_numeric(d["low"], errors="coerce").to_numpy()
    hi = pd.to_numeric(d["high"], errors="coerce").to_numpy()
    lim = get_limit_pct(c) * 100.0 - 0.5
    idx = np.flatnonzero((pct >= lim) & (cl >= hi - 0.005))
    got = 0
    for i in idx:
        if i + HMAX >= len(cl) or i < 1:
            continue
        paths.append((cl[i:i + HMAX + 1], lo[i + 1:i + HMAX + 1], hi[i + 1:i + HMAX + 1]))
        got += 1
    if got:
        n_ok += 1
lines.append(f"可用股票 {n_ok} 只，打板样本 {len(paths)} 个（耗时 {time.time()-t0:.0f}s）")
if not paths:
    OUT.write_text("\n".join(lines + ["无样本"]), encoding="utf-8")
    sys.exit(0)


def hold_ret(p, h):
    c = p[0]
    return (c[h] / c[0] - 1) * 100


def stop_ret(p, h, stop, target=None):
    c, lo, hi = p
    entry = c[0]
    stop_px = entry * (1 - stop) if stop else None
    tgt_px = entry * (1 + target) if target else None
    for k in range(h):
        if stop_px is not None and lo[k] <= stop_px:
            return -stop * 100
        if tgt_px is not None and hi[k] >= tgt_px:
            return target * 100
    # 到期按第 h 日收盘离场（c 长度为 HMAX+1，c[0] 是入场日）
    return (c[h] / entry - 1) * 100


def summ(v):
    v = np.asarray(v, float)
    v = v[~np.isnan(v)]
    if len(v) < 5:
        return None
    win, lose = v[v > 0], v[v < 0]
    aw = float(win.mean()) if len(win) else 0.0
    al = float(lose.mean()) if len(lose) else 0.0
    wr = float((v > 0).mean())
    return {"n": len(v), "mean": float(v.mean()), "wr": wr,
            "rr": (aw / abs(al)) if al else float("nan"),
            "exp": wr * aw + (1 - wr) * al}


# A) 持有期曲线
lines.append("\n### A) 持有期曲线（无止损）")
lines.append("  持有     n      均值      胜率     盈亏比    期望")
for h in range(1, HMAX + 1):
    s = summ([hold_ret(p, h) for p in paths])
    if s:
        lines.append(f"  T+{h:<2d}  {s['n']:5d}  {s['mean']:+6.2f}%  {s['wr']:6.1%}  "
                     f"{s['rr']:6.2f}  {s['exp']:+6.2f}%")

# B) 止损 × 持有 → 期望矩阵
lines.append("\n### B) 固定止损 × 持有天数 → 期望（%）")
stops = [0.03, 0.05, 0.07, 0.10, None]
holds = [1, 3, 5, 10]
lines.append("  止损\\持有 " + "".join(f"{('T+' + str(h)):>10s}" for h in holds))
for st in stops:
    row = f"  {('无止损' if st is None else f'{int(st * 100)}%'):>8s}  "
    for h in holds:
        s = summ([stop_ret(p, h, st) for p in paths])
        row += f"{('n/a' if s is None else f'{s[chr(101)+chr(120)+chr(112)]:+.2f}%'):>10s}"
    lines.append(row)

# C) ATR 止损
lines.append("\n### C) 2×ATR 止损 vs 固定 5%（持有 T+5）")
atr = []
for c, lo, hi in paths:
    atr.append(float(np.mean(hi - lo)) / c[0])
med_atr = float(np.nanmedian(atr)) if atr else 0.03
s5 = summ([stop_ret(p, 5, 0.05) for p in paths])
sa = summ([stop_ret(p, 5, max(0.01, 2 * med_atr)) for p in paths])
lines.append(f"  样本内 (high-low)/价格 均值中位 = {med_atr:.2%} → 2× ≈ {2 * med_atr:.1%}")
if s5:
    lines.append(f"  固定 5% ：期望 {s5['exp']:+.2f}%（胜率 {s5['wr']:.1%}，盈亏比 {s5['rr']:.2f}）")
if sa:
    lines.append(f"  2×ATR  ：期望 {sa['exp']:+.2f}%（胜率 {sa['wr']:.1%}，盈亏比 {sa['rr']:.2f}）")

# D) 2R 止盈
lines.append("\n### D) 2R 止盈（target = 2×stop，持有 T+5）")
for st in (0.05, 0.07):
    s_t = summ([stop_ret(p, 5, st, target=2 * st) for p in paths])
    s_0 = summ([stop_ret(p, 5, st) for p in paths])
    if s_t and s_0:
        lines.append(f"  止损 {int(st * 100)}%：纯止损 期望 {s_0['exp']:+.2f}% ｜ "
                     f"加 2R 止盈 期望 {s_t['exp']:+.2f}%（胜率 {s_t['wr']:.1%}，"
                     f"盈亏比 {s_t['rr']:.2f}）")

lines.append(f"\n总耗时 {time.time()-t0:.0f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("EXIT_REPORT_READY", flush=True)
