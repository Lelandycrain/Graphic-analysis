# -*- coding: utf-8 -*-
"""快速复盘（东财 clist 被拦时的可用通道）。

用法：py run_review_quick.py [YYYYMMDD]      # 默认 20261125

数据源（**只用当前可用的**）：
    涨停/炸板/跌停池  push2ex（东财，可用）
    指数日线          baostock（sh.000001 / sz.399001 / sz.399006）
    概念/地域/行业    本地 THS 缓存（data/cache/ths_*.json）
    昨日涨停溢价      东财 getTopicPreviousZTPool（不可用时退化为“仅今日仍涨停”部分样本，并标注）

产物：output/review_<date>.txt
"""
import io
import json
from collections import Counter

import pandas as pd
import requests

from src.factors.chain_heat import board_heat, chain_strength, format_board_line, list_themes

UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
UT = "7eea3edcaed734bea9cbfc24409ed989"
D, PREV = "20261125", "20261124"
import sys as _sys

if len(_sys.argv) > 1:
    D = _sys.argv[1]
    _prev = pd.Timestamp(D) - pd.tseries.offsets.BDay(1)
    PREV = _prev.strftime("%Y%m%d")
O = io.open("output/review_%s.txt" % D, "w", encoding="utf-8")


def log(s=""):
    O.write(str(s) + "\n")
    O.flush()


def pool(kind, date, size=400):
    try:
        r = requests.get("https://push2ex.eastmoney.com/getTopic%sPool" % kind,
                         params={"ut": UT, "dpt": "wz.ztzt", "Pageindex": "0",
                                 "pagesize": str(size), "sort": "fbt:asc", "date": date},
                         headers=UA, timeout=10)
        d = (r.json() or {}).get("data") or {}
        return d.get("pool") or [], int(d.get("tc") or 0)
    except Exception as e:  # noqa: BLE001
        log("[warn] pool %s %s %s" % (kind, date, type(e).__name__))
        return [], 0


zt, zt_n = pool("ZT", D)
zb, zb_n = pool("ZB", D)
dt, dt_n = pool("DT", D)
pzt, _ = pool("ZT", PREV)
try:
    r = requests.get("https://push2ex.eastmoney.com/getTopicPreviousZTPool",
                     params={"ut": UT, "dpt": "wz.ztzt", "Pageindex": "0", "pagesize": "400",
                             "sort": "zs:desc", "date": D}, headers=UA, timeout=10)
    pzp = ((r.json() or {}).get("data") or {}).get("pool") or []
except Exception:  # noqa: BLE001
    pzp = []
zt_n, zb_n, dt_n = zt_n or len(zt), zb_n or len(zb), dt_n or len(dt)

IDX = {}
try:
    import baostock as bs

    bs.login()
    for code, nm in (("sh.000001", "上证"), ("sz.399001", "深成"), ("sz.399006", "创业板")):
        rs = bs.query_history_k_data_plus(code, "date,close,preclose,pctChg",
                                          start_date="2026-11-20", end_date="2026-11-25",
                                          frequency="d", adjustflag="3")
        rows = []
        while rs.error_code == "0" and rs.next():
            rows.append(rs.get_row_data())
        if rows:
            IDX[nm] = (float(rows[-1][1]), float(rows[-1][3]))
    bs.logout()
except Exception as e:  # noqa: BLE001
    log("[warn] baostock %s" % type(e).__name__)

lbc = [int(x.get("lbc") or 1) for x in zt]
max_board = max(lbc) if lbc else 0
lianban = sum(1 for v in lbc if v >= 2)
zb_rate = zb_n / (zt_n + zb_n) if (zt_n + zb_n) else 0
prev_codes = {str(x.get("c")).zfill(6) for x in pzt}
today_map = {str(x.get("c")).zfill(6): x for x in zt}
jinji = sum(1 for c in prev_codes if c in today_map)
jinji_rate = jinji / len(prev_codes) if prev_codes else 0
pcts = []
for _sort in ("zs:desc", "zdp:desc", "fbt:asc"):
    try:
        r = requests.get("https://push2ex.eastmoney.com/getTopicPreviousZTPool",
                         params={"ut": UT, "dpt": "wz.ztzt", "Pageindex": "0",
                                 "pagesize": "400", "sort": _sort, "date": D},
                         headers=UA, timeout=10)
        js = r.json() or {}
        rows = ((js.get("data") or {}).get("pool") or [])
        if rows:
            pcts = [float(x.get("zdp") or 0) for x in rows]
            break
    except Exception:  # noqa: BLE001
        continue
partial_premium = False
if not pcts:
    pcts = [float(x.get("zdp") or 0) for c, x in today_map.items() if c in prev_codes]
    partial_premium = True
premium = sum(pcts) / len(pcts) if pcts else None
up_share = (sum(1 for p in pcts if p > 0) / len(pcts)) if pcts else None
hy = Counter(x.get("hybk") or "?" for x in zt)
fbt = Counter()
for x in zt:
    t = int(x.get("fbt") or 0)
    hhmm = t // 100
    fbt["竞价" if hhmm < 930 else "9:30-10:00" if hhmm < 1000 else
        "10:00-11:30" if hhmm < 1130 else "13:00-14:00" if hhmm < 1400 else "14:00 后"] += 1
seal = []
for x in zt:
    f, s = float(x.get("fund") or 0), float(x.get("ltsz") or 0)
    if f > 0 and s > 0:
        seal.append((f / s, x.get("n"), str(x.get("c")).zfill(6), int(x.get("lbc") or 1)))
SC = json.load(open("data/cache/ths_stock_concepts.json", encoding="utf-8"))["data"]
CONC, REG = {}, {}
for c, it in SC.items():
    if not isinstance(it, dict):
        continue
    for n in it.get("c") or []:
        CONC.setdefault(n, set()).add(c)
    r = (it.get("r") or "").strip()
    if r:
        REG.setdefault(r, set()).add(c)
IMAP = json.load(open("data/cache/ths_industry_map.json", encoding="utf-8")).get("industries") or {}
IND = {}
for h1, v1 in IMAP.items():
    for h2, v2 in v1.items():
        for h3, codes in v2.items():
            IND[h3] = {"name": h3, "codes": codes}

zt_codes = set(today_map)
conc_hits = sorted(((n, len(zt_codes & cs), len(cs)) for n, cs in CONC.items()),
                   key=lambda x: -x[1])[:8]

log("# %s 复盘（push2ex 池 + baostock 指数 + 本地 THS 缓存）" % D)
log("")
log("## 大盘")
for nm, (close, pct) in IDX.items():
    log("  %s: %.2f（%+.2f%%）" % (nm, close, pct))
log("")
log("## X1 情绪")
log("  涨停 %d｜炸板 %d（率 %.1f%%）｜跌停 %d｜最高 %d 板｜连板 %d"
    % (zt_n, zb_n, 100 * zb_rate, dt_n, max_board, lianban))
if premium is not None and not partial_premium:
    log("  昨涨停今日溢价 %+.2f%%（上涨 %.0f%%）｜晋级率 %.0f%%（%d/%d）"
        % (premium, 100 * (up_share or 0), 100 * jinji_rate, jinji, len(prev_codes)))
elif premium is not None:
    log("  昨涨停今日溢价 **N/A**（全样本接口不可用；仅能取到今日仍涨停的 %d 只，均值 %+.2f%% 有偏，不采用）"
        "｜晋级率 %.0f%%（%d/%d）" % (len(pcts), premium, 100 * jinji_rate, jinji, len(prev_codes)))
log("  首封时间：%s" % " ｜ ".join("%s %d" % (k, v) for k, v in fbt.most_common()))
if seal:
    ss = sorted(s for s, *_ in seal)
    log("  封单/流通 中位 %.2f%%（样本 %d）" % (100 * ss[len(ss) // 2], len(ss)))
log("")
log("## C6 梯队")
log("  " + " ｜ ".join("%d板 %d 家" % (b, n) for b, n in sorted(Counter(lbc).items(), reverse=True)[:6]))
top = sorted([x for x in zt if int(x.get("lbc") or 1) >= 3],
             key=lambda x: (-int(x.get("lbc") or 1), -float(x.get("fund") or 0)))[:6]
for x in top:
    log("  %s %s %d板｜封单 %.2f亿｜炸板 %d 次"
        % (str(x.get("c")).zfill(6), x.get("n"), int(x.get("lbc") or 1),
           float(x.get("fund") or 0) / 1e8, int(x.get("zbc") or 0)))
log("")
log("## I5 行业（东财行业名，涨停家数）Top8")
for n, c in hy.most_common(8):
    log("  %s: %d" % (n, c))
log("## I5 概念集中度 Top8（THS 全量成分）")
for n, hit, tot in conc_hits:
    log("  %s: 涨停 %d／成分 %d = %.1f%%" % (n, hit, tot, 100 * hit / tot if tot else 0))
log("")
rows = [{"code": str(x.get("c")), "name": x.get("n"), "lbc": x.get("lbc")} for x in zt]
zbr = [{"code": str(x.get("c")), "name": x.get("n")} for x in zb]
MEM = {"THS%d" % i: {"name": n, "codes": list(v)} for i, (n, v) in enumerate(CONC.items())}
log("## I5 产业链（chain_map × THS 概念）")
for t in list_themes():
    r = chain_strength(t, rows, MEM, zb_rows=zbr, tag_field="tags")
    if r.get("error") or not r.get("n_chain_zt"):
        log("  [%s] 链内涨停 0" % t)
        continue
    log("  [%s] 链内涨停 %d｜炸板 %d｜位置 %s｜瓶颈 %s"
        % (t, r["n_chain_zt"], r.get("n_chain_zb", 0), r["position"],
           ",".join(r.get("bottleneck") or []) or "-"))
    for row in r["rows"]:
        if row["n_zt"] or row.get("n_zb"):
            log("     · %s·%s: 涨停 %d/%d（%.1f%%）最高 %d 板｜炸 %d"
                % (row["role_cn"], row["segment"], row["n_zt"], row["n_member"],
                   100 * (row["ratio_of_member"] or 0), row["max_board"], row.get("n_zb", 0)))
log("")
log("## I5 地域")
log("  " + format_board_line(board_heat({k: {"name": k, "codes": list(v)} for k, v in REG.items()},
                                         rows, zbr, top=6), "地域（涨停/炸板）"))
log("## I5 行业三级")
log("  " + format_board_line(board_heat(IND, rows, zbr, top=6, min_member=3), "行业三级（涨停/炸板）"))
O.close()
print("done")
