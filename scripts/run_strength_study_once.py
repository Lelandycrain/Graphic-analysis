"""I4 验证：板块相对强度（RS）与趋势，到底是"动量"还是"反转"？

四个问题：
  A) RS（差值法 20 日）分档 → 未来 5/20 日**超额**收益：强势继续还是回归？
  B) 均线多头（close>MA20>MA60）→ 未来超额
  C) **横截面选最强**（每日按 RS_20 排名，top2 vs bottom2）→ 未来超额
  D) RS × 拥挤度（I2）2×2 交互：强势+不拥挤 是否最优？

口径：
  * RS = 板块 20 日收益 − 基准 20 日收益（差值法）；另算比值线分位
  * 标签 = T+1 起的 20 日**超额**收益（板块 − 基准）
  * 基准 = 上证指数（与 I3 一致）
输出：output/strength_study_report.txt
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.factors.sector_strength import (  # noqa: E402
    rs_line,
    rs_percentile,
)
from src.research.macro_regime_study import permutation_p, welch_t  # noqa: E402

END = os.environ.get("SS_END", "20261120")
PERM = int(os.environ.get("SS_PERM", "500"))
INDUSTRIES = ("钢铁", "工业金属", "化学制品", "建筑材料", "电池", "光伏设备",
              "半导体", "汽车整车")

t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "strength_study_report.txt"
tmp = out_dir / "strength_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def load_ind(name: str) -> pd.DataFrame:
    cache = ROOT / "data" / "cache" / f"ths_ind_{name}.pkl"
    if not cache.exists():
        return pd.DataFrame()
    try:
        d = pd.read_pickle(cache)
        return d.dropna(subset=["close"]) if "close" in d.columns else pd.DataFrame()
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


import akshare as ak  # noqa: E402

say("[1/4] 取上证基准…")
idx = ak.stock_zh_index_daily(symbol="sh000001")
bench = pd.DataFrame({
    "date": pd.to_datetime(idx["date"], errors="coerce"),
    "close": pd.to_numeric(idx["close"], errors="coerce"),
}).dropna().set_index("date").sort_index()["close"]
say(f"      {len(bench)} 日")

say("[2/4] 组装 8 行业面板…")
frames = {}
for name in INDUSTRIES:
    d = load_ind(name)
    if d.empty:
        say(f"      {name}: 缺失")
        continue
    close = pd.to_numeric(d["close"], errors="coerce").dropna()
    amt = pd.to_numeric(d["amount"], errors="coerce") if "amount" in d.columns else None
    b = bench.reindex(bench.index.union(close.index)).sort_index().ffill().reindex(close.index)
    rs = rs_line(close, bench)
    rows = pd.DataFrame({
        "close": close,
        "amount": amt,
        "rs_20": (close / close.shift(20) - 1) - (b / b.shift(20) - 1),
        "rs_pct": rs_percentile(rs, 60),
        "excess_fwd5": (close.shift(-6) / close.shift(-1) - 1) - (b.shift(-6) / b.shift(-1) - 1),
        "excess_fwd20": (close.shift(-21) / close.shift(-1) - 1) - (b.shift(-21) / b.shift(-1) - 1),
        "fwd5": close.shift(-6) / close.shift(-1) - 1,
        "fwd20": close.shift(-21) / close.shift(-1) - 1,
    })
    ma20 = close.rolling(20).mean()
    ma60 = close.rolling(60).mean()
    rows["ma_bull"] = (close > ma20) & (close > ma60) & (ma20 > ma60)
    rows["att"] = (amt / amt.rolling(250, min_periods=20).mean()) if amt is not None else np.nan
    rows["industry"] = name
    frames[name] = rows.dropna(subset=["rs_20"])
    say(f"      {name}: {len(rows)} 日")

if not frames:
    say("无数据，退出")
    sys.exit(1)

pooled = pd.concat(frames.values())
say(f"[3/4] 汇总 {len(frames)} 行业 / {len(pooled)} 观测")

lines = ["=" * 84, "I4 相对强度与趋势验证", "=" * 84]
lines.append(f"样本：{len(frames)} 个行业 / {len(pooled)} 观测"
             f"（{pooled.index.min():%Y-%m-%d}~{pooled.index.max():%Y-%m-%d}）")
lines.append("RS = 板块 20 日收益 − 上证 20 日收益（差值法）；标签 = T+1 起的**超额**收益")

# A) RS 分档
lines.append("\n### A) RS_20 分档 → 未来超额收益（**动量还是反转**）")
for h, col in ((5, "excess_fwd5"), (20, "excess_fwd20")):
    q = pooled.dropna(subset=["rs_20", col]).copy()
    q["bucket"] = pd.qcut(q["rs_20"], 5, labels=["Q1最弱", "Q2", "Q3", "Q4", "Q5最强"],
                          duplicates="drop")
    g = q.groupby("bucket", observed=True)[col].agg(["mean", "count"])
    lines.append(f"\nT+{h} 超额（按 RS_20 五分组）：")
    lines.append(g.round(4).to_string())
    top = q.loc[q["bucket"] == "Q5最强", col]
    bot = q.loc[q["bucket"] == "Q1最弱", col]
    if len(top) > 20 and len(bot) > 20:
        lines.append(f"  最强−最弱 = {top.mean() - bot.mean():+.2%}"
                     f" | t={welch_t(top.to_numpy(), bot.to_numpy()):.2f}"
                     f" p={permutation_p(top.to_numpy(), bot.to_numpy(), n_perm=PERM):.4f}")
        verdict = ("**动量有效**（强者更强）" if top.mean() > bot.mean()
                   else "**反转有效**（弱者反弹）")
        lines.append(f"  → {verdict}")

# B) 均线多头
lines.append("\n### B) 均线多头（close>MA20>MA60）→ 未来超额")
for h, col in ((5, "excess_fwd5"), (20, "excess_fwd20")):
    q = pooled.dropna(subset=["ma_bull", col])
    a = q.loc[q["ma_bull"] == True, col].to_numpy()   # noqa: E712
    b = q.loc[q["ma_bull"] == False, col].to_numpy()  # noqa: E712
    if len(a) > 20 and len(b) > 20:
        lines.append(f"  T+{h}: 多头 {a.mean():+.2%}（n={len(a)}，胜率 {(a > 0).mean():.1%}） vs "
                     f"非多头 {b.mean():+.2%}（n={len(b)}）| 差 {a.mean()-b.mean():+.2%} "
                     f"t={welch_t(a, b):.2f} p={permutation_p(a, b, n_perm=PERM):.4f}")

# C) 横截面选最强
lines.append("\n### C) 横截面：每日选 RS_20 最强 top2 vs 最弱 bottom2")
rows_c = []
for day, g in pooled.groupby(level=0):
    g2 = g.dropna(subset=["rs_20", "excess_fwd20"])
    if len(g2) < 6:
        continue
    rk = g2["rs_20"].rank(ascending=False)
    top = g2.loc[rk <= 2, "excess_fwd20"].mean()
    bot = g2.loc[rk > len(g2) - 2, "excess_fwd20"].mean()
    rows_c.append({"date": day, "top2": top, "bot2": bot})
cd = pd.DataFrame(rows_c).set_index("date").dropna()
if len(cd) > 50:
    lines.append(f"  n={len(cd)} 个交易日")
    lines.append(f"  top2 平均超额 = {cd['top2'].mean():+.2%}（胜率 {(cd['top2'] > 0).mean():.1%}）")
    lines.append(f"  bot2 平均超额 = {cd['bot2'].mean():+.2%}（胜率 {(cd['bot2'] > 0).mean():.1%}）")
    diff = (cd["top2"] - cd["bot2"]).dropna().to_numpy()
    zeros = np.zeros(len(diff))
    lines.append(f"  多空差 = {diff.mean():+.2%} | t={welch_t(diff, zeros):.2f} "
                 f"p={permutation_p(diff, zeros, n_perm=PERM):.4f}")
else:
    lines.append("  （样本不足）")

# C2) 均线多头的**横截面**检验（关键：区分"时间效应"与"选板块能力"）
lines.append("\n### C2) 均线多头的横截面检验（同一天内多头 vs 非多头）")
rows_d = []
for day, g in pooled.groupby(level=0):
    g2 = g.dropna(subset=["ma_bull", "excess_fwd20"])
    a = g2.loc[g2["ma_bull"] == True, "excess_fwd20"]   # noqa: E712
    b = g2.loc[g2["ma_bull"] == False, "excess_fwd20"]  # noqa: E712
    if len(a) >= 1 and len(b) >= 1:
        rows_d.append({"date": day, "diff": float(a.mean() - b.mean())})
dd = pd.DataFrame(rows_d).set_index("date").dropna()
if len(dd) > 50:
    arr = dd["diff"].to_numpy()
    zeros = np.zeros(len(arr))
    lines.append(f"  n={len(dd)} 个交易日；**日均多空差 = {arr.mean():+.2%}**"
                 f"（胜率 {(arr > 0).mean():.1%}）")
    lines.append(f"  t={welch_t(arr, zeros):.2f} p={permutation_p(arr, zeros, n_perm=PERM):.4f}")
    lines.append("  → 若此处不显著，说明 B 段的有效性主要来自**时间维度**，不能用于选板块")
else:
    lines.append("  （样本不足）")


# D) RS × 拥挤度
lines.append("\n### D) RS 强弱 × 拥挤度高低 2×2（与 I2 的交互）")
q = pooled.dropna(subset=["rs_20", "att", "excess_fwd20"]).copy()
q["rs_hi"] = q["rs_20"] > q["rs_20"].median()
q["att_hi"] = q["att"] >= 2.5
tab = q.groupby(["rs_hi", "att_hi"])["excess_fwd20"].agg(["mean", "count"]).round(4)
lines.append(tab.to_string())
cells = q.groupby(["rs_hi", "att_hi"])["excess_fwd20"].mean()
if (True, False) in cells.index and (False, False) in cells.index:
    lines.append(f"\n  · 强RS + 不拥挤 = {cells[(True, False)]:+.2%}")
    lines.append(f"  · 强RS + 拥挤   = {cells.get((True, True), float('nan')):+.2%}")
    lines.append(f"  · 弱RS + 不拥挤 = {cells[(False, False)]:+.2%}")

say(f"[4/4] 耗时 {time.time() - t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("STRENGTH_REPORT_READY", flush=True)

