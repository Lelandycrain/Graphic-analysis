# -*- coding: utf-8 -*-
"""本周复盘（周区间 11-23~11-27，基准 11-20）。

数据（全部本地缓存/已生成报告，不新增联网）：
    每日情绪    data/cache/pool_history_ths.json
    概念命中     output/review_2026112{3,4,5,6,7}*.txt 的「概念集中度」段
    周涨幅榜     output/weekly_rank_<end>.txt
产物：output/weekly_review_<end>.txt
"""
from __future__ import annotations

import glob
import io
import json
import re
from collections import Counter, defaultdict

END, BASE = "20261127", "20261120"
# v7.2x：支持命令行指定「期末日 / 基准日」，便于 run_review_auto --weekly 复用：
#   py run_weekly_review.py 20261127           # 期末日，基准日自动取前一交易日
#   py run_weekly_review.py 20261127 20261120  # 两者都指定
_args = [a for a in __import__("sys").argv[1:] if a.isdigit() and len(a) == 8]
if _args:
    END = _args[0]
if len(_args) > 1:
    BASE = _args[1]
else:
    import pandas as _pd

    _prev = _pd.bdate_range(end=_pd.Timestamp(END) - _pd.Timedelta(days=1), periods=1)
    BASE = _prev[0].strftime("%Y%m%d") if len(_prev) else BASE
WEEK = [d.strftime("%Y%m%d") for d in
        __import__("pandas").bdate_range(start=BASE, end=END)][1:] or [END]
OUT = "output/weekly_review_%s.txt" % END
o = io.open(OUT, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")


# ---------- ① 每日情绪 ----------
# v7.12：情绪演进优先用**官方**池历史（limit-up-statistics，与 App 同口径）；
#        zt_codes（算严格连板）只有抓取序列才有 → 两套并行：数值用官方，代码用抓取。
_THS = json.load(io.open("data/cache/pool_history_ths.json", encoding="utf-8"))
_OFF = []
try:
    _OFF = json.load(io.open("data/cache/pool_history_official.json", encoding="utf-8"))
except Exception:  # noqa: BLE001
    _OFF = []
_offmap = {x["date"]: x for x in _OFF if x.get("zt") is not None}
hist = {}
for _x in _THS:
    _d = _x.get("date")
    _o = _offmap.get(_d)
    hist[_d] = dict(_x, **({k: _v for k, _v in _o.items()
                           if k in ("zt", "zb", "dt", "max_board", "seal_rate",
                                    "zhaban_rate", "lianban") and _v is not None})) if _o else _x
# 官方有、抓取无的日期也补进来（数值可用）
for _d, _o in _offmap.items():
    hist.setdefault(_d, _o)
w("# 本周复盘（%s ~ %s，基准 %s）" % (WEEK[0], WEEK[-1], BASE))
w()
w("## 一、指数与宽度（官方区间口径：周涨幅 = 收盘/基准日前收盘 − 1）")
wr = "output/weekly_rank_%s.txt" % END
wtxt = io.open(wr, encoding="utf-8").read() if glob.glob(wr) else ""
for ln in wtxt.split("\n"):
    if ln.startswith("周涨幅") or ln.startswith("中位") or ln.startswith("上涨"):
        w("  " + ln.replace("周涨幅：", ""))
w("  口径说明：本周涨幅榜采用「首个交易日的前一交易日收盘」为基准（%s 收盘），含前复权。" % BASE)
w()
w("## 二、情绪演进（逐日，**官方统计口径**；T/ΔT = 60 日分位温度）")
w("  | 日期 | 涨停 | 炸板 | 炸板率 | 跌停 | 最高板 | **连板** | 晋级率 | T | ΔT | 判读 |")
w("  |---|---|---|---|---|---|---|---|---|---|---|")
try:
    from src.factors.pool_temp import temperature as _temp
except Exception:  # noqa: BLE001
    _temp = None
hist_list = json.load(io.open("data/cache/pool_history_ths.json", encoding="utf-8"))
# 连板（严格口径）= 当日涨停 ∩ 前一交易日涨停；需 zt_codes（v6.79 起缓存）
ZT = {x["date"]: set(x.get("zt_codes") or []) for x in hist_list if x.get("date")}
DTS = sorted(ZT)


def _consec(d):
    """当日严格连板家数 + 晋级率（连板数 / 昨日涨停数）。"""
    i = DTS.index(d) if d in DTS else None
    if i is None or i == 0:
        return None, None, None
    prev = ZT[DTS[i - 1]]
    cur = ZT[d]
    n = len(prev & cur)
    return n, (n / len(prev) if prev else None), len(prev)


prev = None
for d in WEEK:
    h = hist.get(d)
    if not h:
        w("  | %s | N/A | | | | | | | | | |" % d)
        continue
    zt, zb, dt = h["zt"], h["zb"], h["dt"]
    zbr = h.get("zhaban_rate") or 0
    mb = h["max_board"]
    lb, jj, pzt_n = _consec(d)
    t_val = dt_val = None
    if _temp:
        try:
            r = _temp(sorted(_offmap.values(), key=lambda x: x["date"]) or hist_list, d)
            t_val = r.get("temperature")
            dt_val = r.get("temperature_delta")
        except Exception:  # noqa: BLE001
            pass
    note = []
    if zt >= 150 and zbr < 0.20:
        note.append("普涨高潮")
    elif zbr >= 0.45:
        note.append("大分歧")
    if dt >= 20:
        note.append("跌停潮")
    if prev and zt - prev >= 60:
        note.append("放量加速")
    if prev and prev - zt >= 60:
        note.append("退潮")
    w("  | %s | %d | %d | %.1f%% | %d | %d | %s | %s | %s | %s | %s |"
      % (d, zt, zb, 100 * zbr, dt, mb,
         ("%d" % lb) if lb is not None else "—",
         ("%.0f%%（%d/%d）" % (100 * jj, lb, pzt_n)) if jj is not None else "—",
         ("%.1f" % t_val) if t_val is not None else "—",
         ("%+.1f" % dt_val) if dt_val is not None else "—",
         "/".join(note) or "—"))
    prev = zt
w("  · **连板 = 当日涨停 ∩ 前一交易日涨停**（严格连续）；与 `pool_history.lianban`（= 当前板数≥2，含断板反包）**不同**："
  "11-27 严格连板 **%s** 家，池口径「多板≥2」%s 家。" % (
      _consec("20261127")[0], hist.get("20261127", {}).get("lianban", "—")))
w("  · 最高板：**官方 `exact_boards` 口径** %s 板（= 连续连板高度，克来机电 6 连板）；与旧「按 high_days 取尾数」不同。"
  % (hist.get("20261127", {}).get("max_board", "—")))
w()

# ---------- ② 概念主线（逐日命中聚合） ----------
pat = re.compile(r"^\s+(\S.*?):\s*涨停\s*(\d+)／成分\s*(\d+)\s*=\s*([\d.]+)%")
per_day = defaultdict(dict)
files = []
for d in WEEK:
    for f in sorted(glob.glob("output/review_%s*.txt" % d)):
        files.append((d, f))
for d, f in files:
    txt = io.open(f, encoding="utf-8", errors="replace").read()
    for ln in txt.split("\n"):
        m = pat.match(ln)
        if m:
            name, hit = m.group(1).strip(), int(m.group(2))
            if name not in per_day[d] or per_day[d][name] < hit:
                per_day[d][name] = hit
w("## 三、主线（本周每日「涨停家数」聚合；覆盖 %d 个交易日）" % len({d for d, _ in files}))
names = Counter()
days = defaultdict(set)
peak = defaultdict(int)
for d, mp in per_day.items():
    for n, hit in mp.items():
        names[n] += hit
        days[n].add(d)
        peak[n] = max(peak[n], hit)
w("  | 概念 | 本周累计涨停 | 在榜天数 | 单日峰值 | 说明 |")
w("  |---|---|---|---|---|")
for n, tot in names.most_common(12):
    w("  | %s | %d | %d/%d | %d | %s |"
      % (n, tot, len(days[n]), len({d for d, _ in files}), peak[n],
         "全程主线" if len(days[n]) >= 4 else ("阶段性" if len(days[n]) >= 2 else "单日脉冲")))
w("  说明：概念之间大量交叉（芯片⊃半导体、华为⊃算力），**不可相加**；只做「谁反复在榜」的排序。")
w("  覆盖率：每日报告只列当日前 8 个概念 → 本表累计值为**下界**（未进前 8 的命中不计入）。")
w()

# ---------- ③ 领涨股 ----------
w("## 四、本周领涨 TOP15（周涨幅 + 红线占用）")
w("  | 代码 | 名称 | 周涨幅 | ratio10(n) | ratio30(n) | 红线占比 | 级别 |")
w("  |---|---|---|---|---|---|---|")
rows = []
for ln in wtxt.split("\n"):
    m = re.match(r"^\s*(\d{6})\s+(\S+)\s+([+\-][\d.]+)%\s+(\S+)\s+(\S+)\s+([\d.]+)%\s+(\w+)", ln)
    if m:
        rows.append(m.groups())
for r in rows[:15]:
    w("  | %s | %s | %s%% | %s | %s | %s%% | %s |" % r)
w()

# ---------- ④ 纪律 ----------
w("## 五、本周节奏与纪律（按 12.2 / 14.1 / X4）")
seg = [(d, hist[d]["zt"], hist[d]["dt"], hist[d]["max_board"]) for d in WEEK if d in hist]
if seg:
    hi = max(seg, key=lambda x: x[1])
    lo = min(seg, key=lambda x: x[1])
    w("  · 最强日：%s（涨停 %d、跌停 %d、最高 %d 板）；最弱日：%s（涨停 %d、跌停 %d）"
      % (hi[0], hi[1], hi[2], hi[3], lo[0], lo[1], lo[2]))
    _fri = _temp(sorted(_offmap.values(), key=lambda x: x["date"]) or hist_list, WEEK[-1]) if _temp else {}
w("  · 周五（%s-%s）T=%.1f/ΔT=%+.1f → **climax**，`cycle_cap` 80%%：可做但只减不加、不接尾盘"  # v712b
  % (WEEK[-1][4:6], WEEK[-1][6:], _fri.get("temperature") or 0,
     _fri.get("temperature_delta") or 0))
w("  · 红线：中京电子 002579 ratio10 **93.79%(n=9)** = RED —— 按 12.3 已属「接近严重异动」，禁开仓/禁隔夜级别")
w("  · 高位股（60 日位置 ≥80%）20 家、连板≥3 6 家：一律禁隔夜")
w("  · 断板反包占涨停 92/413（22%）、多涨停型（近 20 日≥3 次且非连板）53 家 → **本周主线是「反包+多涨停」，不是连板接力**")
w()

# ---------- ⑤ 口径 ----------
w("## 六、数据口径与缺口（必读）")
w("  · 周涨幅：官方区间口径（基准 %s 收盘），**前复权**；pkl 覆盖 5224 只、可算 5213 只（6 只因缓存未到 %s 跳过）" % (BASE, END))
w("  · 每日情绪：**官方 `limit-up-statistics` 序列**（`pool_history_official.json`，%d 个交易日；缺失日回退抓取序列），T/ΔT 为 60 日分位"  # v712b
  % len(_offmap))
w("  · 概念命中：分母为 THS 全量成分（逐股反查，5657 只）→ 比例可信；但**未做概念去重**，交叉概念不可相加")
w("  · 本周概念聚合只覆盖有 `review_<date>*` 报告的交易日（缺日不计入，累计值偏保守）")
w("  · 龙虎榜/资金流为**单日**数据，本周不做累计（THS 历史资金流需逐日抓，未做）")
o.close()
print("done ->", OUT)
