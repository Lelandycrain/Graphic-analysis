# -*- coding: utf-8 -*-
"""回补同花顺涨停池历史（默认近 70 个交易日），用于 60 日情绪温度。

数据源：data.10jqka.com.cn/dataapi/limit_up/limit_up_pool（**支持历史 date**，无需登录）
产物：data/cache/pool_history_ths.json
      [{date, zt, zt_history, zb, seal_rate, zhaban_rate, dt, max_board, lianban}, ...]

用法：
    py run_pool_history.py             # 近 70 个交易日
    py run_pool_history.py --days 120
    py run_pool_history.py --date 20261125   # 只补某一天
"""
from __future__ import annotations

import io
import json
import os
import sys
import time

import pandas as pd
import requests

from src.factors.pool_temp import parse_pool_stats

UA = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
      "Referer": "https://data.10jqka.com.cn/"}
FIELDS = "199112,10,9001,330323,330324,330325,9002,330329"
OUT = os.path.join("data", "cache", "pool_history_ths.json")


def fetch_day(date: str) -> dict:
    """单日：聚合统计 + 涨停池明细（用于最高板/连板家数）。"""
    rows, payload = [], {}
    for page in range(1, 9):
        u = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=%d&limit=100"
             "&field=%s&filter=HS,GEM2STAR&order_field=330324&order_type=0&date=%s"
             % (page, FIELDS, date))
        js = requests.get(u, headers=UA, timeout=12).json() or {}
        data = js.get("data") or {}
        payload = data or payload
        info = data.get("info") or []
        rows += info
        total = int((data.get("page") or {}).get("total") or 0)
        if len(rows) >= total or not info:
            break
        time.sleep(0.2)
    if not payload:
        return {}
    st = parse_pool_stats(payload, rows)
    st["date"] = date
    return st


def load_existing() -> dict:
    try:
        data = json.load(io.open(OUT, encoding="utf-8"))
        return {x["date"]: x for x in data if x.get("date")}
    except Exception:  # noqa: BLE001
        return {}


def main() -> None:
    args = sys.argv[1:]
    days = 70
    only = None
    if "--days" in args:
        days = int(args[args.index("--days") + 1])
    if "--date" in args:
        only = args[args.index("--date") + 1]

    hist = load_existing()
    if only:
        dates = [only]
    else:
        end = pd.Timestamp.today().normalize()
        dates = [d.strftime("%Y%m%d")
                 for d in pd.bdate_range(end - pd.tseries.offsets.BDay(days + 10), end)][-days:]
    ok = 0
    LOG = os.path.join("data", "cache", "pool_history_ths.jsonl")
    for n, d in enumerate(dates, 1):
        if d in hist and hist[d].get("zt") is not None and not only:
            continue
        try:
            st = fetch_day(d)
        except Exception as e:  # noqa: BLE001
            print("%s ERR %s" % (d, type(e).__name__), flush=True)
            continue
        if st.get("zt") is None or st.get("zt") == 0:
            continue
        hist[d] = st
        ok += 1
        with io.open(LOG, "a", encoding="utf-8") as fh:      # 增量落盘，中断不丢
            fh.write(json.dumps(st, ensure_ascii=False) + "\n")
        print("[%d/%d] %s zt=%-3d 炸板=%-3d 封板率=%.0f%% 跌停=%-3d 最高=%d板 连板=%d"
              % (n, len(dates), d, st["zt"], st["zb"], 100 * st["seal_rate"], st["dt"],
                 st["max_board"], st["lianban"]), flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = [hist[k] for k in sorted(hist)]
    io.open(OUT, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False))
    print("写入 %s：%d 个交易日（本次新增 %d）" % (OUT, len(out), ok))


if __name__ == "__main__":
    main()
