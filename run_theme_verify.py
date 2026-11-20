"""F12 验证：主线识别对参数是否稳健 + 「追主线」扣成本后还剩多少。

A) 参数稳健性：同一套检测在 (3%,3月) (5%,4月) (3%,4月) 三组下，主线的起止月分布是否一致
B) 可交易性：月末按上月表现选 5 个板块等权持有下月，扣往返成本 0.30%（F7 口径）
   变体：追最强 / 只做刚启动(>3%) / 只做第2-3个月 / 反转(最弱5) / 全A / 跨年窗口
输出：output/theme_verify.txt
用法: py run_theme_verify.py
"""
import json
import os
import sys
from collections import defaultdict

import numpy as np
import pandas as pd

COST = 0.003                      # 往返成本（买卖各 0.15%）
PARAMS = [(0.03, 3), (0.05, 4), (0.03, 4)]
START = pd.Period("2021-01", "M")
NS = int(sys.argv[1]) if len(sys.argv) > 1 else 0    # >0 时只抽样，用于冒烟测试

MANIFEST = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
if NS:
    STEP = max(1, len(MANIFEST) // NS)
    MANIFEST = MANIFEST[::STEP]
IND = json.load(open("data/cache/code_industry.json", encoding="utf-8"))
NEW = "data/cache/bulk/{c}_20240101_20261106.pkl"
OLD = "data/cache/bulk_hist/{c}.pkl"
PROG = "data/_verify_progress.txt"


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


cal = set()
for code in MANIFEST[:300]:
    s = load_series(code)
    if s is not None:
        cal |= set(s.index)
CAL = pd.DatetimeIndex(sorted(cal))
D = len(CAL)

acc_s, acc_c = {}, {}
members = defaultdict(set)


def ensure(tag):
    if tag not in acc_s:
        acc_s[tag] = np.zeros(D)
        acc_c[tag] = np.zeros(D)


loaded = 0
for i, code in enumerate(MANIFEST):
    if i % 400 == 0:
        open(PROG, "w", encoding="utf-8").write(f"{i}/{len(MANIFEST)} loaded={loaded}\n")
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
open(PROG, "w", encoding="utf-8").write(f"DONE loaded={loaded}/{len(MANIFEST)}\n")

daily = {t: pd.Series(acc_s[t] / np.where(acc_c[t] == 0, np.nan, acc_c[t]), index=CAL)
         for t in acc_s}
TAGS = [t for t in daily if t != "全A" and len(members[t]) >= 6]


def monthly(d):
    return (1.0 + d).groupby(d.index.to_period("M")).prod() - 1.0


mkt_m = monthly(daily["全A"])
mex = pd.DataFrame({t: monthly(daily[t]) for t in TAGS}).sub(mkt_m, axis=0)


def find_runs(ex, th, min_months):
    runs, run, prev = [], [], None
    for p, v in ex.items():
        hot = v > th
        if hot and (prev is None or p.ordinal == prev.ordinal + 1):
            run.append(p)
        elif hot:
            if len(run) >= min_months:
                runs.append(run)
            run = [p]
        else:
            if len(run) >= min_months:
                runs.append(run)
            run = []
        prev = p
    if len(run) >= min_months:
        runs.append(run)
    return runs


def episodes(th, min_months):
    rows = []
    for t in TAGS:
        ex = mex[t].dropna()
        ex = ex[ex.index >= START]
        for run in find_runs(ex, th, min_months):
            sub = ex.reindex(run).dropna()
            rows.append({"tag": t, "start": run[0], "end": run[-1], "n": len(run),
                         "cum": float(np.prod(1.0 + sub.values) - 1.0), "m": len(members[t])})
    rows.sort(key=lambda r: (r["start"], -r["cum"]))
    kept = []
    for r in rows:
        if any((not (r["end"] < k["start"] or r["start"] > k["end"])) and
               len(members[r["tag"]] & members[k["tag"]]) / max(1, min(r["m"], k["m"])) > 0.7
               for k in kept):
            continue
        kept.append(r)
    return kept


lines = [f"主线验证 | 股票 {loaded}/{len(MANIFEST)} | 标签 {len(TAGS)} 个 | 区间 2021-01~2026-11",
         f"成本口径：往返 {COST:.2%}（买卖各 {COST/2:.2%}，F7 口径）", ""]

lines.append("=== A) 参数稳健性：不同阈值下的主线起止月分布 ===")
for th, mm_ in PARAMS:
    eps = episodes(th, mm_)
    sd, ed = defaultdict(int), defaultdict(int)
    for r in eps:
        sd[int(r["start"].month)] += 1
        ed[int(r["end"].month)] += 1
    durs = [r["n"] for r in eps]
    lines.append(f"--- 阈值 {th:.0%} / 最少 {mm_} 个月：{len(eps)} 条，寿命中位 {np.median(durs):.0f} 个月 ---")
    lines.append("  启动月: " + "  ".join(f"{m}月{sd.get(m,0)}" for m in range(1, 13)))
    lines.append("  结束月: " + "  ".join(f"{m}月{ed.get(m,0)}" for m in range(1, 13)))
    top = sorted(eps, key=lambda r: -r["cum"])[:6]
    for r in top:
        lines.append(f"    {r['start']}~{r['end']}  {r['tag']:<12s} {r['n']}月 {r['cum']:+8.1%}")
    lines.append("")

BASE = episodes(0.05, 4)
lines.append(f"=== A2) 用严格口径（5%/4月，{len(BASE)} 条）看 2021 年以来真正的长主线 ===")
for r in BASE:
    lines.append(f"  {r['start']}~{r['end']}  {r['tag']:<12s} {r['n']}月 累计 {r['cum']:+8.1%}  {r['m']}只")
lines.append("")

# ---------------- B) 可交易性 ----------------
sall = pd.DataFrame({t: daily[t] for t in TAGS})
sall["全A"] = daily["全A"].reindex(sall.index)
sall = sall[sall.index >= pd.Timestamp("2021-01-01")]
MONTHS = sall.index.to_period("M")


def pick_top(row, k=5):
    vals = row.dropna().sort_values(ascending=False)
    out = []
    for t, v in vals.items():
        if len(out) >= k:
            break
        if any(len(members[t] & members[o]) / max(1, min(len(members[t]), len(members[o]))) > 0.6
               for o in out):
            continue
        out.append(t)
    return out


def sel_mom1(m, prev):
    return pick_top(mex.loc[m - 1]) if (m - 1) in mex.index else []


def sel_hot(m, prev):
    if (m - 1) not in mex.index:
        return []
    row = mex.loc[m - 1]
    row = row[row > 0.03]
    return pick_top(row) if len(row) else []


def sel_wave(m, prev):
    if (m - 1) not in mex.index or (m - 2) not in mex.index:
        return []
    a, b = mex.loc[m - 1], mex.loc[m - 2]
    row = a[(a > 0.03) & (b.reindex(a.index) > 0.03)]
    return pick_top(row) if len(row) else []


def sel_rev(m, prev):
    return pick_top(-mex.loc[m - 1]) if (m - 1) in mex.index else []


def sel_mkt(m, prev):
    return ["全A"]


def sel_winter(m, prev):
    return ["全A"] if m.month in (11, 12, 1, 2, 3) else []


def sel_spring(m, prev):
    return ["全A"] if m.month in (4, 5) else []


def bt(selector):
    w_old, gross, cost, turns = {}, pd.Series(0.0, index=sall.index), \
        pd.Series(0.0, index=sall.index), []
    for m in sorted(set(MONTHS)):
        if m < START:
            continue
        days = sall.index[MONTHS == m]
        sel = selector(m, [])
        w_new = {t: 1.0 / len(sel) for t in sel} if sel else {}
        if sel:
            r = sall.loc[days, sel].mean(axis=1).fillna(0.0)
        else:
            r = pd.Series(0.0, index=days)
        turn = 0.5 * sum(abs(w_new.get(k, 0) - w_old.get(k, 0)) for k in set(w_new) | set(w_old))
        gross.loc[days] = r.values
        cost.loc[days[0]] = turn * COST
        turns.append(turn)
        w_old = w_new
    return gross, gross - cost, turns


def metrics(net, gross, turns):
    nav = (1.0 + net).cumprod()
    nm = int(net.index.to_period("M").nunique())
    years = nm / 12.0
    cum = nav.iloc[-1] - 1.0
    ann = (1.0 + cum) ** (1.0 / years) - 1.0 if years > 0 else np.nan
    dd = (nav / nav.cummax() - 1.0).min()
    sharpe = net.mean() / net.std(ddof=1) * np.sqrt(244) if net.std(ddof=1) > 0 else np.nan
    mret = (1.0 + net).groupby(net.index.to_period("M")).prod() - 1.0
    win = (mret > 0).mean()
    avg_turn = float(np.mean(turns)) if turns else 0.0
    cost_yr = avg_turn * COST * 12
    return cum, ann, dd, sharpe, win, avg_turn, cost_yr, (1.0 + gross).prod() - 1.0


VARIANTS = [
    ("V1 追最强(上月超额Top5)", sel_mom1),
    ("V2 只做刚启动(上月>3%)", sel_hot),
    ("V3 只做第2-3个月(接力)", sel_wave),
    ("V4 反转(上月最弱5)", sel_rev),
    ("V5 全A 等权(基准)", sel_mkt),
    ("V6 全A 只做11-3月", sel_winter),
    ("V7 全A 只做4-5月", sel_spring),
]

lines.append("=== B) 可交易性：月末选板块，等权持有下月，扣往返成本 0.30% ===")
lines.append("  变体                          累计收益   年化   最大回撤   夏普  月胜率  月均换手  年化成本   毛收益")
for name, fn in VARIANTS:
    gross, net, turns = bt(fn)
    cum, ann, dd, sharpe, win, avg_turn, cost_yr, gc = metrics(net, gross, turns)
    lines.append(f"  {name:<26s} {cum:+9.1%} {ann:+7.1%} {dd:+9.1%} {sharpe:+6.2f} "
                 f"{win:6.0%} {avg_turn:8.0%} {cost_yr:8.1%} {gc:+9.1%}")

out = "\n".join(lines)
os.makedirs("output", exist_ok=True)
open("output/theme_verify.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out[-2000:])
except UnicodeEncodeError:
    pass
