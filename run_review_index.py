# -*- coding: utf-8 -*-
"""取 5 个板块基准指数日线（指数不复权），供偏离值判据使用。

用法：py run_review_index.py
产物：data/cache/index_dev/{000002,399107,399102,000688,899050}.csv（date/close/pct_chg）
口径：**只取该板块对应的指数本身**；baostock 取不到时改用东财同一指数代码
      （换数据源≠换指数）。两者都取不到 → 该板块 dev = N/A，**禁止用其它指数替代**。
"""
from __future__ import annotations

import os

import pandas as pd
import requests

IDX = {"000002": "sh.000002", "399107": "sz.399107", "399102": "sz.399102",
       "000688": "sh.000688", "899050": "bj.899050"}
EM_SECID = {"000002": "1.000002", "000688": "1.000688", "399107": "0.399107",
            "399102": "0.399102", "899050": "0.899050"}
CACHE = os.path.join("data", "cache", "index_dev")
os.makedirs(CACHE, exist_ok=True)
TODAY = pd.Timestamp("2026-11-24")
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}


def fetch_em(code: str) -> pd.DataFrame:
    """东财 kline（同一指数代码）。"""
    r = requests.get("https://push2his.eastmoney.com/api/qt/stock/kline/get",
                     params={"secid": EM_SECID[code], "klt": "101", "fqt": "0",
                             "fields1": "f1,f2,f3", "fields2": "f51,f53",
                             "beg": "20250101", "end": "20991231"},
                     headers=UA, timeout=8)
    kl = (((r.json() or {}).get("data") or {}).get("klines") or [])
    rows = [k.split(",")[:2] for k in kl]
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["date", "close"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date", "close"]).sort_values("date")
    df["preclose"] = df["close"].shift(1)
    df["pct_chg"] = (df["close"] / df["preclose"] - 1.0) * 100.0
    return df[["date", "close", "preclose", "pct_chg"]]


def save(code: str, df: pd.DataFrame, src: str) -> None:
    p = os.path.join(CACHE, f"{code}.csv")
    df.to_csv(p, index=False, encoding="utf-8-sig")
    print(f"[index] {code} ← {src} rows={len(df)} 至 {df['date'].max().date()}")


need = []
for code in IDX:
    p = os.path.join(CACHE, f"{code}.csv")
    fresh = False
    if os.path.exists(p) and os.path.getsize(p) > 500:
        try:
            last = pd.to_datetime(pd.read_csv(p)["date"], errors="coerce").max()
            fresh = last is not pd.NaT and last.normalize() >= TODAY
        except Exception:  # noqa: BLE001
            fresh = False
    if fresh:
        print(f"[index] {code} cached（已到 {TODAY.date()}）")
    else:
        need.append(code)

if need:
    import baostock as bs  # noqa: E402

    lg = bs.login()
    print(f"[index] baostock login={lg.error_code}")
    for code in need:
        rs = bs.query_history_k_data_plus(IDX[code], "date,close,preclose,pctChg",
                                          start_date="2025-11-01", end_date="2026-12-31",
                                          frequency="d", adjustflag="3")
        rows = []
        while rs.error_code == "0" and rs.next():
            rows.append(rs.get_row_data())
        if rows:
            df = pd.DataFrame(rows, columns=["date", "close", "preclose", "pct_chg"])
            for c in ("close", "preclose", "pct_chg"):
                df[c] = pd.to_numeric(df[c], errors="coerce")
            df["date"] = pd.to_datetime(df["date"])
            save(code, df, "baostock")
            continue
        print(f"[index] {code} baostock rows=0（{rs.error_msg[:30]}）→ 试东财同一代码")
        try:
            df = fetch_em(code)
        except Exception as e:  # noqa: BLE001
            df, e = pd.DataFrame(), e
            print(f"[index] {code} 东财失败：{e}")
        if not df.empty:
            save(code, df, "eastmoney")
        else:
            print(f"[index] {code} 不可得 → 该板块 dev = N/A（**不做指数替代**）")
    bs.logout()
print(f"[index] 完成：{CACHE}")
