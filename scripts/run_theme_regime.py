"""F12 主线识别：2021 年以来持续 ≥3 个月的板块主线（月度超额口径）。

标签：code_industry.json 的 三级/二级/一级 全部当标签用（一只股票同时属于多个标签）
    这样"锂电池/电池/电力设备"都在候选里，靠成员重合度去重
口径：标签内等权日收益 -> 月度复利；超额 = 标签月收益 − 全A 等权月收益
主线段：连续 ≥3 个自然月、每月超额 > +3%（阈值/月数/最少成分可调）
另外输出：每月 Top5（去重）、主线起始月分布、持续月数分布
输出：output/theme_regime.txt
用法: py run_theme_regime.py [阈值=0.03] [最少月数=3] [最少成分=8]
"""
import json
import os
import sys
from collections import defaultdict

import numpy as np
import pandas as pd

TH = float(sys.argv[1]) if len(sys.argv) > 1 else 0.03
MIN_MONTHS = int(sys.argv[2]) if len(sys.argv) > 2 else 3
MIN_N = int(sys.argv[3]) if len(sys.argv) > 3 else 6
NSAMP = int(sys.argv[4]) if len(sys.argv) > 4 else 3000
START = "2021-01"

MANIFEST = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
STEP = max(1, len(MANIFEST) // NSAMP)
CODES = MANIFEST[::STEP]
IND = json.load(open("data/cache/code_industry.json", encoding="utf-8"))
NEW = "data/cache/bulk/{c}_20240101_20261106.pkl"
OLD = "data/cache/bulk_hist/{c}.pkl"
PROG = "data/_theme_progress.txt"


def pct_series(d):
    if d is None or len(d) == 0:
        return None
    date = pd.to_datetime(d["date"], errors="coerce")
    if "pct_chg" in d.columns:
        pct = pd.to_numeric(d["pct_chg"], errors="coerce")
    else:
        pct = pd.to_numeric(d["close"], errors="coerce").pct_change() * 100.0
    out = pd.DataFrame({"date": date, "pct": pct / 100.0})
    out = out.replace([np.inf, -np.inf], np.nan).dropna()
    out = out[out["pct"].abs() <= 0.31].drop_duplicates("date")
    if out.empty:
        return None
    return out.set_index("date")["pct"]


def load_series(code):
    """新旧两套缓存拼接成一只股票的日收益序列。"""
    frames = []
    for p in (NEW.format(c=code), OLD.format(c=code)):
        if not os.path.exists(p):
            continue
        try:
            s = pct_series(pd.read_pickle(p))
        except Exception:  # noqa: BLE001
            continue
        if s is not None and len(s) > 20:
            frames.append(s)
    if not frames:
        return None
    s = pd.concat(frames)
    return s[~s.index.duplicated(keep="last")]


# 1) 交易日历：用前 300 只取并集（A 股交易日是全市场共用的）
cal = set()
for code in CODES[:300]:
    s = load_series(code)
    if s is not None:
        cal |= set(s.index)
CAL = pd.DatetimeIndex(sorted(cal))
D = len(CAL)

# 2) 定长数组累加（比 Series.add 快一个量级）
acc_s, acc_c = {}, {}
members = defaultdict(set)


def ensure(tag):
    if tag not in acc_s:
        acc_s[tag] = np.zeros(D)
        acc_c[tag] = np.zeros(D)


loaded = 0
for i, code in enumerate(CODES):
    if i % 400 == 0:
        open(PROG, "w", encoding="utf-8").write(f"{i}/{len(CODES)} loaded={loaded}\n")
    s = load_series(code)
    if s is None:
        continue
    loaded += 1
    pos = CAL.get_indexer(s.index)
    ok = pos >= 0
    pos, vals = pos[ok], s.values[ok]
    for tag in ["全A"] + [t for t in (IND.get(code) or []) if t]:
        ensure(tag)
        acc_s[tag][pos] += vals
        acc_c[tag][pos] += 1.0
    for t in (IND.get(code) or []):
        if t:
            members[t].add(code)
    members["全A"].add(code)
open(PROG, "w", encoding="utf-8").write(f"DONE loaded={loaded}/{len(CODES)}\n")

sums = {t: pd.Series(acc_s[t], index=CAL) for t in acc_s}
cnts = {t: pd.Series(acc_c[t], index=CAL) for t in acc_c}


def daily_mean(t):
    return (sums[t] / cnts[t]).dropna()


def monthly(d):
    return (1.0 + d).groupby(d.index.to_period("M")).prod() - 1.0


TAGS = [t for t in sums if t != "全A" and len(members[t]) >= MIN_N]
mkt = monthly(daily_mean("全A"))
mret = {t: monthly(daily_mean(t)) for t in TAGS}


def find_runs(ex):
    """在月度超额序列上找"连续 N 个月超额 > TH"的段。"""
    runs, run, prev = [], [], None
    for p, v in ex.items():
        hot = v > TH
        if hot and (prev is None or p.ordinal == prev.ordinal + 1):
            run.append(p)
        elif hot:
            if len(run) >= MIN_MONTHS:
                runs.append(run)
            run = [p]
        else:
            if len(run) >= MIN_MONTHS:
                runs.append(run)
            run = []
        prev = p
    if len(run) >= MIN_MONTHS:
        runs.append(run)
    return runs


rows = []
for t in TAGS:
    ex = (mret[t] - mkt).dropna()
    ex = ex[ex.index >= pd.Period(START, "M")]
    for run in find_runs(ex):
        sub = ex.reindex(run).dropna()
        if sub.empty:
            continue
        cum = float(np.prod(1.0 + sub.values) - 1.0)
        rows.append({
            "tag": t, "start": run[0], "end": run[-1], "months": len(run),
            "cum": cum, "avg": float(sub.mean()), "peak": float(sub.max()),
            "peak_m": sub.idxmax(), "n": len(members[t]),
        })

# 去重：同时间段 + 成分高度重合的段只留超额更大的那条
rows.sort(key=lambda r: (r["start"], -r["cum"]))
kept = []
for r in rows:
    dup = False
    for k in kept:
        overlap_time = not (r["end"] < k["start"] or r["start"] > k["end"])
        inter = len(members[r["tag"]] & members[k["tag"]])
        if overlap_time and inter / max(1, min(r["n"], k["n"])) > 0.7:
            dup = True
            break
    if not dup:
        kept.append(r)
kept.sort(key=lambda r: r["start"])

lines = [
    f"主线识别 | 股票 {loaded}/{len(CODES)}(等距样本) | 标签 {len(TAGS)} 个(≥{MIN_N} 只) | "
    f"区间 {START}~{str(mkt.index.max())}",
    f"定义：连续 ≥{MIN_MONTHS} 个自然月、每月超额 >{TH:.0%}；超额 = 标签月收益 − 全A 等权月收益",
    "",
    "=== 主线段（已按成分重合度去重）===",
    "  起-止              板块            月数  累计超额   月均    峰值(月)          成分",
]
for r in kept:
    lines.append(f"  {r['start']}~{r['end']}  {r['tag']:<12s}  {r['months']:>3}  "
                 f"{r['cum']:+8.1%}  {r['avg']:+6.1%}  {r['peak']:+7.1%}({r['peak_m']})  {r['n']:>3}只")

lines.append("")
lines.append(f"=== 每月 Top5 板块（超额；成分重合>60% 只留一条）===")
for p in [x for x in mkt.index if x >= pd.Period(START, "M")]:
    vals = []
    for t in TAGS:
        s = mret[t]
        if p in s.index and pd.notna(s.loc[p]) and p in mkt.index:
            vals.append((t, float(s.loc[p] - mkt.loc[p])))
    vals.sort(key=lambda x: -x[1])
    picked = []
    for t, v in vals:
        if len(picked) >= 5:
            break
        if any(len(members[t] & members[pt]) / max(1, min(len(members[t]), len(members[pt]))) > 0.6
               for pt, _ in picked):
            continue
        picked.append((t, v))
    lines.append(f"{p}  " + "   ".join(f"{t} {v:+.1%}" for t, v in picked))

lines.append("")
lines.append("=== 主线起始月分布（按自然月）===")
start_cnt = defaultdict(int)
for r in kept:
    start_cnt[int(r["start"].month)] += 1
for m in range(1, 13):
    if start_cnt.get(m):
        lines.append(f"  {m:>2}月   {start_cnt[m]:>2} 条   " + "|" * start_cnt[m])
lines.append("=== 主线结束月分布（按自然月）===")
end_cnt = defaultdict(int)
for r in kept:
    end_cnt[int(r["end"].month)] += 1
for m in range(1, 13):
    if end_cnt.get(m):
        lines.append(f"  {m:>2}月   {end_cnt[m]:>2} 条   " + "|" * end_cnt[m])

lines.append("")
durs = [r["months"] for r in kept]
lines.append(f"=== 持续月数：中位 {np.median(durs):.0f} 个月，均值 {np.mean(durs):.1f}，"
             f"最长 {max(durs)}，共 {len(kept)} 条主线 ===")
cover = set()
for r in kept:
    for p in pd.period_range(r["start"], r["end"], freq="M"):
        cover.add(p)
lines.append(f"主线段覆盖 {len(cover)}/{len(mkt)} 个月（{len(cover)/len(mkt):.0%}）")

out = "\n".join(lines)
os.makedirs("output", exist_ok=True)
open("output/theme_regime.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
