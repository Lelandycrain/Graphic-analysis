# -*- coding: utf-8 -*-
"""复盘数据层：30 个交易日涨停/炸板/跌停池 + 概念成分 + 概念涨幅榜（不用 baostock）。"""
import json
import sys
import time

import pandas as pd
import requests

UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
UT = "7eea3edcaed734bea9cbfc24409ed989"
TODAY = sys.argv[1] if len(sys.argv) > 1 else pd.Timestamp.today().strftime("%Y%m%d")
TAG = TODAY


def get(url, params, timeout=8):
    for _ in range(2):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code == 200:
                return r.json()
        except Exception:  # noqa: BLE001
            time.sleep(0.4)
    return None


def pool(kind, date):
    js = get("https://push2ex.eastmoney.com/getTopic%sPool" % kind,
             {"ut": UT, "dpt": "wz.ztzt", "Pageindex": "0", "pagesize": "400",
              "sort": "fbt:asc", "date": date})
    d = ((js or {}).get("data") or {})
    return d.get("pool") or [], int(d.get("tc") or 0)


# 1) 交易日 = 缓存指数日线尾部 + 11-09~11-23 工作日
dates = []
try:
    idx = pd.read_pickle("data/cache/index_daily_sh000002_20240101_20261106.pkl")
    col = "date" if "date" in idx.columns else "日期"
    dates = [d.strftime("%Y%m%d") for d in pd.to_datetime(idx[col], errors="coerce").dropna()]
except Exception:  # noqa: BLE001
    pass
dates = sorted(set(dates + pd.bdate_range(end=TODAY, periods=12).strftime("%Y%m%d").tolist()))[-30:]

# 2) 逐日池
hist = {}
for d in dates:
    zt, zt_tc = pool("ZT", d)
    zb, zb_tc = pool("ZB", d)
    dt, dt_tc = pool("DT", d)
    hist[d] = {"zt_n": zt_tc or len(zt), "zb_n": zb_tc or len(zb), "dt_n": dt_tc or len(dt),
               "max_board": max([int(x.get("lbc") or 1) for x in zt], default=0),
               "lianban_n": sum(1 for x in zt if int(x.get("lbc") or 1) >= 2),
               "zt_pool": zt, "zb_pool": zb, "dt_pool": dt}

# 3) 概念成分
CONCEPTS = [("BK1145", "机器人执行器"), ("BK1184", "人形机器人"), ("BK1100", "减速器"),
            ("BK1793", "物理AI"), ("BK1761", "AI视频"), ("BK1082", "噪声防治"),
            ("BK1638", "最近多板"), ("BK1717", "题材股"), ("BK0816", "昨日连板"),
            ("BK1630", "昨日首板")]
members = {}
if "--skip-concepts" in sys.argv:
    print("[fetch] 跳过东财概念成分（用 THS 缓存）", flush=True)
else:
    for code, name in CONCEPTS:
        js = get("https://push2.eastmoney.com/api/qt/clist/get",
                 {"pn": "1", "pz": "700", "po": "1", "np": "1", "fltt": "2", "invt": "2",
                  "fid": "f3", "fs": "b:%s" % code, "fields": "f3,f12,f14"})
        rows = ((js or {}).get("data") or {}).get("diff") or []
        members[code] = {"name": name, "n": len(rows),
                         "codes": [str(r.get("f12")).zfill(6) for r in rows if r.get("f12")],
                         "pct": {str(r.get("f12")).zfill(6): r.get("f3") for r in rows if r.get("f12")}}

# 4) 概念板块涨幅榜
board = []
if "--skip-concepts" not in sys.argv:
    js = get("https://push2.eastmoney.com/api/qt/clist/get",
             {"pn": "1", "pz": "30", "po": "1", "np": "1", "fltt": "2", "invt": "2",
              "fid": "f3", "fs": "m:90 t:3", "fields": "f3,f12,f14,f104,f105"})
    board = [{"code": r.get("f12"), "name": r.get("f14"), "pct": r.get("f3"),
              "up": r.get("f104"), "down": r.get("f105")}
             for r in (((js or {}).get("data") or {}).get("diff") or [])]

json.dump({"today": TODAY, "dates": dates, "hist": hist, "members": members, "board": board},
          open("_rv_data.json", "w", encoding="utf-8"), ensure_ascii=False)
json.dump({"dates": len(dates), "last3": dates[-3:],
           "days_with_zt": sum(1 for v in hist.values() if v["zt_n"]),
           "concepts": {k: v["n"] for k, v in members.items()}, "board_top": board[:5]},
          open("_rv_data_probe.txt", "w", encoding="utf-8", newline=""), ensure_ascii=False)
