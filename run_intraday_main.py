# -*- coding: utf-8 -*-
"""盘中主线强势股体检：实时价拼今日 → dev10/dev30 + 位置 + 高度 + 红线。

关键处理（踩过的坑）
------------------
* 新浪 `daily_bars` 在**盘中不含当天**（末根是昨日）→ 用实时快照补今日收盘价；
* 基准指数用腾讯（**含今日**，盘中为最新价）；
* dev = 个股区间涨跌幅 − 该股板块综合指数区间涨跌幅（区间相减，含复利）。
"""
from __future__ import annotations

import io
import json
import sys
from datetime import datetime

import requests

sys.path.insert(0, ".")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

from src.data.review_bars import trading_calendar, window_return  # noqa: E402
from src.data.sina_quotes import daily_bars                          # noqa: E402
from src.factors.dev_windows import (dev_windows, format_dev_block,  # noqa: E402
                                    official_level, rolling_forecast)
from src.utils import get_benchmark_index, get_limit_pct            # noqa: E402

UA_T = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
        "Referer": "https://data.10jqka.com.cn/"}
UA_S = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
F = ("199112,10,9001,330323,330324,330325,9002,330329,133971,133970,"
     "1968584,3475914,9004,9005")
D = datetime.now().strftime("%Y%m%d")
TX = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s,day,,,90,"
SYM = {"000002": "sh000002", "399107": "sz399107", "399102": "sz399102",
       "000688": "sh000688", "899050": "bj899050"}
L = []
OUT = "output/intraday_main.txt"


def w(s=""):
    L.append(str(s))
    try:                                    # 逐步落盘：长脚本被中断也能看到进度
        io.open(OUT, "w", encoding="utf-8").write("\n".join(L))
    except Exception:  # noqa: BLE001
        pass


# ① 指数（腾讯，含今日）
idx_map = {}
for c, s in SYM.items():
    try:
        js = requests.get(TX % s, headers={"User-Agent": "Mozilla/5.0"}, timeout=10).json() or {}
        d = (js.get("data") or {}).get(s) or {}
        arr = d.get("day") or d.get("qfqday") or []
        idx_map[c] = {str(r[0]): float(r[2]) for r in arr if len(r) >= 3}
    except Exception:  # noqa: BLE001
        pass
cal = trading_calendar(idx_map, "2999-12-31")
TODAY = cal[-1] if cal else None
w("今日（指数口径）= %s" % TODAY)

# ② 涨停池
zt = []
for pg in range(1, 9):
    u = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=%d&limit=100"
         "&field=%s&filter=HS,GEM2STAR&order_field=330324&order_type=0&date=%s" % (pg, F, D))
    d = (requests.get(u, headers=UA_T, timeout=12).json() or {}).get("data") or {}
    zt += d.get("info") or []
    if len(zt) >= int((d.get("page") or {}).get("total") or 0) or not d.get("info"):
        break

SC = json.load(io.open("data/cache/ths_stock_concepts.json", encoding="utf-8"))["data"]
MAIN_KW = ("华为", "算力", "AI", "人工智能", "数据中心", "东数西算", "芯片", "光模块",
           "PCB", "服务器", "液冷", "存储", "鸿蒙", "DeepSeek", "CPO", "先进封装")


def main_tags(code):
    cs = (SC.get(code) or {}).get("c") or []
    return [c for c in cs if any(k.lower() in c.lower() for k in MAIN_KW)]


cand = [x for x in zt if main_tags(str(x.get("code")).zfill(6))]
WATCH = ["002579"]                      # 自选/待查（即使今天没涨停也要取实时价）
codes = list(dict.fromkeys([str(x.get("code")).zfill(6) for x in cand] + WATCH))

# ③ 一次性取实时价（新浪批量）
px = {}
for i in range(0, len(codes), 60):
    batch = codes[i:i + 60]
    qs = ",".join(("sh" if c[0] == "6" else "bj" if c[:2] in ("43", "83", "87", "92")
                   else "sz") + c for c in batch)
    try:
        r = requests.get("https://hq.sinajs.cn/list=" + qs, headers=UA_S, timeout=12)
        r.encoding = "gbk"
        for ln in r.text.splitlines():
            if "=" not in ln:
                continue
            c = ln.split("=")[0].split("_")[-1][2:]
            p = ln.split("=", 1)[1].strip().strip('";').split(",")
            if len(p) > 3:
                try:
                    px[c] = float(p[3])
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass
w("实时价取到 %d/%d 只" % (len(px), len(codes)))



def metrics(code: str):
    bars = daily_bars(code, 90)
    if not bars:
        return None
    closes = {b["day"]: float(b["close"]) for b in bars if b.get("close")}
    if code in px and TODAY:                 # 盘中：用实时价补今日
        closes[TODAY] = px[code]
    last = TODAY if TODAY in closes else max(closes)
    bcode = get_benchmark_index(code)
    idx = idx_map.get(bcode) or {}
    r10, i10 = window_return(closes, cal, last, 10), window_return(idx, cal, last, 10)
    r30, i30 = window_return(closes, cal, last, 30), window_return(idx, cal, last, 30)
    try:
        lim = float(get_limit_pct(code)) * 100
    except Exception:  # noqa: BLE001
        lim = 10.0
    seq = [float(b["close"]) for b in bars if b.get("close")]
    if code in px:
        seq.append(px[code])
    pct = [100 * (seq[i] / seq[i - 1] - 1) for i in range(1, len(seq)) if seq[i - 1]]
    lu20 = sum(1 for p in pct[-20:] if p >= lim - 0.3)
    cs = seq[-60:]
    lo, hi = min(cs), max(cs)
    pos = 100 * (seq[-1] - lo) / (hi - lo) if hi > lo else 50.0
    wins = dev_windows(closes, idx, cal, last, thr3=lim)
    lv = official_level(r10 - i10 if None not in (r10, i10) else None,
                        r30 - i30 if None not in (r30, i30) else None)
    fc = rolling_forecast(closes, idx, cal, last)
    return {"dev10": (r10 - i10) if None not in (r10, i10) else None,
            "dev30": (r30 - i30) if None not in (r30, i30) else None,
            "lu20": lu20, "pos60": pos, "bench": bcode,
            "wins": wins, "level": lv, "fc": fc, "thr3": lim}


rows = []
with __import__("concurrent.futures", fromlist=["ThreadPoolExecutor"]).ThreadPoolExecutor(max_workers=8) as _ex:
    _res = list(_ex.map(lambda x: (x, metrics(str(x.get("code")).zfill(6))), cand))
for x, m in _res:
    code = str(x.get("code")).zfill(6)
    if not m:
        continue
    oa = float(x.get("order_amount") or 0) / 1e8
    ratio = max((m["dev10"] or 0) / 100.0, (m["dev30"] or 0) / 200.0)
    rows.append({"code": code, "name": x.get("name"),
                 "hd": x.get("high_days") or "首板", "oa": oa,
                 "tv": float(x.get("turnover_rate") or 0),
                 "op": int(x.get("open_num") or 0), "tags": main_tags(code)[:2],
                 "ratio": ratio, **m})

rows.sort(key=lambda d: -d["oa"])
w("涨停 %d｜主线相关 %d｜可算 dev %d｜数据源：涨停池=同花顺（沪深口径，不含北交所）｜"
  "指数=腾讯（含今日）｜个股=新浪日线+实时价补今日｜时间 %s"
  % (len(zt), len(cand), len(rows), datetime.now().strftime("%H:%M:%S")))
w("")
w("## 主线强势股 TOP20（按封单；dev10/红线为**官方口径**，明日=平收推演）")
w("代码   名称      高度     封单亿 开板 dev10     红线  明日平收 近20停 位置 标的")
for d in rows[:20]:
    lv, r = d["level"]
    fc0 = next((f for f in d["fc"] if abs(f["move"]) < 1e-9), None)
    w("%s %-6s %-9s %5.2f %3d %8s %5.0f%% %8s %4d %4.0f %s"
      % (d["code"], d["name"], d["hd"], d["oa"], d["op"],
         ("%+.2f%%" % d["dev10"]) if d["dev10"] is not None else "N/A",
         100 * r if r is not None else 0,
         ("%.1f%%" % fc0["dev"]) if fc0 else "-",
         d["lu20"], d["pos60"], "、".join(d["tags"])))

w("")
w("## 中京电子 002579")
row = next((x for x in zt if str(x.get("code")).zfill(6) == "002579"), None)
m = metrics("002579")
w("  今日涨停：%s｜高度 %s｜封单 %.2f 亿｜换手 %.1f%%｜开板 %d 次"
  % ("是" if row else "否", ((row or {}).get("high_days") or "-") if row else "-",
     float((row or {}).get("order_amount") or 0) / 1e8,
     float((row or {}).get("turnover_rate") or 0), int((row or {}).get("open_num") or 0)))
if m:
    for ln in format_dev_block(m["wins"], m["level"], m["fc"], thr3=m["thr3"]):
        w(ln)
    w("  近20日涨停 %d｜60日位置 %.0f%%｜基准 %s" % (m["lu20"], m["pos60"], m["bench"]))
w("  概念：%s" % "、".join((SC.get("002579") or {}).get("c") or []))
w("  涨停理由：%s" % ((row or {}).get("reason_type") or "-"))
io.open("output/intraday_main.txt", "w", encoding="utf-8").write("\n".join(L))
print("\n".join(L))
