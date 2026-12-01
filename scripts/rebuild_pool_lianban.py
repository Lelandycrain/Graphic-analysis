# -*- coding: utf-8 -*-
"""重算池历史的「连板 / 最高板」（v7.03 口径修正，一次性的维护脚本，可重复执行）。

背景：旧口径解析 `high_days`（"4天3板"）→ 把累计板数当连板数，
      11-27 报 38 家 / 7 板；官方 `continue_day_cnt` 为 29 家 / 6 板。

用法：
    py rebuild_pool_lianban.py            # 用官方交易日历（需 Key）；无 Key 用本地指数日历
    py rebuild_pool_lianban.py --check    # 只比对某个日期，不写文件

产物：原地更新 data/cache/pool_history_ths.json（新增 max_board_today / lianban_cnt，
      旧值留档为 max_board_legacy / lianban_legacy）
"""
from __future__ import annotations

import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.factors.pool_temp import recompute_lianban  # noqa: E402

P = os.path.join("data", "cache", "pool_history_ths.json")
CHECK = "--check" in sys.argv
DATE = next((a for a in sys.argv[1:] if a.isdigit() and len(a) == 8), "20261127")


def calendar_from_api(dates):
    """官方交易日历（权威）；失败返回 None。"""
    try:
        from src.data import hithink as H
        if not H.enabled():
            return None
        start, end = min(dates), max(dates)
        days = H.trading_days(start, end)
        return days or None
    except Exception:  # noqa: BLE001
        return None


def calendar_from_index(dates):
    """本地指数 CSV 的日期（次优：覆盖不足时回退到“数据自身日期”）。"""
    import glob

    import pandas as pd

    out = set()
    for p in glob.glob(os.path.join("data", "cache", "index_dev", "*.csv")):
        try:
            d = pd.read_csv(p, usecols=["date"])
            out |= set(pd.to_datetime(d["date"], errors="coerce")
                       .dt.strftime("%Y%m%d").dropna().tolist())
        except Exception:  # noqa: BLE001
            continue
    return sorted(x for x in out if min(dates) <= x <= max(dates)) or None


rows = json.load(io.open(P, encoding="utf-8"))
dates = [str(x.get("date")) for x in rows if x.get("date")]
cal = calendar_from_api(dates)
src = "官方交易日历"
if not cal:
    cal = calendar_from_index(dates)
    src = "本地指数日历"
if not cal:
    cal = sorted(dates)
    src = "数据自身日期（可能跨节假日断链）"

recompute_lianban(rows, cal)
cur = next((x for x in rows if str(x.get("date")) == DATE), None)
print("日历来源：%s（%d 个交易日，%s~%s）" % (src, len(cal), cal[0], cal[-1]))
if cur:
    print("%s：涨停 %s｜连板(≥2板) %s（旧 %s）｜最高板 %s（旧 %s）"
          % (DATE, cur.get("zt"), cur.get("lianban"), cur.get("lianban_legacy"),
             cur.get("max_board"), cur.get("max_board_legacy")))
else:
    print("⚠️ 未找到 %s 的记录" % DATE)

if CHECK:
    print("--check：不写文件")
    raise SystemExit(0)

json.dump(rows, io.open(P, "w", encoding="utf-8"), ensure_ascii=False)
print("已写回 %s（%d 天）" % (P, len(rows)))
