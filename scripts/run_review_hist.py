# -*- coding: utf-8 -*-
"""历史日复盘（仅算**可回溯**项；实时类字段一律标 N/A，不猜）。

用法：py run_review_hist.py 20260623

可回溯：THS 涨停池（含涨停理由/首封/板数）、连板=昨涨停∩今涨停、行业/概念/地域、
        涨停理由词频、指数当日涨跌（本地 index_dev/*.csv）、dev10/dev30 与红线（本地 pkl）
不可回溯（标 N/A）：成交额、炸板池/跌停池明细（东财仅近 15 日）、资金流/龙虎榜、外围/ETF、新闻、
        T/ΔT（pool_history 未覆盖该日）
产物：output/review_<date>_hist.txt
"""
from __future__ import annotations

import glob
import io
import json
import os
import sys
from collections import Counter, defaultdict

import pandas as pd
import requests

from src.data.ths_pool import fetch_limit_pool
from src.factors.dev_windows import dev_windows, red_line
from src.utils import get_benchmark_index
from src.data import source_priority as SP  # noqa: E402  §0.5 ⑦-1 台账

D = sys.argv[1] if len(sys.argv) > 1 else "20260623"
OUT = "output/review_%s_hist.txt" % D
o = io.open(OUT, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")


D_PREV = (pd.Timestamp(D) - pd.tseries.offsets.BDay(1)).strftime("%Y%m%d")

r = fetch_limit_pool(D)
rows = r["rows"]
rp = fetch_limit_pool(D_PREV)
SP.record("涨停池", "ths")
prev_codes = {str(x.get("code")).zfill(6) for x in rp["rows"]}
codes = [str(x.get("code")).zfill(6) for x in rows]


def boards(x) -> int:
    s = str(x.get("high_days") or "")
    try:
        return int(s.split("板")[0].split("天")[-1])
    except Exception:  # noqa: BLE001
        return 1


def fbt(x) -> str:
    try:
        ts = pd.to_datetime(int(x.get("first_limit_up_time")), unit="s", utc=True).tz_convert("Asia/Shanghai")
        return ts.strftime("%H:%M")
    except Exception:  # noqa: BLE001
        return "-"


SC = json.load(io.open("data/cache/ths_stock_concepts.json", encoding="utf-8"))["data"]
CONC = defaultdict(set)
for c, it in SC.items():
    if isinstance(it, dict):
        for n in (it.get("c") or []):
            CONC[n].add(c)


def ind3(c):
    it = SC.get(c) or {}
    return (it.get("h1") or "", it.get("h3") or "") if isinstance(it, dict) else ("", "")


def reg(c):
    it = SC.get(c) or {}
    return (it.get("r") or "").strip() if isinstance(it, dict) else ""


def amt(x) -> float:
    try:
        return float(x.get("order_amount") or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def idx_load(code):
    p = "data/cache/index_dev/%s.csv" % code
    if not os.path.exists(p):
        return None
    x = pd.read_csv(p, parse_dates=["date"])
    return x.sort_values("date")


# ---------- 历史成交额（同花顺年度线，含成交额字段） ----------
THS_LINE = "https://d.10jqka.com.cn/v6/line/zs_%s/01/%s.js"
AMT_CODE = {"000002": "1A0001", "399107": "399106", "899050": "899050"}


def ths_year_amount(code: str, year: str):
    """同花顺指数年度日线：返回 {yyyyMMdd: 成交额(元)}。

    字段序：date,open,high,low,close,volume(股),amount(元),涨幅,…
    （上证用 1A0001、深市用 399106=深证综指，与 `run_intraday_amount.py` 同口径）
    """
    try:
        r = requests.get(THS_LINE % (AMT_CODE.get(code, code), year),
                         headers={"User-Agent": "Mozilla/5.0",
                                  "Referer": "https://q.10jqka.com.cn/"}, timeout=10)
        r.encoding = "gbk"
        txt = r.text or ""
        i, j = txt.find('"data":"'), txt.find('"', txt.find('"data":"') + 8)
        if i < 0 or j < 0:
            return {}
        raw = txt[i + 8:j]
        out = {}
        for seg in raw.split(";"):
            p = seg.split(",")
            if len(p) >= 7 and p[0].isdigit():
                try:
                    out[p[0]] = float(p[6])
                except Exception:  # noqa: BLE001
                    pass
        return out
    except Exception:  # noqa: BLE001
        return {}


def bj_amount(date: str):
    """北证50 成交额（元）：同花顺无该指数年度线（404），改用东财 push2his（f57=成交额）。"""
    ub = "https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=0.899050"
    ub += "&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57&klt=101&fqt=1"
    ub += "&beg=%s&end=%s" % (date, date)
    try:
        d = (requests.get(ub, headers={"User-Agent": "Mozilla/5.0",
                                       "Referer": "https://quote.eastmoney.com/"},
                          timeout=10).json() or {}).get("data") or {}
        kl = d.get("klines") or []
        if kl:
            return float(kl[-1].split(",")[6])
    except Exception:  # noqa: BLE001
        pass
    return None


# ---------- 炸板 / 跌停家数（THS 池聚合字段，历史 date 有效） ----------
def pool_counts(date: str):
    """limit=5 时接口返回 limit_up_count / limit_down_count（含 history_num / open_num）。"""
    from src.data.ths_pool import FIELDS_FULL
    u = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=1&limit=5"
         "&field=%s&filter=HS,GEM2STAR&order_field=330324&order_type=0&date=%s"
         % (FIELDS_FULL, date))
    try:
        d = (requests.get(u, headers={"User-Agent": "Mozilla/5.0",
                                      "Referer": "https://data.10jqka.com.cn/"},
                          timeout=10).json() or {}).get("data") or {}
        up = (d.get("limit_up_count") or {}).get("today") or {}
        dn = (d.get("limit_down_count") or {}).get("today") or {}
        return {"zt": up.get("num"), "zt_try": up.get("history_num"),
                "zb": up.get("open_num"), "dt": dn.get("num")}
    except Exception:  # noqa: BLE001
        return {}


# ---------- 指数 ----------
IDX = {}
for code in ("000002", "399107", "399102", "000688", "899050"):
    x = idx_load(code)
    if x is None:
        continue
    d0 = x[x["date"] == pd.Timestamp(D)]
    d1 = x[x["date"] < pd.Timestamp(D)].tail(1)
    if len(d0) and len(d1):
        c0 = float(d0.iloc[-1]["close"])
        c1 = float(d1.iloc[-1]["close"])
        IDX[code] = (c0, 100 * (c0 / c1 - 1))
SP.record("基准指数日线", "tencent",
          "读本地 index_dev/*.csv（原始抓取源=腾讯 fqkline / baostock），非实时接口")

wd = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")[pd.Timestamp(D).weekday()]
w("# %s（%s）历史复盘｜**仅可回溯项**" % (D, wd))
w("数据：涨停池=THS（支持历史 date）｜连板=昨(%s)涨停∩今日涨停｜指数=本地 index_dev/*.csv｜"
  "行业/概念/地域=THS 缓存｜dev=本地 pkl 前复权" % D_PREV)
w("不可回溯（标 N/A）：**资金流 / 龙虎榜 / 外围 ETF / 新闻 / T-ΔT**（无历史接口，只能当日落盘累积）")
w("可回溯：成交额（THS 指数年度线 + 东财北证）、炸板/跌停家数（THS 池聚合字段，历史 date 有效）")
w()
w("## 一、指数与量能（相对前一交易日）")
for code, (close, pct) in IDX.items():
    nm = {"000002": "上证A", "399107": "深证A", "399102": "创业板综",
          "000688": "科创板50", "899050": "北证50"}[code]
    w("  %s：%.2f（**%+.2f%%**）" % (nm, close, pct))
if not IDX:
    w("  N/A（index_dev 无该日）")
# 成交额：同花顺指数年度线（沪/深）＋ 东财（北证，THS 无该指数）
yr = D[:4]
_amt = {}
for code in ("000002", "399107"):
    v = ths_year_amount(code, yr).get(D)
    if v:
        _amt[code] = v / 1e8
_v_bj = bj_amount(D)
_amt_src = "ths" if _amt else "em"
SP.record("历史成交额", _amt_src,
          "" if _amt_src == "ths" else "THS 年度线未取到该日")
SP.record("北证成交额", "em", "THS zs_899050 返回 404，改东财 push2his（secid=0.899050）")
if _v_bj:
    _amt["899050"] = _v_bj / 1e8
if _amt:
    tot = sum(_amt.values())
    w("  **成交额（沪深京）%.0f 亿**（沪 %.0f ｜ 深 %.0f ｜ 北 %s；沪=THS zs_1A0001、深=THS zs_399106、北=东财 push2his）"
      % (tot, _amt.get("000002", 0), _amt.get("399107", 0),
         ("%.0f" % _amt["899050"]) if "899050" in _amt else "N/A"))
else:
    w("  成交额：N/A（年度线未取到该日）")
w()

cur = set(codes)
lian = sorted(prev_codes & cur)
bd = Counter(boards(x) for x in rows)
PC = pool_counts(D)
SP.record("炸板家数", "ths")   # THS 池 open_num（历史 date 有效）
SP.record("跌停家数", "ths")   # THS 池 limit_down_count
w("## 二、情绪（涨停池口径）")
w("  涨停 **%d**（官方 %s）｜昨日(%s)涨停 %d 只" % (len(cur), r.get("up_count"), D_PREV, len(prev_codes)))
w("  **连板 = 昨涨停∩今涨停：%d 只**｜晋级率 %.0f%%"
  % (len(lian), 100 * len(lian) / len(prev_codes) if prev_codes else 0))
w("  板数分布（high_days 的 M）：" + " ｜ ".join("%d板 %d" % (k, v) for k, v in sorted(bd.items(), reverse=True)))
w("  最高板：**%d 板**（high_days 口径）" % (max(bd) if bd else 0))
if PC:
    _zt, _try, _zb, _dt = PC.get("zt") or len(cur), PC.get("zt_try"), PC.get("zb"), PC.get("dt")
    if _zb is None and _try:
        _zb = int(_try) - int(_zt)
    _zbr = (100 * _zb / (_zt + _zb)) if (_zb is not None and (_zt + _zb)) else None
    w("  炸板 **%s**（%s）｜跌停 **%s**（THS 池聚合字段，历史 date 有效）"
      % (_zb if _zb is not None else "N/A",
         ("rate %.1f%%" % _zbr) if _zbr is not None else "rate N/A",
         _dt if _dt is not None else "N/A"))
else:
    w("  炸板 / 跌停：N/A（本次未取到池聚合字段）")
# 温度 T/ΔT（需要 pool_history 覆盖该日；v6.82 已回补至 2026-03-16）
try:
    from src.factors.pool_temp import temperature as _temp

    from src.data import compat as _compat
    _hist = _compat.load_pool_history_list("ths")
    if any(x.get("date") == D for x in _hist):
        _r = _temp(_hist, D)
        _parts = _r.get("parts") or {}
        w("  **温度：T=%.1f（60 日分位）｜ΔT=%+.1f｜分项 涨停%.0f/封板%.0f/连板%.0f/最高板%.0f/跌停%.0f**"
          % (_r.get("temperature") or 0, _r.get("temperature_delta") or 0,
             _parts.get("zt", 0), _parts.get("seal_rate", 0), _parts.get("lianban", 0),
             _parts.get("max_board", 0), _parts.get("dt", 0)))
    else:
        w("  温度 T/ΔT：N/A（池历史未覆盖该日）")
except Exception as e:  # noqa: BLE001
    w("  温度 T/ΔT：N/A（%s）" % type(e).__name__)
w("  成交额：见上「指数与量能」")
w("  资金流 / 龙虎榜 / 外围 ETF / 新闻：N/A（无历史接口，只能当日落盘累积）")
w()

w("## 三、结构")
h3 = Counter(ind3(c)[1] or "未分类" for c in codes)
h1 = Counter(ind3(c)[0] or "未分类" for c in codes)
w("  THS 三级行业（涨停家数）：" + "、".join("%s %d" % (k, v) for k, v in h3.most_common(6)))
w("  一级行业：" + "、".join("%s %d" % (k, v) for k, v in h1.most_common(5)))
w("  概念集中度（分母=THS 全量成分）：")
for n, hit, tot in sorted(((n, len(cur & cs), len(cs)) for n, cs in CONC.items()),
                          key=lambda x: -x[1])[:8]:
    w("     %s: 涨停 %d／成分 %d = %.1f%%" % (n, hit, tot, 100 * hit / tot if tot else 0))
w("  地域：" + "、".join("%s %d" % (k, v) for k, v in
                        Counter(reg(c) or "未标注" for c in codes).most_common(6)))
w()

kw = Counter()
for x in rows:
    for part in str(x.get("reason_type") or "").replace("+", "|").split("|"):
        p = part.strip()
        if p:
            kw[p] += 1
w("## 四、催化（THS 涨停理由词频）")
w("  " + "、".join("%s %d" % (k, v) for k, v in kw.most_common(12)))
w()

fb = Counter()
for x in rows:
    t = fbt(x)
    if t == "-":
        fb["未知"] += 1
        continue
    hm = int(t.replace(":", ""))
    fb["竞价" if hm <= 925 else "9:30-10:00" if hm < 1000 else
       "10:00-11:30" if hm < 1130 else "13:00-14:00" if hm < 1400 else "14:00 后"] += 1
w("## 五、首封时间（买点节奏）")
w("  " + " ｜ ".join("%s %d" % (k, v) for k, v in fb.most_common()))
w()

w("## 六、梯队（按板数→封单排序，前 12）")
for x in sorted(rows, key=lambda z: (-boards(z), -amt(z)))[:12]:
    c = str(x.get("code")).zfill(6)
    w("  %s %-6s %-8s %d板｜%s·%s｜封单 %.2f亿｜首封 %s｜%s"
      % (c, x.get("name"), x.get("high_days"), boards(x), ind3(c)[0], ind3(c)[1],
         amt(x) / 1e8, fbt(x), str(x.get("reason_type") or "")[:34]))
w()

have, miss = [], 0
SP.record("个股日线", "ths")   # 本地 pkl（原始源=THS v6/line 前复权）
for x in rows:
    c = str(x.get("code")).zfill(6)
    hits = glob.glob("data/cache/bulk_hist/%s_*.pkl" % c)
    if not hits:
        miss += 1
        continue
    try:
        df = pd.read_pickle(sorted(hits)[-1])
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        if not (df["date"].dt.strftime("%Y%m%d") == D).any():
            miss += 1
            continue
        have.append((c, x.get("name"), df))
    except Exception:  # noqa: BLE001
        miss += 1

w("## 七、偏离值 / 红线（覆盖 %d/%d，缺 %d 只因本地日线未覆盖该日）" % (len(have), len(rows), miss))
if have:
    res = []
    for c, nm, df in have:
        b = get_benchmark_index(c)
        x = idx_load(b) if b else None
        if x is None:
            continue
        try:
            s = df.set_index(df["date"].dt.strftime("%Y%m%d"))["close"].astype(float)
            i = x.set_index(x["date"].dt.strftime("%Y%m%d"))["close"].astype(float)
            cal = [d for d in i.index if d <= D]          # 市场日历以指数为准
            sw = {d: float(v) for d, v in s.items() if v == v}
            iw = {d: float(v) for d, v in i.items() if v == v}
            wins = dev_windows(sw, iw, cal, D, windows=range(3, 31))
            rl = red_line(wins)
            if rl.get("ratio") is not None:
                r10, r30 = rl.get("ratio10") or 0, rl.get("ratio30") or 0
                n = rl.get("worst_n10") if r10 >= r30 else rl.get("worst_n30")
                res.append((c, nm, rl["ratio"] * 100, n, rl.get("level")))
        except Exception:  # noqa: BLE001
            continue
    res.sort(key=lambda t: -t[2])
    for c, nm, ratio, n, lv in res[:10]:
        w("  %s %-6s 红线占比 %.2f%%（n=%s）→ %s" % (c, nm, ratio, n, lv))
    w("  ≥80%%：%d 只｜≥100%%：%d 只"
      % (sum(1 for t in res if t[2] >= 80), sum(1 for t in res if t[2] >= 100)))
w("")
w("## 数据源台账（§0.5 ⑦-1：同花顺优先，降级须写理由）")
for _ln in SP.format_ledger():
    w(_ln)
_v = SP.violations()
if _v:
    w("  ⚠️ 数据源违规 %d 条 → 按 §0.5 视为失败（退出码 2）" % len(_v))
o.close()
print("done ->", OUT, "rows=%d" % len(rows))
if _v:
    raise SystemExit(2)
