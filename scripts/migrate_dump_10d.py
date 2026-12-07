# -*- coding: utf-8 -*-
"""补最近 10 个交易日全市场日K：官方 market-dumps/daily-k-10d（未复权）→ t_daily_bar(adjust='none')。

与 forward（2024-2026 前复权）不同 adjust，共存，互不覆盖。
用途：让「最近几日」的偏离/回落/成交额等历史计算有日线可取。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd  # noqa: E402

from src.data import db, store  # noqa: E402
from src.data.hithink import dump as D  # noqa: E402


def _force_refresh() -> None:
    """`--fresh`：删除本地 parquet，强制重新下载（官方 dump 每日更新）。"""
    pqpath = os.path.join("data", "cache", "hithink_dumps", "daily-k-10d.parquet")
    for p in (pqpath, pqpath + ".part"):
        try:
            os.remove(p)
        except OSError:
            pass


def _download(pqpath: str, kind: str = "daily-k-10d") -> bool:
    """用官方预签名 URL（5 分钟有效）流式下载 parquet 到本地。"""
    import urllib.request

    url = D.dump_url(kind)
    os.makedirs(os.path.dirname(pqpath), exist_ok=True)
    tmp = pqpath + ".part"
    n = 0
    with urllib.request.urlopen(url, timeout=180) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            n += len(chunk)
    if n <= 1000:
        print("download too small:", n, flush=True)
        return False
    os.replace(tmp, pqpath)
    print("downloaded:", pqpath, n, flush=True)
    return True


def main() -> int:
    pqpath = os.path.join("data", "cache", "hithink_dumps", "daily-k-10d.parquet")
    if os.path.exists(pqpath) and os.path.getsize(pqpath) > 1000:
        print("use existing parquet:", pqpath, flush=True)
    else:
        print("download daily-k-10d ...", flush=True)
        if not _download(pqpath):
            print("download failed:", pqpath, flush=True)
            return 1
    import pyarrow.parquet as pq_arrow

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
            "amount": df["turnover"], "turnover_pct": None, "source": "ths_dump_10d",
        })
        total += store.upsert_df(eng, "t_daily_bar", out[cols],
                                 ("trade_date", "code", "adjust"))
        print("imported:", total, flush=True)
    print("DUMP10D_DONE total:", total, flush=True)
    return 0


if __name__ == "__main__":
    if "--fresh" in sys.argv:
        _force_refresh()
        print("fresh: removed local parquet", flush=True)
    sys.exit(main())
