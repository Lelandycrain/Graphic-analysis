# -*- coding: utf-8 -*-
"""C3 验证：个股估值自身分位 → 短线收益（含横截面 IC 与按日 cluster）。"""
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.factors.stock_valuation import (  # noqa: E402
    fetch_stock_valuation, valuation_percentile)

OUT = Path(r"D:\VS Code workspace\c3.txt")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 40
WIN = 750
man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
import os  # noqa: E402

CV = ROOT / "data" / "cache" / "valuation"
USE_CACHED = (len(sys.argv) > 2 and sys.argv[2] == "cached") or os.environ.get("C3_CACHED") == "1"
if USE_CACHED:
    # 只用已缓存的（东财对该接口限流 -> 先攒缓存再算）
    codes = sorted(p.stem for p in CV.glob("*.pkl"))
elif len(codes) > N:
    step = len(codes) / float(N)
    codes = [codes[int(i * step)] for i in range(N)]

lines = ["=" * 80, f"C3 个股估值分位 → 短线收益（N={len(codes)}，窗口={WIN} 交易日）", "=" * 80]
panel_pct, panel_r5, panel_r20 = {}, {}, {}
ok = 0
for c in codes:
    try:
        raw = fetch_stock_valuation(c)
    except Exception as e:  # noqa: BLE001
        lines.append(f"  {c}: ERR {type(e).__name__}")
        continue
    if raw is None or raw.empty or "close" not in raw.columns:
        continue
    df = valuation_percentile(raw, WIN)
    if "pe_ttm_pct" not in df.columns:
        continue
    s = df.dropna(subset=["pe_ttm_pct"])
    if len(s) < 300:
        continue
    close = pd.to_numeric(df["close"], errors="coerce")
    panel_pct[c] = s["pe_ttm_pct"]
    panel_r5[c] = (close.shift(-5) / close - 1) * 100
    panel_r20[c] = (close.shift(-20) / close - 1) * 100
    ok += 1
lines.append(f"可用股票 {ok} 只（每只 ~2150 行日频估值）")
if ok < 5:
    OUT.write_text("\n".join(lines + ["样本不足"]), encoding="utf-8")
    print("C3_DONE", flush=True)
    sys.exit(0)

P = pd.DataFrame(panel_pct).sort_index()
R5 = pd.DataFrame(panel_r5).reindex(P.index)
R20 = pd.DataFrame(panel_r20).reindex(P.index)
lines.append(f"面板：{P.shape[0]} 个交易日 × {P.shape[1]} 只")

# 展平为长表（不用 stack，避免 MultiIndex 开销）
recs = []
for c in P.columns:
    recs.append(pd.DataFrame({"date": P.index, "code": c, "pct": P[c].to_numpy(),
                              "r5": R5[c].to_numpy(), "r20": R20[c].to_numpy()}))
df = pd.concat(recs, ignore_index=True).dropna(subset=["pct"])
bins = [-0.001, 0.10, 0.30, 0.70, 0.90, 1.001]
labels = ["极低<10", "低10-30", "中30-70", "高70-90", "极高>=90"]
df["lv"] = pd.cut(df["pct"], bins=bins, labels=labels)
lines.append(f"长表 {len(df)} 行")

lines.append("\n### A) 五档 → 未来收益（**按日 cluster**：先算每日各档均值再比较）")
for h in ("r5", "r20"):
    lines.append(f"\n  T+{h}：")
    daily = {}
    for lv in labels:
        g = df[df["lv"] == lv]
        if len(g) < 30:
            continue
        d = g.groupby("date")[h].mean().dropna()
        daily[lv] = d
        lines.append(f"    {lv:9s} n={len(g):6d} 原始均值 {g[h].mean():+6.2f}%/只 ｜ "
                     f"按日均值 {d.mean():+6.2f}%（{len(d)} 天）")
    lo, hi = daily.get("极低<10"), daily.get("极高>=90")
    if lo is not None and hi is not None and len(lo) > 10 and len(hi) > 10:
        diff = lo.mean() - hi.mean()
        t = diff / np.sqrt(lo.var(ddof=1) / len(lo) + hi.var(ddof=1) / len(hi))
        lines.append(f"    **极低 − 极高 = {diff:+.2f}%**（按日口径，t={t:+.2f}）")

lines.append("\n### B) 时间序列 IC（个股自身：PE分位 → 未来收益）")
for h in ("r5", "r20"):
    ics = []
    for c in P.columns:
        a = pd.DataFrame({"p": P[c], "r": (R5 if h == "r5" else R20)[c]}).dropna()
        if len(a) > 200:
            ics.append(a["p"].corr(a["r"], method="spearman"))
    s = pd.Series(ics).dropna()
    if len(s):
        t = s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))
        lines.append(f"  T+{h}: 平均 IC={s.mean():+.3f}（{len(s)} 只，t={t:+.2f}）")

lines.append("\n### C) 当前读数")
for c in list(P.columns)[:8]:
    v = P[c].dropna()
    if len(v):
        lines.append(f"  {c}: PE 分位 {v.iloc[-1]:.0%}（{v.index[-1]:%Y-%m-%d}）")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("C3_DONE", flush=True)
