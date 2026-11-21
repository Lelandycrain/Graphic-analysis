"""M5 时间日历验证：长假 / 交割日 / 财报窗口 / 解禁。

口径纪律：
  * 指数收益 = sh000001 日收益（Sina，1990–2026）
  * 长假从交易日历**自动推导**（不手工维护）
  * 解禁：用东财明细里"占解禁前流通市值比例"（解禁前数月即公告，可提前知道）
    预测"解禁后 20 日涨跌幅"（未来），检验"高比例解禁 = 抛压"是否成立
输出：output/calendar_study_report.txt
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

from src.factors.calendar_m5 import (  # noqa: E402
    fetch_unlock_detail,
    find_long_holidays,
    load_trade_dates,
    nth_weekday,
    unlock_ratio_column,
)
from src.research.macro_regime_study import permutation_p, welch_t  # noqa: E402

PERM = int(os.environ.get("CS_PERM", "500"))
t0 = time.time()
out_dir = ROOT / "output"
report = out_dir / "calendar_study_report.txt"
tmp = out_dir / "calendar_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def stat(name, a, b, fmt="%.4f%%"):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if len(a) < 2 or len(b) < 2:
        return f"  {name}: 样本不足 (n={len(a)}/{len(b)})"
    t = welch_t(a, b)
    p = permutation_p(a, b, n_perm=PERM)
    return (f"  {name}: {fmt % a.mean()} (n={len(a)}, 胜率 {(a > 0).mean():.1%}) vs "
            f"{fmt % b.mean()} (n={len(b)}, 胜率 {(b > 0).mean():.1%}) | "
            f"差 {fmt % (a.mean() - b.mean())} t={t:.2f} p={p:.4f}")


# 1) 交易日历
cal = load_trade_dates()
say(f"[1/4] 交易日历 {len(cal)} 个交易日 {cal.min():%Y-%m-%d} ~ {cal.max():%Y-%m-%d}")
hol = find_long_holidays(dates=cal)
say(f"      自动推导停市段 {len(hol)} 个；最近 8 个：")
for _, r in hol.tail(8).iterrows():
    say(f"        {r['start']:%Y-%m-%d} ~ {r['end']:%Y-%m-%d} {r['name']} "
        f"停市 {int(r['n_missing'])} 个工作日 ({r['size']})")

# 2) 指数
import akshare as ak  # noqa: E402

d = ak.stock_zh_index_daily(symbol=os.environ.get("CS_INDEX", "sh000001"))
d["date"] = pd.to_datetime(d["date"])
d = d.set_index("date").sort_index()
close = pd.to_numeric(d["close"], errors="coerce")
ret_all = close.pct_change()
ret = ret_all[ret_all.index.isin(set(cal))]
say(f"[2/4] 指数 {ret.index.min():%Y-%m-%d} ~ {ret.index.max():%Y-%m-%d}，{len(ret)} 日")

lines = ["=" * 78, "M5 时间日历验证", "=" * 78]
lines.append("口径：指数日收益；长假由交易日历缺口自动推导")

# 3) 长假效应
lines.append("\n### A) 长假效应（指数，节前/节后 vs 全年基准）")
pre_rows, post_rows = [], []
for _, r in hol.iterrows():
    start, end = pd.Timestamp(r["start"]), pd.Timestamp(r["end"])
    before = cal[cal < start]
    after = cal[cal > end]
    if len(before) >= 5:
        seg = before[-5:]
        pre_rows.append({"name": r["name"], "year": start.year,
                         "pre5": float((1 + ret.reindex(seg).fillna(0)).prod() - 1),
                         "pre1": float(ret.get(seg[-1], np.nan))})
    if len(after) >= 5:
        seg = after[:5]
        post_rows.append({"name": r["name"], "year": start.year,
                          "post1": float(ret.get(seg[0], np.nan)),
                          "post5": float((1 + ret.reindex(seg).fillna(0)).prod() - 1)})
pre = pd.DataFrame(pre_rows).dropna(subset=["pre5"])
post = pd.DataFrame(post_rows).dropna(subset=["post5"])
base = ret.dropna()

# 正确的基准：全部滚动 5 日累计收益（剔除与节前/节后窗口重叠的部分）
roll5 = (1 + base).rolling(5).apply(np.prod, raw=True) - 1
roll5 = roll5.dropna()
pre_mask = set()
for _, r in hol.iterrows():
    start = pd.Timestamp(r["start"])
    seg = cal[cal < start][-5:]
    pre_mask.update(seg)
post_mask = set()
for _, r in hol.iterrows():
    end = pd.Timestamp(r["end"])
    seg = cal[cal > end][:5]
    post_mask.update(seg)
roll_pre_ex = roll5[[x not in pre_mask for x in roll5.index]]
roll_post_ex = roll5[[x not in post_mask for x in roll5.index]]

if not pre.empty:
    lines.append(f"节前 5 日累计：均值 {pre['pre5'].mean():+.2%}（n={len(pre)}，"
                 f"胜率 {(pre['pre5'] > 0).mean():.1%}）")
    lines.append(f"节前最后 1 日：均值 {pre['pre1'].mean():+.3%}"
                 f"（n={int(pre['pre1'].notna().sum())}，胜率 {(pre['pre1'] > 0).mean():.1%}）")
    lines.append(stat("  节前5日 vs 其他5日窗口", pre["pre5"].to_numpy(),
                      roll_pre_ex.to_numpy()))
    lines.append(stat("  节前最后1日 vs 其他交易日", pre["pre1"].dropna().to_numpy(),
                      base[[x not in pre_mask for x in base.index]].to_numpy()))
    lines.append("  按节日：\n" + pre.groupby("name")["pre5"].agg(["mean", "count"]).round(4).to_string())
if not post.empty:
    lines.append(f"\n节后 5 日累计：均值 {post['post5'].mean():+.2%}（n={len(post)}，"
                 f"胜率 {(post['post5'] > 0).mean():.1%}）")
    lines.append(f"节后首日：均值 {post['post1'].mean():+.3%}"
                 f"（n={int(post['post1'].notna().sum())}，胜率 {(post['post1'] > 0).mean():.1%}）")
    lines.append(stat("  节后5日 vs 其他5日窗口", post["post5"].to_numpy(),
                      roll_post_ex.to_numpy()))
    lines.append(stat("  节后首日 vs 其他交易日", post["post1"].dropna().to_numpy(),
                      base[[x not in post_mask for x in base.index]].to_numpy()))
    lines.append("  按节日：\n" + post.groupby("name")["post5"].agg(["mean", "count"]).round(4).to_string())


# 4) 交割日 / 财报窗口
lines.append("\n### B) 交割日与财报窗口（指数）")
years = sorted({x.year for x in ret.index})
fut_days, opt_days = set(), set()
for y in years:
    for m in range(1, 13):
        fut_days.add(nth_weekday(y, m, 4, 3))
        opt_days.add(nth_weekday(y, m, 2, 4))
idx = ret.index
is_fut = pd.Series([x in fut_days for x in idx], index=idx)
is_opt = pd.Series([x in opt_days for x in idx], index=idx)
absret = ret.abs()
lines.append(stat("期货交割日 绝对波动", absret[is_fut].dropna().to_numpy(),
                  absret[~is_fut].dropna().to_numpy()))
lines.append(stat("期权到期日 绝对波动", absret[is_opt].dropna().to_numpy(),
                  absret[~is_opt].dropna().to_numpy()))
lines.append(stat("期货交割日 收益", ret[is_fut].dropna().to_numpy(),
                  ret[~is_fut].dropna().to_numpy()))

peak_days = set()
for y in years:
    for md in ((4, 30), (8, 31), (10, 31)):
        dl = pd.Timestamp(year=y, month=md[0], day=md[1])
        sub = cal[cal <= dl][-5:]
        peak_days.update(sub)
is_peak = pd.Series([x in peak_days for x in idx], index=idx)
lines.append(stat("财报截止前5日 收益", ret[is_peak].dropna().to_numpy(),
                  ret[~is_peak].dropna().to_numpy()))
lines.append(stat("财报截止前5日 绝对波动", absret[is_peak].dropna().to_numpy(),
                  absret[~is_peak].dropna().to_numpy()))

# 5) 解禁效应
lines.append("\n### C) 解禁效应（个股，解禁比例 → 解禁后 20 日收益）")
start_d = os.environ.get("CS_UNLOCK_START", "20240101")
end_d = os.environ.get("CS_UNLOCK_END", "20261120")
cache = ROOT / "data" / "cache" / f"unlock_detail_{start_d}_{end_d}.pkl"
unl = None
if cache.exists() and os.environ.get("CS_REFRESH", "0") != "1":
    try:
        unl = pd.read_pickle(cache)
    except Exception:  # noqa: BLE001
        unl = None
if unl is None:
    frames = []
    cur = pd.Timestamp(start_d)
    endt = pd.Timestamp(end_d)
    while cur <= endt:
        seg_end = min(cur + pd.offsets.MonthEnd(0), endt)
        df = fetch_unlock_detail(cur.strftime("%Y%m%d"), seg_end.strftime("%Y%m%d"))
        if df is not None and not df.empty:
            frames.append(df)
        cur = seg_end + pd.Timedelta(days=1)
    unl = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if not unl.empty:
        unl.to_pickle(cache)
say(f"[3/4] 解禁明细 {0 if unl is None else len(unl)} 条")
if unl is not None and not unl.empty:
    ratio_col = unlock_ratio_column(unl)
    post_col = next((c for c in unl.columns if "解禁后" in str(c)), None)
    pre_col = next((c for c in unl.columns if "解禁前" in str(c)), None)
    lines.append(f"  列：比例={ratio_col} / 前={pre_col} / 后={post_col}")
    if ratio_col and post_col:
        x = pd.DataFrame({
            "ratio": pd.to_numeric(unl[ratio_col], errors="coerce"),
            "after20": pd.to_numeric(unl[post_col], errors="coerce"),
        }).dropna()
        lines.append(f"  样本 {len(x)} 条；解禁比例分位 50/80/95 = "
                     f"{x['ratio'].quantile(0.5):.4f} / {x['ratio'].quantile(0.8):.4f} / "
                     f"{x['ratio'].quantile(0.95):.4f}")
        for thr in (0.01, 0.03, 0.10):
            big = x[x["ratio"] >= thr]["after20"].to_numpy()
            small = x[x["ratio"] < thr]["after20"].to_numpy()
            lines.append(stat(f"  比例≥{thr:.0%} 解禁后20日", big, small, fmt="%.2f%%"))
        x["q"] = pd.qcut(x["ratio"], 5, labels=False, duplicates="drop")
        g = x.groupby("q")["after20"].agg(["mean", "count"])
        lines.append("  按比例五分组（解禁后 20 日平均涨跌 %）：\n" + g.round(2).to_string())
        lines.append(f"  corr(解禁比例, 解禁后20日) = {x['ratio'].corr(x['after20']):+.3f}")

say(f"[4/4] 耗时 {time.time()-t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("CALENDAR_REPORT_READY", flush=True)


