"""F11 季节口诀实证：\"冬炒煤、夏炒电\" 在 2019-2026 的月历效应是否还在。

板块口径：code_industry.json 的行业名精确匹配（避免把"电力设备/电池"混进"电力"）
    煤炭池 = 煤炭 / 煤炭开采 / 焦煤 / 动力煤 / 焦炭
    电力池 = 电力 / 火力发电 / 水力发电 / 核力发电 / 电能综合服务 / 热力
数据：data/cache/bulk_hist/{code}.pkl（2019-2023）+ data/cache/bulk/{code}_20240101_20261106.pkl（2024-2026）
基准：全 A 等权日收益（同池）
输出：output/seasonality.txt

看四件事：
  1) 按日历月的月度收益 / 胜率 / 相对全 A 超额 —— 口诀的"月份"对不对
  2) 分两段（2019-2023 vs 2024-2026）看峰值月有没有挪位置 —— 周期是否前移
  3) 年内最强/最弱月 —— 窗口是否分散（口诀失效的方式）
  4) 板块日涨停占比的月度均值 —— 游资热度是否还落在"那个月"

用法: py run_seasonality.py [n_mkt_codes]   # 煤炭/电力取全量，全A基准等距抽样（默认 800）
"""
import json
import os
import sys

import numpy as np
import pandas as pd

N = int(sys.argv[1]) if len(sys.argv) > 1 else 800   # 全A基准的等距抽样只数
MANIFEST = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
STEP = max(1, len(MANIFEST) // N)
MKT_CODES = MANIFEST[::STEP]

IND = json.load(open("data/cache/code_industry.json", encoding="utf-8"))
NEW = "data/cache/bulk/{c}_20240101_20261106.pkl"
OLD = "data/cache/bulk_hist/{c}.pkl"

SECTOR_SETS = {
    "煤炭": {"煤炭", "煤炭开采", "焦煤", "动力煤", "焦炭"},
    "电力": {"电力", "火力发电", "水力发电", "核力发电", "电能综合服务", "热力"},
}
ZT_LINE = 0.095          # 涨停近似线（主板 10%，20cm 板块只做参考）
PERIODS = [("2019-2023", "2019-01-01", "2023-12-31"),
           ("2024-2026", "2024-01-01", "2026-12-31")]


def classify(meta):
    m = set(meta or [])
    for name, keys in SECTOR_SETS.items():
        if m & keys:
            return name
    return "其他"


DROP = {"bad": 0}      # 非有限 / 超出涨跌幅上限的日收益（数据脏点）计数


def pct_series(d):
    """标准/原始日线 -> 按日的收益率序列（小数）。脏点直接剔除并计数。"""
    if d is None or len(d) == 0:
        return None
    date = pd.to_datetime(d["date"], errors="coerce")
    if "pct_chg" in d.columns:
        pct = pd.to_numeric(d["pct_chg"], errors="coerce")
    else:
        pct = pd.to_numeric(d["close"], errors="coerce").pct_change() * 100.0
    out = pd.DataFrame({"date": date, "pct": pct / 100.0})
    out = out.replace([np.inf, -np.inf], np.nan).dropna()
    bad = out["pct"].abs() > 0.31          # 超过 30cm 上限 -> 视为脏点
    DROP["bad"] += int(bad.sum())
    out = out[~bad].drop_duplicates("date")
    if out.empty:
        return None
    return out.set_index("date")["pct"]


def add(store, key, s):
    store[key] = s if key not in store else store[key].add(s, fill_value=0.0)


def monthly(daily):
    return (1.0 + daily).groupby(daily.index.to_period("M")).prod() - 1.0


sums, cnts, zts = {}, {}, {}
loaded, first, last = 0, None, None
_cached = {}


def load_code(code):
    """读一只股票的日收益（新旧两套缓存拼接），失败返回 None。"""
    if code in _cached:
        return _cached[code]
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
    out = None
    if frames:
        out = pd.concat(frames)
        out = out[~out.index.duplicated(keep="last")]
    _cached[code] = out
    return out


sector_codes = [c for c in MANIFEST if classify(IND.get(c)) != "其他"]
for code in sector_codes:
    s = load_code(code)
    if s is None:
        continue
    loaded += 1
    first = s.index.min() if first is None else min(first, s.index.min())
    last = s.index.max() if last is None else max(last, s.index.max())
    sector = classify(IND.get(code))
    add(sums, sector, s)
    add(cnts, sector, pd.Series(1.0, index=s.index))
    add(zts, sector, (s >= ZT_LINE).astype(float))

for code in MKT_CODES:                                     # 全A等权基准（等距抽样）
    s = load_code(code)
    if s is None:
        continue
    add(sums, "全A", s)
    add(cnts, "全A", pd.Series(1.0, index=s.index))
_cached.clear()

sec_daily = {k: (sums[k] / cnts[k]).dropna() for k in sums}
zt_daily = {k: (zts[k] / cnts[k]).dropna() for k in zts}
pool = {k: int(cnts[k].max()) for k in cnts}
mret = {k: monthly(v) for k, v in sec_daily.items()}
mkt = mret["全A"]


def cal_table(m):
    """按日历月汇总：均值 / 胜率 / 相对全A超额。"""
    df = pd.DataFrame({"ret": m, "mkt": mkt}).dropna()
    df["ex"] = df["ret"] - df["mkt"]
    df["mon"] = df.index.month
    lines = ["  月份  n   月收益均值    t     胜率   超额均值    最好     最差"]
    for mon in range(1, 13):
        sub = df[df["mon"] == mon]
        if sub.empty:
            continue
        rr = sub["ret"]
        t = rr.mean() / (rr.std(ddof=1) / np.sqrt(len(rr))) if len(rr) > 2 and rr.std(ddof=1) > 0 else np.nan
        lines.append(
            f"  {mon:>3}  {len(sub):>2}  {rr.mean():+8.2%}  {t:+5.2f}  "
            f"{(rr > 0).mean():6.0%}  {sub['ex'].mean():+8.2%}  "
            f"{rr.max():+7.2%}  {rr.min():+7.2%}"
        )
    return lines


def year_shape(m):
    """每年最强月 / 最弱月 —— 看窗口有没有挪位置。"""
    df = pd.DataFrame({"ret": m, "y": m.index.year, "mon": m.index.month}).dropna()
    lines = ["  年份   最强月(收益)     次强月           最弱月(收益)"]
    for y, g in df.groupby("y"):
        g = g.sort_values("ret", ascending=False)
        if len(g) < 6:
            continue
        top2 = g.iloc[1] if len(g) > 1 else g.iloc[0]
        lines.append(f"  {int(y)}   {int(g.iloc[0]['mon']):>2}月 {g.iloc[0]['ret']:+7.2%}   "
                     f"{int(top2['mon']):>2}月 {top2['ret']:+7.2%}   "
                     f"{int(g.iloc[-1]['mon']):>2}月 {g.iloc[-1]['ret']:+7.2%}")
    return lines


def zt_table():
    """板块日涨停占比的月度均值（游资热度）。"""
    lines = ["  月份   煤炭涨停占比   电力涨停占比"]
    for mon in range(1, 13):
        vals = []
        for k in ("煤炭", "电力"):
            s = zt_daily[k]
            s = s[s.index.month == mon]
            vals.append(s.mean() if len(s) else float("nan"))
        lines.append(f"  {mon:>3}   {vals[0]:>10.2%}     {vals[1]:>10.2%}")
    return lines


def window_stats(m, months, label):
    """指定月份集合的月均收益/超额（原文口诀窗口 vs 前移窗口对比用）。"""
    ex = (m - mkt).dropna()
    sel_r = np.array([v for p, v in m.items() if p.month in months], dtype=float)
    sel_e = np.array([v for p, v in ex.items() if p.month in months], dtype=float)
    t_e = (sel_e.mean() / (sel_e.std(ddof=1) / np.sqrt(len(sel_e)))
           if len(sel_e) > 2 and sel_e.std(ddof=1) > 0 else np.nan)
    return (f"  {label}: 月均收益 {sel_r.mean():+.2%}, 月均超额 {sel_e.mean():+.2%} "
            f"(t={t_e:+.2f}), n={len(sel_r)}")


lines = [
    f"季节口诀实证 | 板块股 {loaded}/{len(sector_codes)} 只有日线 | 全A基准 {len(MKT_CODES)} 只 | "
    f"区间 {first:%Y-%m-%d}~{last:%Y-%m-%d}",
    f"池子（最多同时有数据的只数）: 煤炭 {pool.get('煤炭', 0)} / "
    f"电力 {pool.get('电力', 0)} / 全A {pool.get('全A', 0)}",
    "口径：板块等权日收益 -> 月度复利；超额 = 板块月收益 − 全A 等权月收益",
    f"脏点剔除：{DROP['bad']} 个日收益（非有限值或 |日涨跌|>31%）",
    "",
]
for name in ("煤炭", "电力"):
    lines.append(f"=== {name}：按日历月（全样本）===")
    lines += cal_table(mret[name])
    for pname, s, e in PERIODS:
        sub = mret[name][(mret[name].index >= pd.Period(s, "M")) &
                         (mret[name].index <= pd.Period(e, "M"))]
        lines.append(f"--- {name} | {pname} ---")
        lines += cal_table(sub)
    lines.append(f"=== {name}：年内最强/最弱月 ===")
    lines += year_shape(mret[name])
    lines.append("")

lines.append("=== 全A 等权：按日历月（对照，判断是不是被大盘带走的）===")
_mk = pd.DataFrame({"ret": mkt, "mon": mkt.index.month, "y": mkt.index.year}).dropna()
lines.append("  月份  n   月收益均值   胜率    最好     最差")
for mon in range(1, 13):
    sub = _mk[_mk["mon"] == mon]
    if sub.empty:
        continue
    lines.append(f"  {mon:>3}  {len(sub):>2}  {sub['ret'].mean():+8.2%}  "
                 f"{(sub['ret'] > 0).mean():6.0%}  {sub['ret'].max():+7.2%}  "
                 f"{sub['ret'].min():+7.2%}")
lines.append("")

lines.append("=== 口诀窗口 vs 前移窗口（全样本月均超额）===")
lines.append("煤炭：原文\"冬季\"=12-2月；冬储/预期前移=9-11月")
lines += [window_stats(mret["煤炭"], {12, 1, 2}, "12-2月"),
          window_stats(mret["煤炭"], {9, 10, 11}, " 9-11月"),
          window_stats(mret["煤炭"], {6, 7, 8}, " 6-8月")]
lines.append("电力：原文\"夏季\"=6-8月；迎峰度夏预期=3-5月")
lines += [window_stats(mret["电力"], {6, 7, 8}, " 6-8月"),
          window_stats(mret["电力"], {3, 4, 5}, " 3-5月"),
          window_stats(mret["电力"], {12, 1, 2}, "12-2月")]
lines.append("")
lines.append("=== 板块日涨停占比（游资热度）按日历月均值 ===")
lines += zt_table()

out = "\n".join(lines)
os.makedirs("output", exist_ok=True)
open("output/seasonality.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
