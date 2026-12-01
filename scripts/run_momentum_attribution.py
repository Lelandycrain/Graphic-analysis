"""堆 B（10 日涨幅前 20 ∩ 当日未封板）分组归因：+x% 到底来自哪一类、能不能买到。

**口径修正（v6.63）**：封板判据改为**板块感知**——主板 10%、创业板/科创板 20%、北交所 30%，
且要求 `close ≈ high`（涨幅达 0.97×限幅且收盘贴最高价）。旧版固定用 `pct>=9.8` 判涨停，
会把**所有 20cm 板涨 10~19% 的强势股当成涨停剔掉**，导致堆 B 组样本严重失真。

分组：① 成交额三分位 ② 板块 ③ 行业（THS 一级）④ 当日全市场涨幅中位数（情绪代理）⑤ 近 20 日封板次数
指标：`cc`＝收盘买入→次日收盘；`oc`＝次日开盘买入→当日收盘；`gap`＝次日跳空；`ub`＝开盘即涨停（买不到）

用法：py run_momentum_attribution.py [N]        # N=0 表示全量
输出：output/momentum_attribution_report.txt
"""
from __future__ import annotations

import json
import os
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 0
OUT = ROOT / "output" / "momentum_attribution_report.txt"
CACHE = ROOT / "data" / "cache" / "bulk_hist"
IND = ROOT / "data" / "cache" / "ths_stock_concepts.json"
LIMIT = {"北交所": 30.0, "创业板": 20.0, "科创板": 20.0, "主板": 10.0}


def board(c: str) -> str:
    if c[:2] in ("43", "83", "87", "92"):
        return "北交所"
    if c[:3] in ("300", "301"):
        return "创业板"
    if c[:3] in ("688", "689"):
        return "科创板"
    return "主板"


listing: dict = {}
for fn in os.listdir(CACHE):
    if fn.endswith(".pkl"):
        listing.setdefault(fn.split("_")[0].split(".")[0], []).append(fn)
codes = sorted(listing)
if N and N < len(codes):
    step = len(codes) / float(N)
    codes = [codes[int(i * step)] for i in range(N)]

ind_map = {}
try:
    ind_map = {c: (v.get("h1") or "未分类")
               for c, v in json.load(open(IND, encoding="utf-8")).get("data", {}).items()
               if isinstance(v, dict)}
except Exception:  # noqa: BLE001
    pass

t0 = time.time()
frames = []
for c in codes:
    parts = []
    for fn in listing[c]:
        try:
            x = pd.read_pickle(CACHE / fn)
            if x is not None and not x.empty:
                parts.append(x[["date", "open", "high", "close", "pct_chg", "amount"]])
        except Exception:  # noqa: BLE001
            continue
    if not parts:
        continue
    d = pd.concat(parts, ignore_index=True)
    d["date"] = pd.to_datetime(d["date"])
    d = d.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
    d = d[d["date"] >= pd.Timestamp("2024-01-01")]
    if len(d) < 45:
        continue
    cl = pd.to_numeric(d["close"], errors="coerce")
    op = pd.to_numeric(d["open"], errors="coerce")
    hi = pd.to_numeric(d["high"], errors="coerce")
    # ⚠️ 旧 pkl 的 pct_chg 列装的是**换手率**（THS 原始 f[7]），必须用收盘价现算
    pct = (cl / cl.shift(1) - 1) * 100
    amt = pd.to_numeric(d["amount"], errors="coerce")
    lim = LIMIT[board(c)]
    sealed = ((pct >= lim * 0.97) & ((hi - cl).abs() <= cl * 2e-3)).astype(float)
    f = pd.DataFrame({
        "date": d["date"], "code": c, "bd": board(c), "lim": lim,
        "pct": pct, "amt": amt,
        "ret10": (cl / cl.shift(10) - 1) * 100,
        "lu20": sealed.rolling(20, min_periods=10).sum(),
        "sealed": sealed,
        "cc": ((cl.shift(-1) / cl - 1) * 100).to_numpy(),
        "gap": ((op.shift(-1) / cl - 1) * 100).to_numpy(),
        "oc": ((cl.shift(-1) / op.shift(-1) - 1) * 100).to_numpy(),
    })
    f = f[f["cc"].abs() <= 100]
    frames.append(f.dropna(subset=["ret10"]))

ev = pd.concat(frames, ignore_index=True)
ev["amt_tier"] = ev.groupby("date")["amt"].transform(
    lambda s: pd.qcut(s.rank(method="first"), 3, labels=["低", "中", "高"]))
med = ev.groupby("date")["pct"].median()
ev["senti"] = ev["date"].map(med)
q1, q2 = ev["senti"].quantile(1 / 3), ev["senti"].quantile(2 / 3)
ev["senti_tier"] = pd.cut(ev["senti"], [-1e9, q1, q2, 1e9], labels=["弱", "中", "强"])
ev["ind"] = ev["code"].map(ind_map).fillna("未分类")
ev["lu_tier"] = pd.cut(ev["lu20"].fillna(0), [-1, 0.5, 2.5, 99],
                       labels=["0 次", "1~2 次", "≥3 次"])

picks = [g.nlargest(20, "ret10") for _, g in ev.groupby("date") if g["ret10"].notna().sum() >= 25]
top20 = pd.concat(picks, ignore_index=True)
sub = top20[top20["sealed"] < 0.5].copy()
sub["ub"] = (sub["gap"] >= 0.97 * sub["lim"]).astype(float)


L = ["=" * 104,
     "堆 B（10 日涨幅前 20 ∩ 当日未封板）分组归因｜板块感知口径",
     "=" * 104,
     "样本 %d 行｜%d 只｜%d 日｜读盘+计算 %.0fs" % (len(ev), ev["code"].nunique(),
                                            ev["date"].nunique(), time.time() - t0)]


def cl(g, col="cc"):
    d = g.groupby("date")[col].mean().dropna()
    if len(d) < 3:
        return float("nan"), float("nan"), 0
    m, sd = d.mean(), d.std(ddof=1)
    return m, (m / (sd / np.sqrt(len(d))) if sd > 0 else float("nan")), len(d)


ma, ta, da = cl(top20)
mb, tb, db = cl(sub)
mc, tc, _ = cl(ev)
L.append("\n前 20（含封板）N=%d：收盘买 T+1 %+.2f%%（t=%.2f，%d 日）" % (len(top20), ma, ta, da))
L.append("堆 B（未封板）N=%d：收盘买 **%+.2f%%**（t=%.2f，%d 日）｜次日开盘买 %+.2f%%"
         % (len(sub), mb, tb, db, cl(sub, "oc")[0]))
L.append("全市场基准：收盘买 T+1 %+.2f%%（t=%.2f）" % (mc, tc))
L.append("堆 B 次日跳空均值 %+.2f%%｜开盘即涨停（买不到）%.1f%%"
         % (sub["gap"].mean(), 100 * sub["ub"].mean()))


def table(col, title, order=None, minsize=100):
    L.append("\n" + "-" * 104)
    L.append("### %s" % title)
    L.append("%-12s %7s %10s %8s %10s %8s %9s %8s"
             % ("分组", "N", "收盘买", "t", "开盘买", "t", "次日跳空", "买不到%"))
    for v in (order or list(sub[col].dropna().unique())):
        g = sub[sub[col] == v]
        if len(g) < minsize:
            continue
        a, at, _ = cl(g)
        b, bt, _ = cl(g, "oc")
        L.append("%-12s %7d %+9.2f%% %8.2f %+9.2f%% %8.2f %+8.2f%% %7.1f%%"
                 % (v, len(g), a, at, b, bt, g["gap"].mean(), 100 * g["ub"].mean()))


table("amt_tier", "按当日成交额三分位（低→高）", ["低", "中", "高"])
table("bd", "按板块", ["主板", "创业板", "科创板", "北交所"])
table("senti_tier", "按当日全市场涨幅中位数（情绪代理）", ["弱", "中", "强"])
table("lu_tier", "按近 20 日封板次数", ["0 次", "1~2 次", "≥3 次"])

L.append("\n" + "-" * 104)
L.append("### 按行业（THS 一级，样本 ≥150 的 Top12）")
L.append("%-12s %7s %10s %8s %10s %8s %9s" % ("行业", "N", "收盘买", "t", "开盘买", "t", "次日跳空"))
cnt = sub["ind"].value_counts()
for ind, n in cnt[cnt >= 150].head(12).items():
    g = sub[sub["ind"] == ind]
    a, at, _ = cl(g)
    b, bt, _ = cl(g, "oc")
    L.append("%-12s %7d %+9.2f%% %8.2f %+9.2f%% %8.2f %+8.2f%%"
             % (ind, len(g), a, at, b, bt, g["gap"].mean()))

L.append("\n" + "-" * 104)
L.append("### 分布诊断（判断是否一字板堆积）")
for tier in ("低", "中", "高"):
    g = sub[sub["amt_tier"] == tier]
    if len(g) < 20:
        continue
    L.append("%s：成交额中位 %.0f 万｜T+1 中位 %+.2f%%｜P10 %+.2f%%｜P90 %+.2f%%｜≥+9%% 占 %.1f%%"
             % (tier, g["amt"].median() / 1e4, g["cc"].median(), g["cc"].quantile(.1),
                g["cc"].quantile(.9), 100 * (g["cc"] >= 9).mean()))

ok = sub[sub["ub"] < 0.5]
L.append("\n### 仅保留「次日开盘可成交」（剔除开盘即涨停）N=%d（%.1f%%）"
         % (len(ok), 100 * len(ok) / len(sub)))
for nm, g in [("全体", ok)] + [(t, ok[ok["amt_tier"] == t]) for t in ("低", "中", "高")]:
    if len(g) < 20:
        continue
    a, at, _ = cl(g)
    b, bt, _ = cl(g, "oc")
    L.append("  %-4s N=%6d｜收盘买 %+.2f%%（t=%.2f）｜开盘买 %+.2f%%（t=%.2f）"
             % (nm, len(g), a, at, b, bt))

OUT.write_text("\n".join(L), encoding="utf-8")
print("done ->", OUT)
