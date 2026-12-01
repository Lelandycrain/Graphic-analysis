"""全市场横截面检验：每日按 **10 日 / 30 日涨幅降序取前 20**，看未来 1/3/5 日收益。

为什么要它：12.3.3.1 的旧检验只在「当日涨停股」内部排序（样本窄），
本脚本改为**全市场**（当日所有有数据的股票）横截面排序，回答：
    「按涨幅降序取最强的前 20 只」是否真能跑赢市场？

口径：
  * 涨幅：ret10 = close/close.shift(10) − 1；ret30 同理（个股自身交易日）
  * 每日横截面：剔除当日无数据/停牌；**取前 20 名**（并同时报告前 1%、前 5% 作对照）
  * 收益：r_h = close[D+h]/close[D] − 1；**按日 cluster** 求 t
  * 基准：同日全样本等权均值（同一批股票，同样的可得性）
  * 剔除 |r|>100% 的除权/退市跳变行

用法：py run_momentum_top_study.py [N股票]
输出：output/momentum_top_study_report.txt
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

N = int(sys.argv[1]) if len(sys.argv) > 1 else 0
OUT = ROOT / "output" / "momentum_top_study_report.txt"
CACHE = ROOT / "data" / "cache" / "bulk_hist"
HS = (1, 3, 5)
TOPK = (20,)

listing = {}
for fn in os.listdir(CACHE):
    if fn.endswith(".pkl"):
        listing.setdefault(fn.split("_")[0].split(".")[0], []).append(fn)
codes = sorted(listing)
if N and N < len(codes):
    step = len(codes) / float(N)
    codes = [codes[int(i * step)] for i in range(N)]

t0 = time.time()
frames = []
n_ok = 0
for c in codes:
    parts = []
    for fn in listing[c]:
        try:
            x = pd.read_pickle(CACHE / fn)
            if x is not None and not x.empty:
                parts.append(x[["date", "close", "pct_chg"]])
        except Exception:  # noqa: BLE001
            continue
    if not parts:
        continue
    d = pd.concat(parts, ignore_index=True)
    d["date"] = pd.to_datetime(d["date"])
    d = d.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
    # 只要 2024-01 之后（偏离值/新规之后），减少无关历史
    d = d[d["date"] >= pd.Timestamp("2024-01-01")]
    if len(d) < 45:
        continue
    close = pd.to_numeric(d["close"], errors="coerce")
    f = pd.DataFrame({"date": d["date"], "code": c,
                      "pct": pd.to_numeric(d["pct_chg"], errors="coerce"),
                      "ret10": (close / close.shift(10) - 1) * 100,
                      "ret30": (close / close.shift(30) - 1) * 100})
    for h in HS:
        f[f"r{h}"] = ((close.shift(-h) / close - 1) * 100).to_numpy()
    bad = np.zeros(len(f), dtype=bool)
    for h in HS:
        bad |= (f[f"r{h}"].abs() > 100).fillna(False).to_numpy()
    f = f[~bad]
    if f.empty:
        continue
    frames.append(f)
    n_ok += 1

lines = ["=" * 96,
         "全市场横截面：按 10/30 日涨幅降序取前 20（2024-01 之后）",
         "=" * 96,
         "可用股票 %d 只（读盘+计算 %.0fs）" % (n_ok, time.time() - t0)]
if not frames:
    OUT.write_text("\n".join(lines + ["无样本"]), encoding="utf-8")
    sys.exit(0)
ev = pd.concat(frames, ignore_index=True)
lines.append("样本 %d 行｜交易日 %d｜区间 %s ~ %s"
             % (len(ev), ev["date"].nunique(), str(ev["date"].min())[:10],
                str(ev["date"].max())[:10]))
lines.append("每日可用股票中位数：%d" % int(ev.groupby("date")["code"].nunique().median()))


def stats(s):
    s = pd.to_numeric(s, errors="coerce").dropna()
    if s.empty:
        return {}
    return {"n": len(s), "mean": float(s.mean()), "wr": float((s > 0).mean())}


def cluster_daily(daily: pd.Series):
    d = pd.to_numeric(daily, errors="coerce").dropna()
    if len(d) < 3:
        return {}
    m, sd = float(d.mean()), float(d.std(ddof=1))
    return {"days": len(d), "m": m, "t": (m / (sd / np.sqrt(len(d)))) if sd > 0 else float("nan")}


# 基准：每日全样本等权
base = {}
for h in HS:
    dm = ev.groupby("date")[f"r{h}"].mean()
    base[h] = cluster_daily(dm)
lines.append("\n基准（每日全样本等权）：T+1 %+.2f%%｜T+3 %+.2f%%｜T+5 %+.2f%%"
             % (base[1]["m"], base[3]["m"], base[5]["m"]))


def portfolio(col: str, k: int, tag: str):
    """每日按 col 降序取前 k 只 → 组合（等权），按日 cluster。"""
    picks = []
    for d, g in ev.groupby("date"):
        g = g[g[col].notna()]
        if len(g) < max(20, k + 5):
            continue
        picks.append(g.nlargest(k, col))
    if not picks:
        lines.append("  %s：样本不足" % tag)
        return
    sub = pd.concat(picks, ignore_index=True)
    lines.append("\n### %s（每日取前 %d，N=%d 行，%d 日）" % (tag, k, len(sub), sub["date"].nunique()))
    lines.append("%-6s %9s %9s %8s %9s" % ("持有", "组合均值", "超额 vs 全市场", "胜率", "cluster t"))
    for h in HS:
        dm = sub.groupby("date")[f"r{h}"].mean()
        cl = cluster_daily(dm)
        ex = cl.get("m", float("nan")) - base[h]["m"]
        lines.append("T+%-4d %+8.2f%% %+8.2f%% %7.1f%% %9.2f"
                     % (h, cl.get("m", float("nan")), ex,
                        100 * float((sub[f"r{h}"] > 0).mean()), cl.get("t", float("nan"))))
    # 结构：这些票当日是不是涨停/大涨
    lines.append("  当日涨幅分布：≥9.8%% 占 %.0f%%｜≥5%% 占 %.0f%%｜中位 %+.2f%%"
                 % (100 * (sub["pct"] >= 9.8).mean(), 100 * (sub["pct"] >= 5).mean(),
                    float(sub["pct"].median())))
    # 剔除涨停后（避免"涨停买不进"的偏差）
    sub2 = sub[sub["pct"] < 9.8]
    if len(sub2):
        for h in (1,):
            dm2 = sub2.groupby("date")[f"r{h}"].mean()
            cl2 = cluster_daily(dm2)
            lines.append("  剔除当日涨停后：T+1 %+.2f%%（N=%d，t=%.2f）"
                         % (cl2.get("m", float("nan")), len(sub2), cl2.get("t", float("nan"))))


for k in TOPK:
    portfolio("ret10", k, "按 **10 日涨幅** 降序取前 20")
    portfolio("ret30", k, "按 **30 日涨幅** 降序取前 20")

# 对照：前 1% / 前 5%（广度足够时）
nmed = int(ev.groupby("date")["code"].nunique().median())
for pct in (0.01, 0.05):
    k = max(1, int(nmed * pct))
    portfolio("ret30", k, "按 **30 日涨幅** 降序取前 %.0f%%（≈%d 只）" % (100 * pct, k))

# 反向对照：后 20（最弱）
lines.append("\n### 对照：按 30 日涨幅 **升序**取前 20（最弱）")
weak = []
for d, g in ev.groupby("date"):
    g = g[g["ret30"].notna()]
    if len(g) < 25:
        continue
    weak.append(g.nsmallest(20, "ret30"))
if weak:
    w = pd.concat(weak, ignore_index=True)
    for h in (1, 3, 5):
        dm = w.groupby("date")[f"r{h}"].mean()
        cl = cluster_daily(dm)
        lines.append("T+%-4d %+8.2f%%（超额 %+.2f%%，胜率 %.1f%%，t=%.2f）"
                     % (h, cl.get("m", float("nan")), cl.get("m", float("nan")) - base[h]["m"],
                        100 * float((w[f"r{h}"] > 0).mean()), cl.get("t", float("nan"))))

OUT.write_text("\n".join(lines), encoding="utf-8")
print("done ->", OUT)
