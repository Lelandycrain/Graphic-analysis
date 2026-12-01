"""X6 验证：打板的"+1.88%"里，有多少是根本买不到的？（可成交性检验）

X2/X3/X5 的期望都按"涨停日**收盘价**买入"计算，但收盘封板**买不进**。
本脚本用**次日开盘价**重算，并量化：
  A) T+1 开盘跳空分布 → 买入滑点的**实证来源**（X5 只能假设 0.8%）
  B) 一字板比例 → 买不进的比例
  C) 两种入场口径的期望对比（口径①：T 收盘买；口径②：T+1 开盘买）
  D) 无法卖出（3 日内出现跌停）的比例
  E) 容量（参与率 1%）
输出：output/liquidity_study_report.txt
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

N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
OUT = ROOT / "output" / "liquidity_study_report.txt"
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
lines = ["=" * 92, f"X6 可成交性与流动性 —— 打板的可实现期望（N={len(codes)}）", "=" * 92]

recs = []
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
    op = pd.to_numeric(d["open"], errors="coerce").to_numpy()
    hi = pd.to_numeric(d["high"], errors="coerce").to_numpy()
    lo = pd.to_numeric(d["low"], errors="coerce").to_numpy()
    amt = (pd.to_numeric(d["amount"], errors="coerce").to_numpy()
           if "amount" in d.columns else np.full(len(cl), np.nan))
    lim = get_limit_pct(c) * 100.0 - 0.5
    zt = np.flatnonzero((pct >= lim) & (cl >= hi - 0.005))
    got = 0
    for i in zt:
        if i + 4 >= len(cl) or i < 1:
            continue
        c_t = cl[i]
        o1, c1, h1, l1 = op[i + 1], cl[i + 1], hi[i + 1], lo[i + 1]
        if not (c_t > 0 and o1 > 0):
            continue
        yizi = bool(abs(h1 - l1) < 1e-9 and h1 >= c_t * (1 + get_limit_pct(c)) - 0.05)
        recs.append({
            "code": c, "gap": (o1 / c_t - 1) * 100, "yizi": yizi,
            "r1_close": (c1 / c_t - 1) * 100,
            "r1_open": (c1 / o1 - 1) * 100,
            "r2_open": (cl[i + 2] / o1 - 1) * 100,
            "r3_open": (cl[i + 3] / o1 - 1) * 100,
            "dt_later": bool((pct[i + 1:i + 4] <= -(lim)).any()),
            "amount": amt[i],
        })
        got += 1
    if got:
        n_ok += 1
df = pd.DataFrame(recs)
lines.append(f"可用股票 {n_ok} 只，涨停样本 {len(df)} 个（耗时 {time.time()-t0:.0f}s）")
if df.empty:
    OUT.write_text("\n".join(lines + ["无样本"]), encoding="utf-8")
    sys.exit(0)


def summ(v):
    v = pd.Series(v).dropna().to_numpy(float)
    if len(v) < 5:
        return None
    win, lose = v[v > 0], v[v < 0]
    wr = (v > 0).mean()
    aw = win.mean() if len(win) else 0.0
    al = lose.mean() if len(lose) else 0.0
    return {"n": len(v), "mean": v.mean(), "median": float(np.median(v)), "wr": wr,
            "rr": (aw / abs(al)) if al else float("nan")}


lines.append("\n### A) T+1 开盘跳空分布（= 买入滑点的实证来源）")
g = df["gap"].dropna()
lines.append(f"  均值 {g.mean():+.2f}% ｜ 中位 {g.median():+.2f}% ｜ 高开占比 {(g > 0).mean():.1%}")
for q in (5, 25, 50, 75, 95):
    lines.append(f"  {q:>2d}% 分位：{np.percentile(g, q):+.2f}%")
lines.append("  → 平均高开幅度就是「贴板买入」要付的真实溢价")

lines.append("\n### B) 一字板（买不进）比例")
lines.append(f"  一字板 {int(df['yizi'].sum())} / {len(df)} = **{df['yizi'].mean():.1%}**")
yz = df[df["yizi"]]
if len(yz) >= 5:
    lines.append(f"  一字板的 T+1 收盘收益（口径①）= {yz['r1_close'].mean():+.2f}%"
                 f"（这部分**数不到手**）")

lines.append("\n### C) 两种入场口径的期望对比（核心）")
lines.append("  口径                          n      均值      中位     胜率    盈亏比")
for name, col, sub in (
        ("① T 收盘买（不可成交）", "r1_close", df),
        ("② T+1 开盘买（全部）", "r1_open", df),
        ("② T+1 开盘买（剔一字板）", "r1_open", df[~df["yizi"]]),
):
    st = summ(sub[col])
    if st:
        lines.append(f"  {name:<24s} {st['n']:5d}  {st['mean']:+7.2f}%  "
                     f"{st['median']:+6.2f}%  {st['wr']:5.1%}  {st['rr']:5.2f}")
lines.append("\n  可执行口径的持有期扫描（T+1 开盘买、剔除一字板）：")
for col, label in (("r1_open", "T+1 收盘"), ("r2_open", "T+2 收盘"), ("r3_open", "T+3 收盘")):
    st = summ(df.loc[~df["yizi"], col])
    if st:
        lines.append(f"    {label}：均值 {st['mean']:+.2f}%、胜率 {st['wr']:.1%}、"
                     f"盈亏比 {st['rr']:.2f}（n={st['n']}）")

lines.append("\n### D) 无法卖出（持有 3 日内出现跌停）")
lines.append(f"  比例 **{df['dt_later'].mean():.1%}**（{int(df['dt_later'].sum())} / {len(df)}）")
lines.append("  → 这部分只能「跌停板排队」，实际成交价更差")

lines.append("\n### E) 容量（参与率 1%）")
amt = pd.to_numeric(df["amount"], errors="coerce").dropna()
if len(amt) > 10:
    lines.append(f"  涨停日成交额中位 {amt.median() / 1e8:.2f} 亿 → "
                 f"1% 参与率 ≈ **{amt.median() * 0.01 / 1e4:.0f} 万元**/笔")
    lines.append(f"  10% 分位成交额 {amt.quantile(0.1) / 1e8:.2f} 亿 → "
                 f"≈ **{amt.quantile(0.1) * 0.01 / 1e4:.0f} 万元**/笔（冷门票）")

lines.append("\n### F) 结论")
lines.append("  1) 打板的毛期望里，**一字板部分是「纸面收益」**（买不进）")
lines.append("  2) 改用「T+1 开盘买」后，期望要扣掉**平均高开**这一块")
lines.append("  3) 若「T+1 开盘买」后的期望显著低于 +1.88%，说明 X2/X3/X5 的链条**被高估**")
lines.append(f"\n总耗时 {time.time()-t0:.0f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("LIQ_REPORT_READY", flush=True)
