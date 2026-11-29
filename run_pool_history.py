# -*- coding: utf-8 -*-
"""回补同花顺涨停池历史（默认近 70 个交易日），用于 60 日情绪温度。

数据源：data.10jqka.com.cn/dataapi/limit_up/limit_up_pool（**支持历史 date**，无需登录）
产物：data/cache/pool_history_ths.json
      [{date, zt, zt_history, zb, seal_rate, zhaban_rate, dt, max_board, lianban}, ...]

用法：
    py run_pool_history.py             # 近 70 个交易日
    py run_pool_history.py --days 120
    py run_pool_history.py --date 20261125   # 只补某一天
    py run_pool_history.py --start 20260316 --end 20260812   # 回补历史区间（T/ΔT 用）
"""
from __future__ import annotations

import io
import json
import os
import sys
import time

import pandas as pd
import requests

from src.factors.pool_temp import parse_pool_stats, recompute_lianban

UA = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
      "Referer": "https://data.10jqka.com.cn/"}
FIELDS = "199112,10,9001,330323,330324,330325,9002,330329"
OUT = os.path.join("data", "cache", "pool_history_ths.json")


def fetch_day(date: str) -> dict:
    """单日：聚合统计 + 涨停池明细（**统一抓取**：`src/data/ths_pool.py`）。

    额外保存 `zt_codes`（当日涨停代码）——供「连板=昨涨停∩今涨停」逐日回溯，
    避免依赖只到某日的历史缓存（曾因 `_rv_data.json` 缺 11-26 导致连板少算 18 家）。
    """
    from src.data.ths_pool import FIELDS_BASIC, fetch_limit_pool

    r = fetch_limit_pool(date, fields=FIELDS_BASIC, sleep=0.2)
    if not r["payload"]:
        return {}
    st = parse_pool_stats(r["payload"], r["rows"])
    st["date"] = date
    st["zt_codes"] = sorted({str(x.get("code")).zfill(6) for x in r["rows"] if x.get("code")})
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
    start = end_arg = None
    if "--days" in args:
        days = int(args[args.index("--days") + 1])
    if "--date" in args:
        only = args[args.index("--date") + 1]
    if "--start" in args:
        start = args[args.index("--start") + 1]
    if "--end" in args:
        end_arg = args[args.index("--end") + 1]

    hist = load_existing()
    if only:
        dates = [only]
    elif start:
        s = pd.Timestamp(start)
        e = pd.Timestamp(end_arg) if end_arg else pd.Timestamp.today().normalize()
        dates = [d.strftime("%Y%m%d") for d in pd.bdate_range(s, e)]
    else:
        end = pd.Timestamp.today().normalize()
        dates = [d.strftime("%Y%m%d")
                 for d in pd.bdate_range(end - pd.tseries.offsets.BDay(days + 10), end)][-days:]
    ok = 0
    LOG = os.path.join("data", "cache", "pool_history_ths.jsonl")
    for n, d in enumerate(dates, 1):
        if (d in hist and hist[d].get("zt") is not None and hist[d].get("zt_codes")
                and not only):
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
    # v7.03：连板/最高板必须用「带代码的池历史」逐日回溯（high_days 的尾数是累计板数，不是连板）
    try:
        from src.data import hithink as _H
        _cal = _H.trading_days(min(hist), max(hist)) if _H.enabled() else None
    except Exception:  # noqa: BLE001
        _cal = None
    recompute_lianban(out, _cal)
    io.open(OUT, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False))
    print("写入 %s：%d 个交易日（本次新增 %d）" % (OUT, len(out), ok))
    _last = out[-1] if out else {}
    print("校准后最新一日：%s 连板(≥2板)=%s 最高板=%s"
          % (_last.get("date"), _last.get("lianban"), _last.get("max_board")))


if __name__ == "__main__":
    main()
