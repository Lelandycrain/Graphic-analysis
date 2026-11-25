# -*- coding: utf-8 -*-
"""【历史版本·已并入主脚本】复盘简版（数据速览）：output/review_<date>.txt

⚠️ 日常请用 `run_review_ths.py`（X 层已含梯队/封单/首封时间等绝对口径读数）。

用法：py run_review_brief.py [YYYYMMDD]      # 默认今天
依赖：_rv_data.json（先跑 run_review_fetch.py）
定位：只做**绝对口径**读数（涨停/炸板/跌停、梯队、行业、封单、首封时间），
      不做 60 日分位温度；阶段判断与规则动作见 output/review_<date>_v2.txt。
额外抓取：指数快照 1 次 + 昨日涨停池今日表现 1 次 + 炸板池 1 次。
"""
from __future__ import annotations

import json
import sys
from collections import Counter

import pandas as pd
import requests

UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
UT = "7eea3edcaed734bea9cbfc24409ed989"
DATE = sys.argv[1] if len(sys.argv) > 1 else pd.Timestamp.today().strftime("%Y%m%d")
DATE_CN = "%s-%s-%s" % (DATE[:4], DATE[4:6], DATE[6:])
WEEKDAY_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")[
    pd.Timestamp(DATE).weekday()]


def getj(url, params, timeout=10):
    for _ in range(2):
        try:
            js = requests.get(url, params=params, headers=UA, timeout=timeout).json()
            if isinstance(js, dict):
                return js
        except Exception:  # noqa: BLE001
            continue
    return None


def pool(kind, date):
    js = getj("https://push2ex.eastmoney.com/getTopic%sPool" % kind,
              {"ut": UT, "dpt": "wz.ztzt", "Pageindex": "0", "pagesize": "400",
               "sort": "fbt:asc", "date": date})
    d = ((js or {}).get("data") or {})
    return d.get("pool") or [], int(d.get("tc") or 0)


def lim_slot(code):
    return ("30cm(北)" if code.startswith(("43", "83", "87", "92")) else
            "20cm" if code.startswith(("30", "68")) else "10cm")


def slot(t):
    t = int(t or 0)
    return ("09:25竞价" if t < 93000 else "09:30-10:00" if t < 100000 else
            "10:00-11:30" if t < 113000 else "13:00-14:00" if t < 140000 else "14:00后")


def yi(x):
    return "%.2f亿" % (float(x) / 1e8) if x else "n/a"


raw = json.load(open("_rv_data.json", encoding="utf-8"))
hist = raw.get("hist") or {}
if not hist:
    sys.exit("[brief] _rv_data.json 无 hist，先跑 run_review_fetch.py")
dates = sorted(hist)
day = DATE if DATE in hist else dates[-1]
if DATE not in hist:
    print("[brief] 注意：%s 不在抓取结果中，改用会话内最后一个交易日 %s" % (DATE, day))
today = hist[day]
zt = today.get("zt_pool") or []
prev_day = dates[dates.index(day) - 1] if dates.index(day) > 0 else None
prev_zt = (hist.get(prev_day) or {}).get("zt_pool") or [] if prev_day else []
codes = [str(x.get("c")).zfill(6) for x in zt]

idx = {}
for name, secid in (("上证指数", "1.000001"), ("深证成指", "0.399001"), ("创业板指", "0.399006")):
    d = ((getj("https://push2.eastmoney.com/api/qt/stock/get",
               {"secid": secid, "fields": "f43,f170"}) or {}).get("data") or {})
    if d.get("f43"):
        idx[name] = (d["f43"] / 100.0, (d.get("f170") or 0) / 100.0)
if not idx:   # stock/get 的 f43 常被限流 → 用批量报价兜底
    js = getj("https://push2.eastmoney.com/api/qt/ulist.np/get",
              {"fltt": "2", "fields": "f2,f3,f12,f14",
               "secids": "1.000001,0.399001,0.399006"})
    for r in (((js or {}).get("data") or {}).get("diff") or []):
        if isinstance(r.get("f2"), (int, float)):
            idx[str(r.get("f14"))] = (float(r["f2"]), float(r.get("f3") or 0))

prem = None
if prev_zt:
    pcodes = [str(x.get("c")).zfill(6) for x in prev_zt]
    secids = ",".join(("1." if c.startswith("6") else "0.") + c for c in pcodes)
    rows = ((getj("https://push2.eastmoney.com/api/qt/ulist.np/get",
                  {"fltt": "2", "fields": "f3,f12", "secids": secids}) or {})
            .get("data") or {}).get("diff") or []
    ps = [float(r["f3"]) for r in rows if isinstance(r.get("f3"), (int, float))]
    if ps:
        prem = {"n": len(ps), "mean": sum(ps) / len(ps),
                "up": sum(1 for x in ps if x > 0) / len(ps),
                "dn": sum(1 for x in ps if x < 0) / len(ps)}

zb_pool, zb_n_api = pool("ZB", day)
dt_pool, dt_n_api = pool("DT", day)
zt_n = int(today.get("zt_n") or len(zt))
zb_n = int(today.get("zb_n") or zb_n_api)
dt_n = int(today.get("dt_n") or dt_n_api)
zbr = zb_n / max(1, zt_n + zb_n)
lian = sum(1 for x in zt if int(x.get("lbc") or 1) >= 2)
rank = Counter(int(x.get("lbc") or 1) for x in zt)
promo = (lian / len(prev_zt)) if prev_zt else None

L = ["=" * 78,
     "A股复盘 %s（%s）｜简版（绝对口径速览）" % (DATE_CN, WEEKDAY_CN),
     "=" * 78,
     "数据：东财涨停/炸板/跌停池（当日）+ 指数快照；60 日分位温度与规则动作见 review_%s_v2.txt" % day,
     "",
     "【一、大盘】"]
if idx:
    for k, (close, p) in idx.items():
        L.append("  %-6s 收 %9.2f  涨跌 %+.2f%%" % (k, close, p))
    order = sorted(idx.items(), key=lambda kv: -kv[1][1])
    L.append("  → 强弱排序：%s → 风格：%s"
             % (" > ".join(k for k, _ in order),
                "成长/中小盘占优" if order[0][0] != "上证指数" else "权重占优"))
else:
    L.append("  N/A（qt/stock/get 未返回 f43）")

L.append("")
L.append("【二、情绪总量（绝对口径，非 60 日分位温度）】")
L.append("  涨停 %d 家 ｜ 炸板 %d 家 ｜ 跌停 %d 家" % (zt_n, zb_n, dt_n))
L.append("  炸板率 = %d/(%d+%d) = %.1f%%" % (zb_n, zt_n, zb_n, 100 * zbr))
L.append("  涨跌停比 = %.1f" % (zt_n / max(1, dt_n)))
if prem:
    L.append("  昨日(%s)涨停 %d 家 → 今日 平均 %+.2f%% ｜ 上涨 %.0f%% ｜ 下跌 %.0f%%"
             % (prev_day, len(prev_zt), prem["mean"], 100 * prem["up"], 100 * prem["dn"]))
if promo is not None:
    L.append("  **晋级率（昨日涨停 → 今日连板）= 今日连板 %d / 昨日涨停 %d = %.0f%%**"
             % (lian, len(prev_zt), 100 * promo))

L.append("")
L.append("【三、连板梯队】最高 %d 板；连板股（≥2 板）%d 家"
         % (int(today.get("max_board") or 0), lian))
for b in sorted([k for k in rank if k >= 2], reverse=True):
    L.append("    %d 板：%d 家" % (b, rank[b]))
L.append("    1 板：%d 家" % rank.get(1, 0))
top = sorted(zt, key=lambda x: (-int(x.get("lbc") or 1), -(x.get("fund") or 0)))[:8]
L.append("  最高板明细（按板数、封单排序，前 8）：")
for x in top:
    c = str(x.get("c")).zfill(6)
    lt = x.get("ltsz") or 0
    L.append("    %s %-6s %d板 封单%s 封单/流通%.2f%% 首封%s 炸板%d次 %s"
             % (c, x.get("n"), int(x.get("lbc") or 1), yi(x.get("fund")),
                100.0 * (x.get("fund") or 0) / max(1.0, lt), str(x.get("fbt") or "n/a"),
                int(x.get("zbc") or 0), x.get("hybk") or "-"))

hy = Counter(str(x.get("hybk") or "未分类") for x in zt)
L.append("")
L.append("【四、涨停行业分布（Top10，共 %d 个行业）】" % len(hy))
for k, v in hy.most_common(10):
    L.append("    %-10s %d 家" % (k, v))

bs = Counter(lim_slot(c) for c in codes)
L.append("")
L.append("【五、涨停板别】" + " ｜ ".join("%s %d" % (k, bs[k])
                                    for k in ("10cm", "20cm", "30cm(北)") if bs[k]))

sc = Counter(slot(x.get("fbt")) for x in zt)
L.append("")
L.append("【六、首封时间分布】")
for k, v in sc.most_common():
    L.append("    %-12s %3d 家（%.0f%%）" % (k, v, 100.0 * v / max(1, len(zt))))

fb = sorted(zt, key=lambda x: -(x.get("fund") or 0))[:10]
L.append("")
L.append("【七、封单额 Top10】")
for x in fb:
    c = str(x.get("c")).zfill(6)
    lt = x.get("ltsz") or 0
    L.append("    %s %-6s 封单%8s 占流通%6.2f%%  %d板  %s"
             % (c, x.get("n"), yi(x.get("fund")),
                100.0 * (x.get("fund") or 0) / max(1.0, lt),
                int(x.get("lbc") or 1), x.get("hybk") or "-"))

L.append("")
if zb_pool:
    zs = [float(x.get("zdp") or 0) for x in zb_pool]
    L.append("【八、炸板 %d 家】平均涨幅 %+.2f%%" % (len(zb_pool), sum(zs) / len(zs)))
    for x in sorted(zb_pool, key=lambda x: -(x.get("amount") or 0))[:5]:
        L.append("    %s %-6s 涨%+6.2f%% 炸板%d次 成交%s %s"
                 % (str(x.get("c")).zfill(6), x.get("n"), float(x.get("zdp") or 0),
                    int(x.get("zbc") or 0), yi(x.get("amount")), x.get("hybk") or "-"))
else:
    L.append("【八、炸板】N/A（ZB 池接口未返回明细，仅家数 %d）" % zb_n)

L.append("")
L.append("【九、绝对口径读数（次日决策参考；规则见 v2 报告与文档 7.6/7.7）】")
L.append("  涨停 %d（%s）｜炸板率 %.1f%%（%s）｜最高 %d 板｜昨涨停溢价 %s｜晋级率 %s｜跌停 %d"
         % (zt_n, "偏多" if zt_n >= 80 else "中性" if zt_n >= 40 else "偏少", 100 * zbr,
            "高" if zbr >= 0.3 else "低", int(today.get("max_board") or 0),
            "n/a" if not prem else "%+.2f%%" % prem["mean"],
            "n/a" if promo is None else "%.0f%%" % (100 * promo), dt_n))
L.append("  ⚠️ 温度 T（6 指标 60 日分位）需 run_review_daily.py 累积样本，本简版不计算。")
L.append("")
L.append("【十、口径声明】")
L.append("  1) 跌停明细接口常返回 0 条，跌停家数取接口 tc。")
L.append("  2) 晋级率用「今日连板家数 / 昨日涨停家数」，不用 zttj.days>=2（含“3天2板”会虚高）。")
L.append("  3) 昨涨停溢价按接口返回样本计，分页偶有缺失。")

open("output/review_%s.txt" % day, "w", encoding="utf-8", newline="").write("\n".join(L) + "\n")
print("[brief] 已写入 output/review_%s.txt（%d 行）" % (day, len(L)))
