# -*- coding: utf-8 -*-
"""C1~C4 批量取数：财务（新浪）+ 估值（腾讯）+ 解锁/大事（同花顺 F10）。

用法：
    py run_fin_metrics.py                 # 默认取当日涨停池里的股票
    py run_fin_metrics.py --codes 002579,600467
    py run_fin_metrics.py --date 20261125 --limit 60
产物：data/cache/fin_metrics.json   {code: {fin:{...}, val:{...}, unlock:[...], events:[...], ts:...}}
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from src.data.fin_metrics import (PARSE_VERSION, append_pe_snapshot, fetch_sina_fin,
                                  fetch_tencent, fetch_ths_page, load_cache,
                                  parse_ths_events, parse_ths_unlock, save_cache)

UA_THS = {"User-Agent": "Mozilla/5.0", "Referer": "https://data.10jqka.com.cn/"}
FIELDS = "199112,10,9001,330323,330324,330325,9002,330329"


def zt_codes(date: str, limit: int = 0) -> list:
    """当日涨停池代码（**翻页取满**，v6.72）。

    旧版只取 page=1&limit=100 → 极端行情（413 家）会静默截断成 100 只。
    现改为按 `limit_up_count.today.num` 翻页，最多 8 页；`limit>0` 时再截断。
    """
    FIELDS_FULL = ("199112,10,9001,330323,330324,330325,9002,330329,133971,133970,"
                   "1968584,3475914,9004,9005")
    out, total = [], 0
    for page in range(1, 9):
        u = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=%d&limit=100"
             "&field=%s&filter=HS,GEM2STAR&order_field=330324&order_type=0&date=%s"
             % (page, FIELDS_FULL, date))
        try:
            d = (requests.get(u, headers=UA_THS, timeout=12).json() or {}).get("data") or {}
        except Exception:  # noqa: BLE001
            break
        info = d.get("info") or []
        luc = d.get("limit_up_count") or {}
        if not total and isinstance(luc, dict) and luc.get("today"):
            total = int((luc["today"] or {}).get("num") or 0)
        out += [str(x.get("code")).zfill(6) for x in info]
        if not info or (total and len(out) >= total) or len(out) >= 800:
            break
    out = list(dict.fromkeys(out))
    if limit > 0:
        out = out[:limit]
    return out


def main() -> None:
    args = sys.argv[1:]
    date = args[args.index("--date") + 1] if "--date" in args else time.strftime("%Y%m%d")
    if "--codes" in args:
        codes = [c.strip().zfill(6) for c in args[args.index("--codes") + 1].split(",")]
    else:
        lim = int(args[args.index("--limit") + 1]) if "--limit" in args else 0
        codes = zt_codes(date, limit=lim)
    if not codes:
        print("无股票池（%s）" % date)
        return
    cache = load_cache()
    year = int(date[:4])
    print("股票 %d 只（%s）" % (len(codes), date))

    # 估值：腾讯批量
    val = fetch_tencent(codes)

    def one(code: str) -> None:
        rec = cache.get(code) or {}
        try:
            if (not rec.get("fin") or rec.get("fin_year") != year
                    or rec.get("parse") != PARSE_VERSION):
                rec["fin"] = fetch_sina_fin(code, year)
                rec["fin_year"] = year
                rec["parse"] = PARSE_VERSION
            rec["unlock"] = parse_ths_unlock(fetch_ths_page(code, "equity"))
            rec["events"] = parse_ths_events(fetch_ths_page(code, "event"), limit=30)
            rec["val"] = val.get(code) or rec.get("val") or {}
            rec["ts"] = date
            cache[code] = rec
        except Exception as e:  # noqa: BLE001
            print("%s ERR %s" % (code, type(e).__name__))

    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(one, codes))
    save_cache(cache)
    snap = append_pe_snapshot(date, val)          # I3：每日 PE/PB 快照（日后算分位）
    ok_fin = sum(1 for c in codes if (cache.get(c) or {}).get("fin"))
    ok_val = sum(1 for c in codes if (cache.get(c) or {}).get("val"))
    ok_unl = sum(1 for c in codes if (cache.get(c) or {}).get("unlock"))
    print("完成：财务 %d/%d｜估值 %d/%d｜解禁表 %d/%d → %s"
          % (ok_fin, len(codes), ok_val, len(codes), ok_unl, len(codes),
             os.path.join("data", "cache", "fin_metrics.json")))
    if snap:
        print("PE 快照：%d 只｜PE 中位 %s｜PB 中位 %s → data/cache/pe_history.csv"
              % (snap["n"], snap.get("pe_median"), snap.get("pb_median")))


if __name__ == "__main__":
    main()
