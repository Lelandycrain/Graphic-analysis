"""X0 后续：M1（risk_off）的**同源 walk-forward**。

用 2024-2026 的宏观面板算 M1 regime（滞后 1 日），
再与 50 只个股的 2024-2026 缓存算出的"涨停次日溢价"对齐，
在 2024-01~2025-06（IS）/ 2025-07~2026-11（OOS）两段分别比较：

    risk_off  vs  其余档（risk_on/neutral/caution）

这正是 M1 声称影响的量（接力溢价），而不是指数收益。
输出：output/m1_walkforward_report.txt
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
from src.research.macro_regime_study import regime_series  # noqa: E402
from src.utils import get_limit_pct  # noqa: E402

CACHE = ROOT / "data" / "cache" / "bulk_hist"
PANEL = ROOT / "data" / "cache" / "macro_panel_20240101_20261106.pkl"
OUT = ROOT / "output" / "m1_walkforward_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)
IS_END = pd.Timestamp("2025-06-30")
TAG = "20240101_20261120"

t0 = time.time()
lines = ["=" * 90, "X0 后续：M1 risk_off 的同源 walk-forward", "=" * 90]

if not PANEL.exists():
    OUT.write_text("\n".join(lines + ["缺宏观面板缓存"]), encoding="utf-8")
    sys.exit(0)
panel = pd.read_pickle(PANEL)
reg = regime_series(panel, shift_bars=1)
lines.append(f"宏观面板 {panel.shape}，regime 覆盖 {reg.index.min():%Y-%m-%d} ~ {reg.index.max():%Y-%m-%d}")
lines.append(f"档位分布：{reg.value_counts().to_dict()}")

# 涨停事件（2024-2026 缓存）
files = sorted(f for f in os.listdir(CACHE) if f.endswith(f"_{TAG}.pkl"))
recs = []
for fn in files:
    code = fn.split("_")[0]
    try:
        d = pd.read_pickle(CACHE / fn)
    except Exception:  # noqa: BLE001
        continue
    if d is None or len(d) < 60 or "pct_chg" not in d.columns:
        continue
    idx = pd.DatetimeIndex(pd.to_datetime(d["date"], errors="coerce"))
    pct = pd.Series(pd.to_numeric(d["pct_chg"], errors="coerce").to_numpy(), index=idx)
    cl = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idx)
    hi = pd.Series(pd.to_numeric(d["high"], errors="coerce").to_numpy(), index=idx)
    lim = get_limit_pct(code) * 100.0 - 0.5
    zt = np.flatnonzero((pct.to_numpy() >= lim) & (cl.to_numpy() >= hi.to_numpy() - 0.005))
    for i in zt:
        if i + 1 >= len(cl):
            continue
        recs.append({"date": idx[i], "code": code,
                     "r1": (cl.iloc[i + 1] / cl.iloc[i] - 1) * 100})
ev = pd.DataFrame(recs)
lines.append(f"个股 {len(files)} 只，涨停事件 {len(ev)} 个（耗时 {time.time()-t0:.0f}s）")
if ev.empty:
    OUT.write_text("\n".join(lines), encoding="utf-8")
    sys.exit(0)

ev["regime"] = ev["date"].map(reg)
ev = ev.dropna(subset=["regime", "r1"])
lines.append(f"与 regime 对齐后 {len(ev)} 个事件；档位 {ev['regime'].value_counts().to_dict()}")


def blk(sub, label):
    a = sub.loc[sub["regime"] == "risk_off", "r1"].dropna()
    b = sub.loc[sub["regime"] != "risk_off", "r1"].dropna()
    if len(a) < 8 or len(b) < 20:
        lines.append(f"  {label}: risk_off n={len(a)} / 其余 n={len(b)} → 样本不足")
        return None
    va, vb = a.var(ddof=1), b.var(ddof=1)
    t = (a.mean() - b.mean()) / np.sqrt(va / len(a) + vb / len(b))
    lines.append(f"  {label}: risk_off n={len(a)} 均值 {a.mean():+.2f}%（胜率 {(a > 0).mean():.1%}）"
                 f" ｜ 其余 n={len(b)} 均值 {b.mean():+.2f}%（胜率 {(b > 0).mean():.1%}）"
                 f" ｜ 差 {a.mean()-b.mean():+.2f}% t={t:+.2f}")
    return (a.mean(), b.mean(), len(a))


is_df = ev[ev["date"] <= IS_END]
oos = ev[ev["date"] > IS_END]
lines.append(f"\n### 分段（IS ≤ {IS_END:%Y-%m-%d}）：IS n={len(is_df)} ｜ OOS n={len(oos)}")
r_is = blk(is_df, "样本内")
r_oos = blk(oos, "样本外")
if r_is and r_oos:
    same = (r_is[0] - r_is[1] > 0) == (r_oos[0] - r_oos[1] > 0)
    lines.append(f"\n  → 符号一致性：{'✅ 保持' if same else '❌ 翻转'}")
    lines.append(f"  → 判定：{'M1 risk_off 可升 ★★★（需 n_risk_off≥20）' if same and r_oos[2] >= 20 else '样本不足，维持 ★★'}")
    lines.append(f"  样本外 risk_off 事件数 = {r_oos[2]}")

lines.append(f"\n总耗时 {time.time()-t0:.0f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("M1WF_READY", flush=True)
