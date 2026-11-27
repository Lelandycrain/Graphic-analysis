# -*- coding: utf-8 -*-
"""盘中盘面快照 v2：涨停/炸板/跌停 + 主线（本地 THS 概念缓存）+ 广度 + 资金。"""
from __future__ import annotations

import io
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import requests

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

UA_S = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
UA_T = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
        "Referer": "https://data.10jqka.com.cn/"}
UA_E = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
UT = "7eea3edcaed734bea9cbfc24409ed989"
F = ("199112,10,9001,330323,330324,330325,9002,330329,133971,133970,"
     "1968584,3475914,9004,9005")
D = datetime.now().strftime("%Y%m%d")
L = []


def w(s=""):
    L.append(str(s))


# ① 涨停池（THS）
zt = []
try:
    for pg in range(1, 9):
        u = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=%d&limit=100"
             "&field=%s&filter=HS,GEM2STAR&order_field=330324&order_type=0&date=%s" % (pg, F, D))
        d = (requests.get(u, headers=UA_T, timeout=12).json() or {}).get("data") or {}
        info = d.get("info") or []
        zt += info
        if len(zt) >= int((d.get("page") or {}).get("total") or 0) or not info:
            break
except Exception as e:  # noqa: BLE001
    w("THS 池失败 %s" % type(e).__name__)


def em(kind):
    try:
        r = requests.get("https://push2ex.eastmoney.com/getTopic%sPool" % kind,
                         params={"ut": UT, "dpt": "wz.ztzt", "Pageindex": "0",
                                 "pagesize": "400", "sort": "fbt:asc", "date": D},
                         headers=UA_E, timeout=10)
        d = (r.json() or {}).get("data") or {}
        return d.get("pool") or [], int(d.get("tc") or 0)
    except Exception:  # noqa: BLE001
        return [], 0


zb, zb_n = em("ZB")
dtp, dt_n = em("DT")
# 北交所涨停（THS 池 filter 不支持 BJ → 新浪 hs_bjs 全量，30% 限幅）
bj_zt, bj_amt = [], 0.0
try:
    SINA_BJ = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
               "Market_Center.getHQNodeData?page=%d&num=100&sort=symbol&asc=1"
               "&node=hs_bjs&symbol=&_s_r_a=page")
    for _p in (1, 2, 3, 4):
        r = requests.get(SINA_BJ % _p, headers=UA_S, timeout=8)
        arr = json.loads(r.text) if r.text.strip().startswith("[") else []
        if not arr:
            break
        for x in arr:
            try:
                bj_amt += float(x.get("amount") or 0)
                if float(x.get("changepercent") or 0) >= 29.0:
                    bj_zt.append("%s %s" % (x.get("code"), x.get("name")))
            except Exception:  # noqa: BLE001
                pass
except Exception:  # noqa: BLE001
    pass
zb_rate = 100 * zb_n / (len(zt) + zb_n) if (len(zt) + zb_n) else 0
w("NOW %s｜数据源：涨停池=同花顺（沪深口径）｜炸板/跌停=东财｜北交所=新浪 hs_bjs"
  % datetime.now().strftime("%H:%M:%S"))
w("涨停 **%d**（沪深，THS）+ **%d**（北交所，新浪）= **%d**｜炸板 %d（率 %.1f%%）｜跌停 %d"
  % (len(zt), len(bj_zt), len(zt) + len(bj_zt), zb_n, zb_rate, dt_n))
if bj_zt:
    w("  北交所涨停：%s（成交额 %.1f 亿）" % ("、".join(bj_zt), bj_amt / 1e8))
if zt:
    oa = sorted(float(x.get("order_amount") or 0) for x in zt)
    op = sum(1 for x in zt if int(x.get("open_num") or 0) > 0)
    w("封单 合计 %.1f 亿 / 中位 %.2f 亿｜开过板 %d 家 %.0f%%"
      % (sum(oa) / 1e8, oa[len(oa) // 2] / 1e8, op, 100 * op / len(zt)))
    w("类型 " + "、".join("%s %d" % (k, v) for k, v in
                         Counter(x.get("limit_up_type") or "-" for x in zt).most_common(4)))
    w("高度 " + "、".join("%s %d" % (k, v) for k, v in
                         Counter(x.get("high_days") or "-" for x in zt).most_common(10)))

# ② 主线：用本地 THS 概念缓存统计（不依赖网络）
try:
    SC = json.load(io.open("data/cache/ths_stock_concepts.json", encoding="utf-8"))["data"]
    codes = [str(x.get("code")).zfill(6) for x in zt]
    cc = Counter()
    for c in codes:
        for n in (SC.get(c) or {}).get("c") or []:
            cc[n] += 1
    tot_mem = Counter()
    for c, it in SC.items():
        for n in (it or {}).get("c") or []:
            tot_mem[n] += 1
    w("")
    w("## 概念集中（涨停家数 / 全量成分 / 命中率）")
    for n, k in cc.most_common(10):
        w("   %-18s %2d / %4d = %5.2f%%" % (n, k, tot_mem.get(n, 0),
                                            100 * k / max(tot_mem.get(n, 1), 1)))
    h1 = Counter((SC.get(c) or {}).get("h1") or "未分类" for c in codes)
    w("## 一级行业（涨停家数）：" + "、".join("%s %d" % (k, v) for k, v in h1.most_common(6)))
except Exception as e:  # noqa: BLE001
    w("概念统计失败 %s" % type(e).__name__)

# ③ 广度（新浪全 A）
SINA = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
        "Market_Center.getHQNodeData?page=%d&num=100&sort=symbol&asc=1&node=hs_a"
        "&symbol=&_s_r_a=page")


def pg(i):
    try:
        r = requests.get(SINA % i, headers=UA_S, timeout=6)
        return json.loads(r.text) if r.text.strip().startswith("[") else []
    except Exception:  # noqa: BLE001
        return []


rows = []
with ThreadPoolExecutor(max_workers=10) as ex:
    futs = [ex.submit(pg, i) for i in range(1, 60)]
    for f in as_completed(futs):
        rows += f.result() or []


def pf(x):
    try:
        return float(x.get("changepercent") or 0)
    except Exception:  # noqa: BLE001
        return 0.0


if rows:
    up = sum(1 for x in rows if pf(x) > 0)
    dn = sum(1 for x in rows if pf(x) < 0)
    gt5 = sum(1 for x in rows if pf(x) >= 5)
    lt5 = sum(1 for x in rows if pf(x) <= -5)
    med = sorted(pf(x) for x in rows)[len(rows) // 2]
    w("")
    w("## 广度（%d 只）：涨 %d ｜跌 %d ｜涨跌比 %.2f ｜≥+5%% %d ｜≤−5%% %d ｜中位 %+.2f%%"
      % (len(rows), up, dn, up / max(dn, 1), gt5, lt5, med))

io.open("output/intraday_board.txt", "w", encoding="utf-8").write("\n".join(L))
print("\n".join(L))
