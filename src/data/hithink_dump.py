# -*- coding: utf-8 -*-
"""同花顺 Market Dumps（全市场 Parquet）下载与校验（B2）。

文档：/api/dump/market-dumps/<kind>/download-url → S3 预签名（**5 分钟有效**）
    daily-k            10 年全量日 K      （adjusted=none，未复权）
    daily-k-10d        最近 10 个交易日
    adjustment-factors 复权事件（分红/送股/配股）

设计：**流式下载到本地缓存**，落盘后立即把 URL 丢弃（不写日志、不进 JSON）。
     文件按 kind 命名，重复下载覆盖（dump 本身就是快照）。
"""
from __future__ import annotations

import io
import json
import os
from typing import Any, Dict, Optional

import pandas as pd

from src.data import hithink as H

DUMP_DIR = os.path.join("data", "cache", "hithink_dumps")
KINDS = ("daily-k", "daily-k-10d", "adjustment-factors")


def _path(kind: str) -> str:
    return os.path.join(DUMP_DIR, "%s.parquet" % kind)


def download(kind: str = "daily-k-10d", timeout: int = 300,
             chunk: int = 1 << 20) -> Dict[str, Any]:
    """取签名 → 流式下载 → 返回 {path, bytes, rows_hint}。

    ⚠️ 预签名 5 分钟过期：因此「取链接」与「下载」必须紧邻，不缓存 URL。
    """
    if kind not in KINDS:
        raise ValueError("kind ∈ %s" % (KINDS,))
    url = H.dump_url(kind)
    os.makedirs(DUMP_DIR, exist_ok=True)
    dst = _path(kind)
    tmp = dst + ".part"
    n = 0
    import requests

    with requests.get(url, stream=True, timeout=timeout) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for b in r.iter_content(chunk):
                if b:
                    f.write(b)
                    n += len(b)
    os.replace(tmp, dst)
    return {"path": dst, "bytes": n}


def load(kind: str = "daily-k-10d", columns: Optional[list] = None) -> pd.DataFrame:
    """读 Parquet（未下载会报错，先 download）。"""
    p = _path(kind)
    if not os.path.exists(p):
        raise FileNotFoundError("未下载：%s（先运行 download('%s')）" % (p, kind))
    return pd.read_parquet(p, columns=columns)


def to_daily(df: pd.DataFrame) -> pd.DataFrame:
    """统一成项目内日线列名（date/ticker/open/high/low/close/volume/amount）。"""
    d = df.copy()
    d["date"] = pd.to_datetime(d["date_ms"], unit="ms", utc=True).dt.tz_convert(
        "Asia/Shanghai").dt.strftime("%Y%m%d")
    d["ticker"] = d["thscode"].astype(str).str.split(".").str[0].str.zfill(6)
    ren = {"open_price": "open", "high_price": "high", "low_price": "low",
           "close_price": "close", "volume": "volume", "turnover": "amount"}
    d = d.rename(columns=ren)
    keep = ["ticker", "date", "open", "high", "low", "close", "volume", "amount"]
    return d[[c for c in keep if c in d.columns]].sort_values(["ticker", "date"])


def summary(df: pd.DataFrame) -> Dict[str, Any]:
    """规模摘要：行数 / 股票数 / 日期范围 / 每天行数是否齐整。"""
    d = to_daily(df)
    per_day = d.groupby("date").size()
    return {
        "rows": int(len(d)),
        "stocks": int(d["ticker"].nunique()),
        "dates": int(per_day.size),
        "date_min": str(d["date"].min()),
        "date_max": str(d["date"].max()),
        "per_day_median": int(per_day.median()) if len(per_day) else 0,
        "per_day_min": int(per_day.min()) if len(per_day) else 0,
        "per_day_max": int(per_day.max()) if len(per_day) else 0,
    }


def load_window(kind: str = "daily-k", start: str = "20240101",
                columns: Optional[list] = None) -> pd.DataFrame:
    """**只读窗口内**的 dump（v7.11）：十年全量 1000 万行直接 to_daily 会吃掉数 GB 内存，
    先按 `date_ms` 过滤再转列名/日期（2.8M 行、秒级）。

    start: 'YYYYMMDD'；返回列与 to_daily 一致（ticker/date/open/high/low/close/volume/amount）。
    """
    cols = columns or ["thscode", "date_ms", "open_price", "high_price",
                       "low_price", "close_price", "volume", "turnover"]
    df = pd.read_parquet(_path(kind), columns=cols)
    th = _ms_utc(start)
    df = df[df["date_ms"] >= th]
    # 日期用「唯一值映射」代替逐行 strftime（10M 行时快一个量级）
    u = pd.unique(df["date_ms"])
    mp = dict(zip(u, pd.to_datetime(u, unit="ms", utc=True)
                  .tz_convert("Asia/Shanghai").strftime("%Y%m%d")))
    d = pd.DataFrame({
        "ticker": df["thscode"].astype(str).str.slice(0, 6).astype("category"),
        "date": df["date_ms"].map(mp).astype("category"),
        "open": df["open_price"], "high": df["high_price"], "low": df["low_price"],
        "close": df["close_price"], "volume": df["volume"], "amount": df["turnover"],
    })
    return d.sort_values(["ticker", "date"]).reset_index(drop=True)


def _ms_utc(date: str) -> int:
    """'20240101' → 该日 0 点（东八区）毫秒。"""
    import datetime as dt

    s = str(date).replace("-", "")[:8]
    t = dt.datetime.strptime(s, "%Y%m%d").replace(
        tzinfo=dt.timezone(dt.timedelta(hours=8)))
    return int(t.timestamp() * 1000)


def compare_with_local(df: pd.DataFrame, sample: int = 20,
                       rtol: float = 0.01) -> Dict[str, Any]:
    """与本地 pkl（复权后）对账：只比**未复权收盘价**，因为 dump 是 adjusted=none。

    做法：读 `data/cache/bulk_hist/*.pkl`（前复权），用同期「相邻两日收盘价之比」
    与 dump 的比值比较 —— 比值不受复权基准影响，能识别除权跳变与数据错位。

    v7.09 性能：十年全量有 1000 万行，**先按日期过滤再透视**（原来直接对全表 pivot，
    会吃满内存并跑几分钟）。
    """
    import glob

    import numpy as np

    # 先按 date_ms 取最近 12 个交易日，再转列名/pivot（10 年 dump 也能秒级完成）
    ms = pd.to_numeric(df["date_ms"], errors="coerce")
    last = sorted(ms.dropna().unique())[-12:]
    d = to_daily(df[ms.isin(last)].copy())
    dates = sorted(d["date"].unique())[-10:]
    if len(dates) < 2:
        return {"error": "dump 覆盖不足 2 个交易日"}
    d2 = d[d["date"].isin(dates)].pivot_table(index="date", columns="ticker",
                                              values="close", aggfunc="last")
    pct_dump = d2.pct_change().dropna(how="all")

    rows = []
    files = glob.glob(os.path.join("data", "cache", "bulk_hist", "*.pkl"))[:sample * 3]
    for f in files:
        if len(rows) >= sample:
            break
        code = os.path.basename(f).split("_")[0].zfill(6)
        if code not in d2.columns:
            continue
        try:
            loc = pd.read_pickle(f)
            loc["date"] = pd.to_datetime(loc["date"], errors="coerce").dt.strftime("%Y%m%d")
            s = loc.set_index("date")["close"].reindex(d2.index)
            diff = (pct_dump[code] - s.pct_change()).abs()
            rows.append({"code": code, "n": int(diff.notna().sum()),
                         "max_abs_diff": float(diff.max()) if diff.notna().any() else None})
        except Exception:  # noqa: BLE001
            continue
    bad = [r for r in rows if r["max_abs_diff"] is not None and r["max_abs_diff"] > rtol]
    return {"checked": len(rows), "bad": bad, "rows": rows,
            "worst": max((r["max_abs_diff"] for r in rows if r["max_abs_diff"] is not None),
                         default=None)}


def save_suspect(cmp: Dict[str, Any], dates: list, name: str = "pkl_suspect.json") -> str:
    """把「本地 pkl 与官方 dump 不一致」的股票记档，供后续重建时优先复核。

    ⚠️ 只记录**嫌疑**，不自动改 pkl：
        dump 是未复权、pkl 是前复权，直接覆盖会造成口径混用；
        正解是用 dump + adjustment-factors 重建（B2 全量）。
    """
    os.makedirs(DUMP_DIR, exist_ok=True)
    p = os.path.join(DUMP_DIR, name)
    data = {"checked_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
            "dates": dates, "checked": cmp.get("checked"), "worst": cmp.get("worst"),
            "suspects": [{"code": r["code"], "max_abs_diff": round(r["max_abs_diff"], 5)}
                         for r in (cmp.get("bad") or [])]}
    json.dump(data, io.open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return p


def save_state(state: Dict[str, Any], name: str = "state.json") -> None:
    os.makedirs(DUMP_DIR, exist_ok=True)
    p = os.path.join(DUMP_DIR, name)
    old = {}
    if os.path.exists(p):
        try:
            old = json.load(io.open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            old = {}
    old.update(state)
    json.dump(old, io.open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
