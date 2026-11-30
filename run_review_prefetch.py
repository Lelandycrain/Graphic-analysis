# -*- coding: utf-8 -*-
"""复盘前的**数据预取**（一键流程的第 ② 步）：先补数据，再复盘。

做什么
-----
1. 取当日「涨停池（THS）+ 炸板/跌停（东财）」的代码 → `review_bars.ensure_bars()`
   **用同花顺补齐这些票的日线到 T 日**；
2. 刷新 5 个板块基准指数到 T 日（腾讯），并把当日收盘**追加进** `data/cache/index_dev/*.csv`；
3. 把全 A 名称清单刷到缓存（做「字辈」基准率用，新浪）。

数据源优先级：**同花顺 > 东财 > 其他**（见 `src/data/source_priority.py` 与文档 §0.5）。

用法：
    py run_review_prefetch.py                      # 自动取最近交易日
    py run_review_prefetch.py 20261126
    py run_review_prefetch.py 20261126 --no-bars   # 只刷指数/名称
"""
from __future__ import annotations

import datetime as dt
import io
import os
import sys

try:                                   # v7.19：win 控制台默认 GBK，遇到 ⚠️ 会 UnicodeEncodeError
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.data.review_bars import (IDX_DIR, ensure_bars, index_closes,  # noqa: E402
                                  last_date, load_index_map)

UA_THS = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
          "Referer": "https://data.10jqka.com.cn/"}
UA_EM = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
UT = "7eea3edcaed734bea9cbfc24409ed989"
FIELDS = ("199112,10,9001,330323,330324,330325,9002,330329,133971,133970,"
          "1968584,3475914,9004,9005")
BENCH = ["000002", "399107", "399102", "000688", "899050"]


def ths_codes(date: str):
    out = []
    for page in (1, 2, 3):
        u = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=%d&limit=100"
             "&field=%s&filter=HS,GEM2STAR&order_field=330324&order_type=0&date=%s"
             % (page, FIELDS, date))
        try:
            d = (requests.get(u, headers=UA_THS, timeout=12).json() or {}).get("data") or {}
        except Exception:  # noqa: BLE001
            break
        info = d.get("info") or []
        out += [str(x.get("code")).zfill(6) for x in info]
        if len(out) >= int((d.get("page") or {}).get("total") or 0) or not info:
            break
    return out


def hithink_codes(date: str):
    """官方池取当日「涨停+炸板+跌停」代码（一把到位，替代网页 3 页 + 东财 2 次）。

    v7.12：官方优先；未配 Key / 失败返回 None，由调用方回退抓取。
    """
    try:
        from src.data import hithink as H

        if not H.enabled():
            return None
        out = set()
        for fn in (H.limit_up_pool, H.limit_break_pool, H.limit_down_pool):
            for x in fn(date):
                c = str(x.get("ticker") or "").zfill(6)
                if c and c != "000000":
                    out.add(c)
        return sorted(out)
    except Exception:  # noqa: BLE001
        return None


def em_codes(kind: str, date: str):
    try:
        r = requests.get("https://push2ex.eastmoney.com/getTopic%sPool" % kind,
                         params={"ut": UT, "dpt": "wz.ztzt", "Pageindex": "0",
                                 "pagesize": "400", "sort": "fbt:asc", "date": date},
                         headers=UA_EM, timeout=10)
        d = (r.json() or {}).get("data") or {}
        return [str(x.get("c")).zfill(6) for x in (d.get("pool") or [])]
    except Exception:  # noqa: BLE001
        return []


def pick_date(arg):
    if arg:
        return arg
    today = dt.date.today()
    try:                                   # v7.12：官方交易日历（更快更准）
        from src.data import hithink as _H

        if _H.enabled():
            _days = _H.trading_days((today - dt.timedelta(days=20)).strftime("%Y%m%d"),
                                    today.strftime("%Y%m%d"))
            _past = [d for d in _days if d <= today.strftime("%Y%m%d")]
            if _past:
                return _past[-1]
    except Exception:  # noqa: BLE001
        pass
    for back in range(0, 12):
        s = (today - dt.timedelta(days=back)).strftime("%Y%m%d")
        try:
            u = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=1&limit=1"
                 "&field=199112,10,9001&filter=HS,GEM2STAR&date=%s" % s)
            js = requests.get(u, headers=UA_THS, timeout=10).json() or {}
            if js.get("status_code") == 0 and int(
                    ((js.get("data") or {}).get("page") or {}).get("total") or 0) > 0:
                return s
        except Exception:  # noqa: BLE001
            continue
    return today.strftime("%Y%m%d")



def refresh_index_csv(code: str, end: str) -> str:
    """把指数到 end 的收盘追加进 index_dev/{code}.csv（不覆盖已有行）。"""
    p = os.path.join(IDX_DIR, "%s.csv" % code)
    os.makedirs(IDX_DIR, exist_ok=True)
    have = {}
    if os.path.exists(p):
        try:
            d = pd.read_csv(p)
            for dt_, c in zip(d["date"], d["close"]):
                have[str(dt_)[:10]] = float(c)
        except Exception:  # noqa: BLE001
            have = {}
    ser = index_closes(code, 70)
    lim = "%s-%s-%s" % (end[:4], end[4:6], end[6:8])
    add = 0
    for dt_ in sorted(ser):
        if dt_ <= lim and dt_ not in have:
            have[dt_] = ser[dt_]
            add += 1
    if add or not os.path.exists(p):
        with io.open(p, "w", encoding="utf-8", newline="") as fh:
            fh.write("date,close,preclose,pct_chg\n")
            prev = None
            for dt_, c in sorted(have.items()):
                pct = "" if not prev else "%.6f" % (100 * (c / prev - 1))
                fh.write("%s,%.4f,%s,%s\n"
                         % (dt_, c, ("%.4f" % prev) if prev else "", pct))
                prev = c
    return "%s:+%d(共%d)" % (code, add, len(have))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    date = pick_date(args[0] if args else None)
    no_bars = "--no-bars" in sys.argv
    print("预取目标日：%s" % date)
    os.makedirs("output", exist_ok=True)
    rep = ["=== 复盘预取 %s ===" % date]

    if no_bars:
        rep.append("① 个股日线：跳过（--no-bars）")
    else:
        codes = hithink_codes(date)          # v7.12 官方优先
        src_note = "官方池"
        if not codes:
            codes = sorted(set(ths_codes(date)) | set(em_codes("ZB", date))
                           | set(em_codes("DT", date)))
            src_note = "THS 网页 + 东财"
        rep.append("① 待补日线（%s）：涨停+炸板+跌停 共 %d 只" % (src_note, len(codes)))
        res = ensure_bars(codes, date)
        rep.append("   %s" % res.get("_", "-"))
        lim = "%s-%s-%s" % (date[:4], date[4:6], date[6:8])
        miss = [c for c in codes if (last_date(c) or "") < lim]
        if miss:
            rep.append("   ⚠️ 仍缺当日日线 %d 只：%s" % (len(miss), "、".join(miss[:10])))

    out = []
    for code in BENCH:
        try:
            out.append(refresh_index_csv(code, date))
        except Exception as e:  # noqa: BLE001
            out.append("%s:ERR %s" % (code, type(e).__name__))
    im = load_index_map(BENCH, 70)
    rep.append("② 基准指数（腾讯）：%s" % "、".join(out))
    rep.append("   覆盖：%s" % "、".join("%s→%s" % (k, max(v)) for k, v in im.items()))

    try:
        from run_name_meme_check import all_a_names

        uni = all_a_names()
        rep.append("③ 全 A 名称（新浪）：%d 只（data/cache/all_a_names.json）" % len(uni))
    except Exception as e:  # noqa: BLE001
        rep.append("③ 全 A 名称：失败 %s" % type(e).__name__)

    print("\n".join(rep))
    io.open(os.path.join("output", "prefetch_%s.log" % date), "w",
            encoding="utf-8").write("\n".join(rep) + "\n")


if __name__ == "__main__":
    main()
