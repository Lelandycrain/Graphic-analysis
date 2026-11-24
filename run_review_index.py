# -*- coding: utf-8 -*-
"""取 4 个板块基准指数日线（baostock，指数不复权），供偏离值判据使用。

用法：py run_review_index.py
产物：data/cache/index_dev/{000002,399107,399102,000688}.csv（date/close/pct_chg）
"""
from __future__ import annotations

import os

import pandas as pd

IDX = {"000002": "sh.000002", "399107": "sz.399107",
       "399102": "sz.399102", "000688": "sh.000688"}
CACHE = os.path.join("data", "cache", "index_dev")
os.makedirs(CACHE, exist_ok=True)

import baostock as bs  # noqa: E402

lg = bs.login()
print(f"[index] baostock login={lg.error_code}")
for code, sym in IDX.items():
    p = os.path.join(CACHE, f"{code}.csv")
    if os.path.exists(p) and os.path.getsize(p) > 500:
        print(f"[index] {code} cached")
        continue
    rs = bs.query_history_k_data_plus(sym, "date,close,preclose,pctChg",
                                      start_date="2026-01-01", end_date="2026-12-31",
                                      frequency="d", adjustflag="3")
    rows = []
    while rs.error_code == "0" and rs.next():
        rows.append(rs.get_row_data())
    print(f"[index] {code} rows={len(rows)} err={rs.error_msg[:40]}")
    if rows:
        df = pd.DataFrame(rows, columns=["date", "close", "preclose", "pct_chg"])
        for c in ("close", "preclose", "pct_chg"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df["date"] = pd.to_datetime(df["date"])
        df.to_csv(p, index=False, encoding="utf-8-sig")
bs.logout()
print(f"[index] 完成：{CACHE}")
