# -*- coding: utf-8 -*-
"""C1~C4 批量取数：财务（新浪）+ 估值（腾讯）+ 解锁/大事（同花顺 F10）。

用法：
    py run_fin_metrics.py                 # 默认取当日涨停池里的股票
    py run_fin_metrics.py --codes 002579,600467
    py run_fin_metrics.py --date 20261125 --limit 60
    py run_fin_metrics.py --date 20261127 --force-fin   # 强制重取财务（切换 THS 来源时用）
产物：数据库 `t_financial_indicator`（ability='fin'）+ `t_valuation_snapshot`（PE/PB 快照）；
      DB 不可用时才回退 data/cache/fin_metrics.json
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
                                  fetch_tencent, fetch_ths_fin, fetch_ths_page, load_cache,
                                  parse_ths_events, parse_ths_unlock, save_cache)
from src.data import source_priority as SP  # noqa: E402  §0.5 ⑦-1 台账

UA_THS = {"User-Agent": "Mozilla/5.0", "Referer": "https://data.10jqka.com.cn/"}
FIELDS = "199112,10,9001,330323,330324,330325,9002,330329"


def zt_codes(date: str, limit: int = 0) -> list:
    """当日涨停池代码（**统一实现**：`src/data/ths_pool.py`）。"""
    from src.data.ths_pool import limit_up_codes
    return limit_up_codes(date, limit=limit)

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
    _C1 = {}

    def one(code: str) -> None:
        rec = cache.get(code) or {}
        try:
            if ("--force-fin" in sys.argv or not rec.get("fin")
                    or rec.get("fin_year") != year
                    or rec.get("parse") != PARSE_VERSION):
                # C1 财务：**同花顺优先**（api/stock/finance/{code}_main.json），失败降级新浪
                _fin = fetch_ths_fin(code, year)
                if _fin:
                    rec["fin"], rec["fin_src"] = _fin, "ths"
                    _C1["ths"] = _C1.get("ths", 0) + 1
                else:
                    rec["fin"], rec["fin_src"] = fetch_sina_fin(code, year), "sina"
                    _C1["sina"] = _C1.get("sina", 0) + 1
                rec["fin_year"] = year
                rec["parse"] = PARSE_VERSION

            _src = rec.get("fin_src") or "sina"
            _C1[_src] = _C1.get(_src, 0) + 1   # 缓存命中也要记账            rec["unlock"] = parse_ths_unlock(fetch_ths_page(code, "equity"))
            rec["events"] = parse_ths_events(fetch_ths_page(code, "event"), limit=30)
            rec["val"] = val.get(code) or rec.get("val") or {}
            rec["ts"] = date
            cache[code] = rec
        except Exception as e:  # noqa: BLE001
            print("%s ERR %s" % (code, type(e).__name__))

    _wk = int(args[args.index("--workers") + 1]) if "--workers" in args else 4
    print("并发 %d" % _wk)
    with ThreadPoolExecutor(max_workers=_wk) as ex:
        list(ex.map(one, codes))
    save_cache(cache)
    if _C1.get("ths"):
        SP.record("C1财务", "ths")
    if _C1.get("sina"):
        SP.record("C1财务", "sina",
                  "THS finance api 对 %d 只未返回/解析失败（THS 成功 %d 只）"
                  % (_C1.get("sina", 0), _C1.get("ths", 0)))
    SP.record("C3估值", "tencent", "THS F10 估值仅 HTML（value.html 返回 0 字节），腾讯批量 40 只/请求")
    for _ln in SP.format_ledger():
        print(_ln)
    _v = SP.violations()
    if _v:
        print("⚠️ 数据源违规 %d 条（§0.5）" % len(_v))
        raise SystemExit(2)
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
