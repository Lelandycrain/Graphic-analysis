# -*- coding: utf-8 -*-
"""C2 验证：成长性（增速幅度）与加速度 对短线有没有用。

两个问题：
  A) **预告增速分档**（业绩变动幅度）→ 公告后 T+1/T+5 收益：增速越高是否越好？
  B) **增速拐点**（前期负 → 后期正）→ 拐点组的次日表现（需两期都有预告，样本常不足）

口径纪律：
  * 事件日 = 公告日；收益从**公告日收盘**起算（T+1 = close[D+1]/close[D]−1）
  * 同一 (股票, 公告日) 只算一次（`parse_forecasts` 已去重，优先归母净利润）
  * 显著性：Welch t + 置换检验（500 次）
输出：output/growth_study_report.txt（同时同步一份到 gb.txt 便于快速查看）
"""
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.data.bulk import BulkDownloader  # noqa: E402
from src.data.cleaner import standardize_daily  # noqa: E402
from src.factors.fundamental import parse_forecasts  # noqa: E402

OUT = ROOT / "output" / "growth_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)
CACHE = ROOT / "data" / "cache" / "bulk_hist"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 200
man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
lines = ["=" * 88, "C2 成长性与加速度 —— 对短线有没有用", "=" * 88]
if len(codes) > N:
    step = len(codes) / float(N)
    codes = [codes[int(i * step)] for i in range(N)]

bars = {}
# 用 BulkDownloader（已验证 200 只 ≈15s），并只保留 date/close
bd = BulkDownloader(start_date="20240101", end_date="20261120", max_workers=1)
for c in codes:
    d = bd.load_cached(c)
    if d is None or d.empty:
        continue
    d = standardize_daily(d)
    if d.empty or "date" not in d.columns or "close" not in d.columns:
        continue
    idx = pd.DatetimeIndex(pd.to_datetime(d["date"]))
    s = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idx)
    s = s.dropna().sort_index()
    if len(s) > 60:
        bars[c] = s
lines.append(f"日线 {len(bars)} 只")

frames = {}
for p in sorted((ROOT / "data" / "cache" / "forecast").glob("*.pkl")):
    try:
        frames[p.stem] = pd.read_pickle(p)
    except Exception:  # noqa: BLE001
        pass
lines.append(f"预告季度 {list(frames)}")

rows = []
growth = {}
for q, raw in frames.items():
    fc = parse_forecasts(raw)
    for code, date, grp, chg in zip(fc["code"], fc["date"], fc["group"], fc["chg_pct"]):
        if pd.notna(chg):
            growth.setdefault(code, {})[q] = float(chg)
        s = bars.get(code)
        if s is None:
            continue
        pos = s.index.searchsorted(date, side="right")
        if pos <= 0 or pos >= len(s):
            continue
        c0 = s.iloc[pos - 1]
        r = {"q": q, "date": date, "code": code, "group": grp, "chg": chg}
        for h in (1, 5):
            j = pos + h - 1
            r[f"r{h}"] = (s.iloc[j] / c0 - 1) * 100 if j < len(s) else np.nan
        rows.append(r)
ev = pd.DataFrame(rows)
lines.append(f"可算收益事件 {len(ev)}（chg 非空 {int(ev['chg'].notna().sum())}）")


def welch(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 3 or len(b) < 3:
        return float("nan")
    den = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
    return float("nan") if den == 0 else (a.mean() - b.mean()) / den


def pperm(a, b, n=500, seed=0):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 3 or len(b) < 3:
        return float("nan")
    obs = abs(a.mean() - b.mean())
    pool = np.concatenate([a, b])
    rng = np.random.default_rng(seed)
    hit = 0
    for _ in range(n):
        rng.shuffle(pool)
        if abs(pool[:len(a)].mean() - pool[len(a):].mean()) >= obs:
            hit += 1
    return (hit + 1) / (n + 1)


# A) 增速分位 → 收益
sub = ev.dropna(subset=["chg", "r1"]).copy()
if len(sub) >= 20:
    sub["bucket"] = pd.qcut(sub["chg"], 4, labels=["Q1低", "Q2", "Q3", "Q4高"],
                            duplicates="drop")
    lines.append(f"\n### A) 预告增速分四档 → T+1（n={len(sub)}）")
    for b, g in sub.groupby("bucket", observed=True):
        lines.append(f"  {str(b):5s} n={len(g):3d} 增速中位 {g['chg'].median():+7.1f}% "
                     f"T+1 {g['r1'].mean():+6.2f}%（胜率 {(g['r1'] > 0).mean():5.1%}）"
                     f" T+5 {g['r5'].mean():+6.2f}%")
    ic1 = sub["chg"].corr(sub["r1"], method="spearman")
    ic5 = sub["chg"].corr(sub["r5"], method="spearman")
    hi = sub.loc[sub["bucket"] == "Q4高", "r1"].to_numpy()
    lo = sub.loc[sub["bucket"] == "Q1低", "r1"].to_numpy()
    lines.append(f"  IC(chg->T+1)={ic1:+.3f}  IC(chg->T+5)={ic5:+.3f}")
    lines.append(f"  最高档-最低档 = {hi.mean() - lo.mean():+.2f}% | "
                 f"t={welch(hi, lo):+.2f} p={pperm(hi, lo):.4f}")

# B) 拐点（早期负 → 后期正）
two = {c: v for c, v in growth.items() if len(v) >= 2 and c in bars}
lines.append(f"\n### B) 增速拐点（两期都有预告：{len(two)} 只）")
qs = sorted({q for v in two.values() for q in v}) if two else []
if len(qs) >= 2:
    q_old, q_new = qs[0], qs[-1]
    recs = []
    for c, v in two.items():
        if q_old not in v or q_new not in v:
            continue
        go, gn = v[q_old], v[q_new]
        if go < 0 < gn:
            lab = "拐点(负转正)"
        elif go > 0 < gn:
            lab = "持续正"
        elif go < 0 and gn < 0:
            lab = "持续负"
        else:
            lab = "转差(正转负)"
        recs.append({"code": c, "label": lab, "go": go, "gn": gn, "accel": gn - go})
    gg = pd.DataFrame(recs)
    lines.append(f"  期次 {q_old} → {q_new}；分布 {gg['label'].value_counts().to_dict()}"
                 if len(gg) else "  样本不足")
    if len(gg):
        new_ev = ev[ev["q"] == q_new].set_index("code")
        for lab, g in gg.groupby("label"):
            hit = [float(new_ev.loc[c, "r1"]) for c in g["code"]
                   if c in new_ev.index and pd.notna(new_ev.loc[c, "r1"])]
            if len(hit) < 3:
                lines.append(f"  {lab}: n={len(hit)}（样本不足）")
                continue
            arr = np.asarray(hit, float)
            lines.append(f"  {lab}: n={len(arr):3d} T+1 {arr.mean():+6.2f}%"
                         f"（胜率 {(arr > 0).mean():5.1%}）")
        acc = [(float(gg.loc[gg['code'] == c, 'accel'].iloc[0]), float(new_ev.loc[c, "r1"]))
               for c in gg["code"] if c in new_ev.index and pd.notna(new_ev.loc[c, "r1"])]
        if len(acc) >= 10:
            aa = pd.DataFrame(acc, columns=["accel", "r1"])
            lines.append(f"  corr(加速度, T+1) = {aa['accel'].corr(aa['r1']):+.3f}"
                         f"（n={len(aa)}）")
else:
    lines.append("  可用期次不足，跳过")

# C) 摘要
if len(sub):
    lines.append(f"\n### C) 摘要：全部事件 T+1 均值 {sub['r1'].mean():+.2f}%"
                 f"（中位 {sub['r1'].median():+.2f}%，n={len(sub)}）")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("GB_DONE", flush=True)
