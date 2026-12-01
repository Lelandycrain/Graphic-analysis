# -*- coding: utf-8 -*-
"""全市场本周涨幅榜（官方区间口径）+ dev / 红线占比。

口径
----
* 本周区间：**首个交易日的前一交易日收盘** 为基准（11-23~11-27 → 基准 11-20）
* 周涨幅 = 期末收盘 / 基准收盘 − 1（同一 pkl 内前复权，基准一致）
* dev = 个股区间涨跌幅 − 该股板块综合指数区间涨跌幅
* 红线 = max{dev_n/100%: n=3..10} ∪ max{dev_n/200%: n=3..30}
* 数据源：个股 = 本地 THS pkl（已补至 11-27）；指数 = 腾讯 fqkline；北证50 = 东财 push2his

用法：py run_weekly_rank.py [YYYYMMDD] [基准日]
"""
from __future__ import annotations

import glob
import io
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

sys.path.insert(0, ".")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass
from src.factors.dev_windows import dev_windows, red_line  # noqa: E402
from src.utils import get_board, get_limit_pct             # noqa: E402

END = sys.argv[1] if len(sys.argv) > 1 else "2026-11-27"
# v7.22：基准日缺省时自动取「上一交易日」（此前写死 2026-11-20，换日期就会算错区间）
if len(sys.argv) > 2:
    BASE = sys.argv[2]
else:
    import pandas as _pd

    _e = _pd.Timestamp(str(END).replace("-", ""))
    _prev = _pd.bdate_range(end=_e - _pd.Timedelta(days=1), periods=1)
    BASE = _prev[0].strftime("%Y%m%d") if len(_prev) else "2026-11-20"
CACHE = "data/cache/bulk_hist"
TX = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s,day,,,120,"
IDX = {"000002": "sh000002", "399107": "sz399107", "399102": "sz399102",
       "000688": "sh000688", "899050": "bj899050"}
BMAP = {"sh_main": "000002", "sz_main": "399107", "chinext": "399102",
        "star": "000688", "bse": "899050"}


def kline(sym):
    try:
        js = requests.get(TX % sym, headers={"User-Agent": "Mozilla/5.0"}, timeout=12).json() or {}
        d = (js.get("data") or {}).get(sym) or {}
        arr = d.get("qfqday") or d.get("day") or []
        return {str(r[0]): float(r[2]) for r in arr if len(r) >= 3}
    except Exception:  # noqa: BLE001
        return {}


idx = {k: kline(v) for k, v in IDX.items()}
cal = sorted(idx["399107"])
if END not in cal:
    cal = sorted(set(cal) | {END})
ie = cal.index(END)
L = ["=== 全市场本周榜（%s → %s，基准 = %s）===" % (BASE, END, BASE)]
L.append("指数：上证A %.2f｜深证A %.2f｜创业板综 %.2f"
         % (idx["000002"].get(END, 0), idx["399107"].get(END, 0), idx["399102"].get(END, 0)))
if BASE in idx["000002"] and END in idx["000002"]:
    L.append("周涨幅：上证A %+.2f%%｜深证A %+.2f%%｜创业板综 %+.2f%%"
             % (100 * (idx["000002"][END] / idx["000002"][BASE] - 1),
                100 * (idx["399107"][END] / idx["399107"][BASE] - 1),
                100 * (idx["399102"][END] / idx["399102"][BASE] - 1)))
try:
    r = requests.get("https://push2his.eastmoney.com/api/qt/stock/kline/get",
                     params={"secid": "0.899050", "fields1": "f1,f2,f3",
                             "fields2": "f51,f53", "klt": "101", "fqt": "1",
                             "beg": BASE.replace("-", ""), "end": END.replace("-", "")},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    kl = ((r.json() or {}).get("data") or {}).get("klines") or []
    d = {x.split(",")[0]: float(x.split(",")[1]) for x in kl}
    if BASE in d and END in d:
        L.append("周涨幅：北证50 %+.2f%%（东财）" % (100 * (d[END] / d[BASE] - 1)))
except Exception:  # noqa: BLE001
    pass

files = {}
for fn in glob.glob(os.path.join(CACHE, "*.pkl")):
    files.setdefault(os.path.basename(fn).split("_")[0].split(".")[0], []).append(fn)
L.append("pkl 覆盖 %d 只" % len(files))

# 名称（新浪 hs_a 快照，56 页）
SINA = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
        "Market_Center.getHQNodeData?page=%d&num=100&sort=symbol&asc=1&node=hs_a"
        "&symbol=&_s_r_a=page")


def page(i):
    try:
        r = requests.get(SINA % i, headers={"User-Agent": "Mozilla/5.0",
                                            "Referer": "https://finance.sina.com.cn/"},
                         timeout=8)
        return json.loads(r.text) if r.text.strip().startswith("[") else []
    except Exception:  # noqa: BLE001
        return []


NAMES = {}
with ThreadPoolExecutor(max_workers=10) as ex:
    for arr in ex.map(page, range(1, 62)):
        if not arr:
            break
        for x in arr:
            NAMES[str(x.get("code")).zfill(6)] = x.get("name") or ""
L.append("名称 %d 只（新浪）" % len(NAMES))


def tx_names(codes):
    """腾讯 qt 批量补名称（新浪 hs_a 偶尔返回空时的兜底）。"""
    qs = ",".join(("sh" if c[0] == "6" else "bj" if c[:2] in ("43", "83", "87", "92")
                   else "sz") + c for c in codes)
    try:
        r = requests.get("https://qt.gtimg.cn/q=" + qs,
                         headers={"User-Agent": "Mozilla/5.0",
                                  "Referer": "https://gu.qq.com/"}, timeout=12)
        r.encoding = "gbk"
        for ln in r.text.splitlines():
            if '"' not in ln:
                continue
            p = ln.split('"')[1].split("~")
            if len(p) > 2:
                NAMES[str(p[2]).zfill(6)] = p[1]
    except Exception:  # noqa: BLE001
        pass


def one(code):
    fn = max(files[code])
    try:
        d = pd.read_pickle(fn)
        d["date"] = pd.to_datetime(d["date"])
        s = d.set_index("date")["close"].astype(float).sort_index()
    except Exception:  # noqa: BLE001
        return None
    if pd.Timestamp(END) not in s.index:
        return {"code": code, "stale": True}
    if pd.Timestamp(BASE) not in s.index:
        return None
    b = BMAP.get(get_board(code), "399107")
    ib = idx.get(b) or {}
    try:
        lim = float(get_limit_pct(code)) * 100
    except Exception:  # noqa: BLE001
        lim = 10.0
    wk = 100 * (s[pd.Timestamp(END)] / s[pd.Timestamp(BASE)] - 1)
    # dev_windows 期望 {YYYY-MM-DD: close} 字符串键（Timestamp 键会导致取不到 → no_data）
    closes_str = {str(k)[:10]: float(v) for k, v in s.items()}
    wins = dev_windows(closes_str, ib, cal, END, windows=range(3, 31), thr3=lim)
    rl = red_line(wins)
    r10 = next((w["dev"] for w in wins if w["n"] == 10), None)
    r30 = next((w["dev"] for w in wins if w["n"] == 30), None)
    return {"code": code, "wk": wk, "dev10": r10, "dev30": r30,
            "r10": rl["ratio10"], "n10": rl["worst_n10"],
            "r30": rl["ratio30"], "n30": rl["worst_n30"],
            "ratio": rl["ratio"], "level": rl["level"], "pkl": os.path.basename(fn)}


res, stale = [], 0
with ThreadPoolExecutor(max_workers=8) as ex:
    for v in ex.map(one, list(files.keys())):
        if not v:
            continue
        if v.get("stale"):
            stale += 1
            continue
        res.append(v)
L.append("可算 %d 只｜因 pkl 未到 %s 跳过 %d 只" % (len(res), END, stale))
L.append("")
L.append("## 本周涨幅 TOP30")
if not NAMES:
    tx_names([v["code"] for v in sorted(res, key=lambda x: -x["wk"])[:30]])
    L.append("（名称来源：腾讯 qt 兜底，%d 只）" % len(NAMES))
L.append("代码   名称       周涨幅    ratio10(n)   ratio30(n)   红线     级别")
for v in sorted(res, key=lambda x: -x["wk"])[:30]:
    L.append("%s %-8s %+7.2f%% %9s %12s %6s %s"
             % (v["code"], NAMES.get(v["code"], "")[:8], v["wk"],
                ("%.2f%%(n=%s)" % (100 * v["r10"], v["n10"])) if v["r10"] is not None else "-",
                ("%.2f%%(n=%s)" % (100 * v["r30"], v["n30"])) if v["r30"] is not None else "-",
                ("%.1f%%" % (100 * v["ratio"])) if v["ratio"] is not None else "-",
                v["level"]))
vals = sorted(v["wk"] for v in res)
n = len(vals)
L.append("")
L.append("## 分布")
L.append("中位 %+.2f%%｜P25 %+.2f%%｜P75 %+.2f%%｜P90 %+.2f%%｜最差 %+.2f%%"
         % (vals[n // 2], vals[n // 4], vals[3 * n // 4], vals[int(n * 0.9)], vals[0]))
L.append("上涨 %d｜下跌 %d（涨跌比 %.2f）"
         % (sum(1 for x in vals if x > 0), sum(1 for x in vals if x < 0),
            sum(1 for x in vals if x > 0) / max(sum(1 for x in vals if x < 0), 1)))
out = "output/weekly_rank_%s.txt" % END.replace("-", "")
io.open(out, "w", encoding="utf-8").write("\n".join(L))
print("\n".join(L))
