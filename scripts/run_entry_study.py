"""X2 验证：四型买点的**期望值**（胜率 / 盈亏比 / 期望，按日 cluster）。

问题：
  A) 四型买点各自 T+1 / T+3 / T+5 的 胜率、平均盈亏、**盈亏比**、期望
  B) **同样的市场环境**下，四型之间谁的期望最高（同日横截面比较）
  C) 打板"按收盘买不进"，如果放宽到可成交会怎样（仅参考）

口径：
  * 买点标记来自 `entry_signals.entry_flags`（与 `entry_rules.classify_buy_point` 同条件）
  * 收益从**买点当日收盘**起算：T+h = close[D+h]/close[D] − 1
  * 一律**按日 cluster**（同日多股高度相关）
输出：output/entry_study_report.txt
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

from src.strategy.entry_signals import KINDS, entry_flags  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
OUT = ROOT / "output" / "entry_study_report.txt"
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
lines = ["=" * 90, f"X2 买点与节点 —— 四型买点的期望值（N={len(codes)}）", "=" * 90]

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
    if d is None or d.empty or "close" not in d.columns or "pct_chg" not in d.columns:
        continue
    fl = entry_flags(d, c)
    if fl.empty:
        continue
    idx = pd.DatetimeIndex(pd.to_datetime(d["date"]))
    close = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idx)
    for h in (1, 3, 5):
        fl[f"r{h}"] = ((close.shift(-h) / close - 1) * 100).to_numpy()
    sub = fl[fl["kind"].notna()].copy()
    if sub.empty:
        continue
    sub["code"] = c
    rows.append(sub.reset_index(names="date"))
    n_ok += 1

lines.append(f"可用股票 {n_ok} 只，买点样本 {sum(len(r) for r in rows)} 个"
             f"（读日线 + 计算 {time.time()-t0:.0f}s）")
if not rows:
    OUT.write_text("\n".join(lines + ["无样本"]), encoding="utf-8")
    sys.exit(0)
ev = pd.concat(rows, ignore_index=True)


def stats(s: pd.Series) -> Dict[str, float]:
    s = s.dropna()
    if len(s) < 1:
        return {}
    win = s[s > 0]
    lose = s[s < 0]
    aw = float(win.mean()) if len(win) else 0.0
    al = float(lose.mean()) if len(lose) else 0.0
    wr = float((s > 0).mean())
    rr = (aw / abs(al)) if al != 0 else float("nan")
    exp = wr * aw + (1 - wr) * al
    return {"n": len(s), "mean": float(s.mean()), "wr": wr, "aw": aw, "al": al,
            "rr": rr, "exp": exp}


lines.append("\n### A) 四型买点的期望值（逐事件口径）")
lines.append("  类型    h     n     均值     胜率    平均盈   平均亏   盈亏比   期望")
for k in KINDS:
    g = ev[ev["kind"] == k]
    if g.empty:
        continue
    for h in (1, 3, 5):
        st = stats(g[f"r{h}"])
        if not st:
            continue
        lines.append(f"  {k:4s}  T+{h}  {st['n']:6d}  {st['mean']:+6.2f}%  "
                     f"{st['wr']:5.1%}  {st['aw']:+6.2f}%  {st['al']:+6.2f}%  "
                     f"{st['rr']:5.2f}  {st['exp']:+6.2f}%")

lines.append("\n### B) 同日横截面比较（按日 cluster，T+3 期望）")
for k in KINDS:
    g = ev[ev["kind"] == k].dropna(subset=["r3"])
    if len(g) < 20:
        continue
    daily = g.groupby("date")["r3"].mean()
    lines.append(f"  {k:4s} 按日均值 {daily.mean():+6.2f}%（{len(daily)} 天）")

lines.append("\n### C) 打板（收盘不可成交）说明")
b = ev[ev["kind"] == "打板"]
if len(b):
    st = stats(b["r1"])
    lines.append(f"  打板样本 {st['n']}；若强行按收盘价买入，T+1 均值 {st['mean']:+.2f}%、"
                 f"胜率 {st['wr']:.1%}、期望 {st['exp']:+.2f}%")
    lines.append("  → 实际只能在**次日竞价/打板**成交，收益会低于此值（见 M6/§9）")

lines.append(f"\n总耗时 {time.time()-t0:.0f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("ENTRY_REPORT_READY", flush=True)
