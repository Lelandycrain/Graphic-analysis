# -*- coding: utf-8 -*-
"""补 10 年全市场日K：官方 market-dumps/daily-k（未复权）导入 t_daily_bar adjust='none'。

不覆盖现有 adjust='forward'（2024-2026 前复权）——不同 adjust 值 = 不同行，共存。
用法：  py scripts/migrate_dump_10y.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd  # noqa: E402

from src.data import db, hithink_dump as D, store  # noqa: E402


def _dstr(v):
    s = str(v).replace("-", "")[:8]
    return "%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) >= 8 else None


def main() -> int:
    pqpath = os.path.join("data", "cache", "hithink_dumps", "daily-k.parquet")
    if os.path.exists(pqpath) and os.path.getsize(pqpath) > 1000:
        print("use existing parquet:", pqpath, flush=True)
    else:
        print("download daily-k ...", flush=True)
        D.download("daily-k")
    import pyarrow.parquet as pq_arrow
    print("reading parquet in batches (20w/batch) ...", flush=True)
    eng = db.get_engine()
    total = 0
    cols = ["trade_date", "code", "adjust", "open", "high", "low", "close",
            "volume", "amount", "turnover_pct", "source"]
    for batch in pq_arrow.ParquetFile(pqpath).iter_batches(batch_size=200000):
        df = batch.to_pandas()
        df["trade_date"] = pd.to_datetime(df["date_ms"] + 8 * 3600 * 1000, unit="ms").dt.date
        df["code"] = df["thscode"].astype(str).str.split(".").str[0].str.zfill(6)
        out = pd.DataFrame({
            "trade_date": df["trade_date"], "code": df["code"], "adjust": "none",
            "open": df["open_price"], "high": df["high_price"],
            "low": df["low_price"], "close": df["close_price"],
            "volume": pd.to_numeric(df["volume"], errors="coerce"),
            "amount": df["turnover"], "turnover_pct": None, "source": "ths_dump",
        })
        total += store.upsert_df(eng, "t_daily_bar", out[cols], ("trade_date", "code", "adjust"))
        print("imported:", total, flush=True)
    print("DUMP_DONE total:", total, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
