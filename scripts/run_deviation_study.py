"""10/30 日偏离值分档 × 次日/T+3/T+5 收益（强势股「红线试探」检验）。

问题：文档 12.3.3 把偏离值红线当**风控**（≥90% 禁开仓、≥100% 严重异动）。
      但实务上它还能当**选股线索**：贴近红线未越线的强势股是否更好？
      本脚本检验：**当日涨停股**按「红线占比」分档后，未来 1/3/5 日收益是否有单调性。

口径：
  * 偏离值 = 区间涨跌幅相减（交易所口径，含复利），与 `risk_filter` 同口径
    指数按市场日历 ffill（停牌视为 0 涨幅）
  * 红线占比 ratio = max(dev10/阈值10, dev30/阈值30)；北交所 150%/300%
  * 强势样本 = 当日涨幅 ≥ 9.8%（近似涨停）
  * 收益 = close[D+h]/close[D] − 1；**按日 cluster** 求 t
  * 剔除 |r| > 100% 的除权/退市跳变行

用法：py run_deviation_study.py [N]
输出：output/deviation_study_report.txt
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

from src.data.cleaner import standardize_daily  # noqa: E402
from src.utils import get_board  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 600
OUT = ROOT / "output" / "deviation_study_report.txt"
CACHE = ROOT / "data" / "cache" / "bulk_hist"
IDX_DIR = ROOT / "data" / "cache" / "index_dev"
HS = (1, 3, 5)
BENCH = {"sh_main": "000002", "sz_main": "399107", "chinext": "399102",
         "star": "000688", "bse": "899050"}
TH10 = {"bse": 1.50}
TH30 = {"bse": 3.00}

man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]

listing = {}
for fn in os.listdir(CACHE):
    if fn.endswith(".pkl"):
        listing.setdefault(fn.split("_")[0].split(".")[0], []).append(fn)

# N<=0 或 N 超过可得股票数 → 全量
if N <= 0 or N >= len(listing):
    codes = sorted(listing)
else:
    pool = [c for c in codes if c in listing] or sorted(listing)
    if len(pool) > N:
        step = len(pool) / float(N)
        codes = [pool[int(i * step)] for i in range(N)]
    else:
        codes = pool

IDX = {}
for b, code in BENCH.items():
    p = IDX_DIR / ("%s.csv" % code)
    if p.exists():
        df = pd.read_csv(p, parse_dates=["date"])
        IDX[b] = df[["date", "close"]].rename(columns={"close": "ic"}).sort_values("date")

t0 = time.time()
rows, n_ok, n_drop, n_skip = [], 0, 0, 0
for c in codes:
    fs = sorted(listing.get(c, []))
    if not fs:
        continue
    b = get_board(c)
    idx = IDX.get(b)
    if idx is None or idx.empty:
        n_skip += 1
        continue
    try:
        parts = []
        for fn in fs:
            try:
                x = pd.read_pickle(CACHE / fn)
                if x is not None and not x.empty:
                    parts.append(x)
            except Exception:  # noqa: BLE001
                continue
        raw = pd.concat(parts, ignore_index=True) if parts else None
        if raw is not None:
            raw["date"] = pd.to_datetime(raw["date"])
            raw = raw.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
    except Exception:  # noqa: BLE001
        continue
    if raw is None or raw.empty:
        continue
    d = standardize_daily(raw)
    if d.empty or len(d) < 45:
        continue
    d = d.copy()
    d["date"] = pd.to_datetime(d["date"])
    close = pd.to_numeric(d["close"], errors="coerce")
    d = d.merge(idx, on="date", how="left")
    d["ic"] = d["ic"].ffill()
    if d["ic"].isna().all():
        continue
    dev10 = ((close / close.shift(10) - 1) - (d["ic"] / d["ic"].shift(10) - 1)) * 100
    dev30 = ((close / close.shift(30) - 1) - (d["ic"] / d["ic"].shift(30) - 1)) * 100
    pct = pd.to_numeric(d["pct_chg"], errors="coerce")
    block = pd.DataFrame({
        "date": d["date"], "code": c, "pct": pct, "dev10": dev10, "dev30": dev30,
        "th10": 100.0 * TH10.get(b, 1.0), "th30": 100.0 * TH30.get(b, 2.0),
    })
    for h in HS:
        block[f"r{h}"] = ((close.shift(-h) / close - 1) * 100).to_numpy()
    block = block[(block["pct"] >= 9.8) & block["dev10"].notna() & block["dev30"].notna()]
    if block.empty:
        continue
    bad = np.zeros(len(block), dtype=bool)
    for h in HS:
        bad |= (block[f"r{h}"].abs() > 100).fillna(False).to_numpy()
    n_drop += int(bad.sum())
    block = block[~bad]
    if block.empty:
        continue
    block["ratio"] = np.maximum(block["dev10"] / block["th10"], block["dev30"] / block["th30"])
    block["r10"] = block["dev10"] / block["th10"]
    block["r30"] = block["dev30"] / block["th30"]
    rows.append(block)
    n_ok += 1

lines = ["=" * 96,
         "偏离值「红线」分档 × 未来收益（当日涨停股，交易所区间口径）",
         "=" * 96,
         "样本：%d 只股票｜强势样本行 %d｜剔除跳变 %d｜无指数跳过 %d｜耗时 %.0fs"
         % (n_ok, sum(len(r) for r in rows), n_drop, n_skip, time.time() - t0)]
if not rows:
    OUT.write_text("\n".join(lines + ["无样本"]), encoding="utf-8")
    sys.exit(0)

ev = pd.concat(rows, ignore_index=True)
ev["date_ts"] = pd.to_datetime(ev["date"])
lines.append("区间：%s ~ %s｜交易日 %d"
             % (str(ev["date_ts"].min())[:10], str(ev["date_ts"].max())[:10], ev["date"].nunique()))


def stats(s):
    s = pd.to_numeric(s, errors="coerce").dropna()
    if s.empty:
        return {}
    win, lose = s[s > 0], s[s < 0]
    aw = float(win.mean()) if len(win) else 0.0
    al = float(lose.mean()) if len(lose) else 0.0
    return {"n": len(s), "mean": float(s.mean()), "wr": float((s > 0).mean()),
            "rr": (aw / abs(al)) if al else float("nan")}


def cluster(g, col):
    daily = g.groupby("date")[col].mean().dropna()
    if len(daily) < 3:
        return {}
    m, sd = float(daily.mean()), float(daily.std(ddof=1))
    return {"days": len(daily), "m": m,
            "t": (m / (sd / np.sqrt(len(daily)))) if sd > 0 else float("nan")}


BUCKETS = [(0, .5, "<50%"), (.5, .65, "50~65%"), (.65, .8, "65~80%"),
           (.8, .9, "80~90%"), (.9, 1.0, "90~100%"), (1.0, 99, "≥100%")]

B10 = [(0, .5, "<50%"), (.5, .6, "50~60%"), (.6, .7, "60~70%"), (.7, .8, "70~80%"),
       (.8, .9, "80~90%"), (.9, 1.0, "90~100%"), (1.0, 99, "≥100%")]
B30 = [(0, 1.0, "<100%"), (1.0, 1.2, "100~120%"), (1.2, 1.4, "120~140%"),
       (1.4, 1.6, "140~160%"), (1.6, 1.8, "160~180%"), (1.8, 2.0, "180~200%"),
       (2.0, 99, "≥200%")]


def table(col, tag, base, buckets=None):
    lines.append("\n" + "-" * 96)
    lines.append("### 按 %s 分档" % tag)
    lines.append("%-9s %6s %9s %9s %7s %9s %9s %9s"
                 % ("档位", "N", "T+1均值", "超额", "胜率", "cluster t", "T+3均值", "T+5均值"))
    for lo, hi, name in (buckets or BUCKETS):
        sub = ev[(ev[col] >= lo) & (ev[col] < hi)]
        if sub.empty:
            continue
        st1, cl1 = stats(sub["r1"]), cluster(sub, "r1")
        st3, st5 = stats(sub["r3"]), stats(sub["r5"])
        ex = st1["mean"] - base["mean"] if base else float("nan")
        lines.append("%-9s %6d %+8.2f%% %+8.2f%% %6.1f%% %9.2f %+8.2f%% %+8.2f%%"
                     % (name, st1["n"], st1["mean"], ex, 100 * st1["wr"],
                        cl1.get("t", float("nan")), st3["mean"], st5["mean"]))


base = stats(ev["r1"])
lines.append("\n基准（全部强势样本）：N=%d｜T+1 均值 %+.2f%%｜胜率 %.1f%%"
             % (base["n"], base["mean"], 100 * base["wr"]))
# 绝对偏离值分档（用户口径）
ev["d10"] = ev["dev10"] / 100.0
ev["d30"] = ev["dev30"] / 100.0
table("d10", "10 日偏离值（红线 100%）", base, B10)
table("d30", "30 日偏离值（红线 200%）", base, B30)

# 组合标记：A=10日≥80% / B=30日≥160%（只标注不剔除）
lines.append("\n" + "-" * 96)
lines.append("### 组合标记（只标注、不剔除）")
lines.append("%-28s %6s %9s %9s %7s %9s %9s %9s"
             % ("标记", "N", "T+1均值", "超额", "胜率", "cluster t", "T+3均值", "T+5均值"))
ev["flag"] = "无"
ev.loc[ev["d10"] >= 0.8, "flag"] = "10日≥80%"
ev.loc[ev["d30"] >= 1.6, "flag"] = "30日≥160%"
ev.loc[(ev["d10"] >= 0.8) & (ev["d30"] >= 1.6), "flag"] = "双达标"
ev.loc[(ev["d10"] >= 1.0) | (ev["d30"] >= 2.0), "flag"] = "越线(严重异动)"
for name in ("无", "10日≥80%", "30日≥160%", "双达标", "越线(严重异动)"):
    sub = ev[ev["flag"] == name]
    if sub.empty:
        continue
    st1, cl1 = stats(sub["r1"]), cluster(sub, "r1")
    st3, st5 = stats(sub["r3"]), stats(sub["r5"])
    lines.append("%-28s %6d %+8.2f%% %+8.2f%% %6.1f%% %9.2f %+8.2f%% %+8.2f%%"
                 % (name, st1["n"], st1["mean"], st1["mean"] - base["mean"],
                    100 * st1["wr"], cl1.get("t", float("nan")), st3["mean"], st5["mean"]))

# 横截面检验：每日按 dev30 降序取前 10%/20%（冰山冷热式选法）
lines.append("\n" + "-" * 96)
lines.append("### 横截面检验：每日按 **dev30 降序** 取前 10% / 20%（冰山冷热式选法）")
for q, lab in ((0.10, "前10%"), (0.20, "前20%")):
    rows_q = []
    for d, g in ev.groupby("date"):
        if len(g) < 8:
            continue
        k = max(1, int(len(g) * q))
        top = g.nlargest(k, "d30")
        rows_q.append(top)
    if not rows_q:
        lines.append("  %s：样本不足" % lab)
        continue
    sub = pd.concat(rows_q, ignore_index=True)
    st1, cl1 = stats(sub["r1"]), cluster(sub, "r1")
    st3, st5 = stats(sub["r3"]), stats(sub["r5"])
    lines.append("  %s：N=%-4d T+1=%+.2f%%（超额 %+.2f%%，胜率 %.1f%%，t=%.2f，%d 日）｜T+3=%+.2f%%｜T+5=%+.2f%%"
                 % (lab, st1["n"], st1["mean"], st1["mean"] - base["mean"],
                    100 * st1["wr"], cl1.get("t", float("nan")), cl1.get("days", 0),
                    st3["mean"], st5["mean"]))

for tag, s, e in (("2019-2023", "2019-01-01", "2023-12-31"),
                  ("2024-2026", "2024-01-01", "2026-11-30")):
    sub = ev[(ev["date_ts"] >= s) & (ev["date_ts"] <= e)]
    lines.append("\n" + "=" * 96)
    lines.append("## 样本期：%s（%d 行）" % (tag, len(sub)))
    if sub.empty:
        continue
    b2 = stats(sub["r1"])
    for lo, hi, name in BUCKETS:
        q = sub[(sub["ratio"] >= lo) & (sub["ratio"] < hi)]
        if q.empty:
            continue
        st1, cl1 = stats(q["r1"]), cluster(q, "r1")
        lines.append("  %-8s N=%-6d T+1=%+.2f%%（超额 %+.2f%%，胜率 %.1f%%，t=%.2f，%d 日）"
                     % (name, st1["n"], st1["mean"], st1["mean"] - b2["mean"],
                        100 * st1["wr"], cl1.get("t", float("nan")), cl1.get("days", 0)))

OUT.write_text("\n".join(lines), encoding="utf-8")
print("done ->", OUT)
