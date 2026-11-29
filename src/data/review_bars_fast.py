# -*- coding: utf-8 -*-
"""日线补数的**官方批量快船**（v7.07，② 提速）。

问题：`review_bars.ensure_bars()` 逐只抓（4 线程 × 每只 1~30s），~500 只票要数分钟，
      而且一旦 THS 网页限流就整段卡住。
做法：官方 `prices/historical-batch` **一次 10 只**，同一窗口共用条件；
      落盘格式与 `review_bars` 完全一致（同名列、同 pkl 命名、同"删旧写新"），
      因此后续 `load_bars()` / `dev_pack()` 无需改动。

口径：`adjust="forward"`（前复权），与现有 pkl 一致；合并时保留窗口之前的历史行。
"""
from __future__ import annotations

import glob
import os
from typing import Dict, Iterable, List, Optional, Tuple

import pandas as pd

CACHE = os.path.join("data", "cache", "bulk_hist")
COLS = ["date", "open", "high", "low", "close", "volume", "amount", "turnover", "pct_chg"]


def _batch_df(rows: List[Dict]) -> Optional[pd.DataFrame]:
    if not rows:
        return None
    d = pd.DataFrame({
        "date": pd.to_datetime([r.get("date_ms") for r in rows], unit="ms", utc=True)
                  .tz_convert("Asia/Shanghai").strftime("%Y%m%d"),
        "open": [r.get("open_price") for r in rows],
        "high": [r.get("high_price") for r in rows],
        "low": [r.get("low_price") for r in rows],
        "close": [r.get("close_price") for r in rows],
        "volume": [r.get("volume") for r in rows],
        "amount": [r.get("turnover") for r in rows],
    })
    d["turnover"] = None
    d["pct_chg"] = d["close"].pct_change() * 100
    return d[COLS].sort_values("date").reset_index(drop=True)


def _read_old(code: str) -> Optional[pd.DataFrame]:
    fs = sorted(glob.glob(os.path.join(CACHE, "%s_*.pkl" % code)))
    if not fs:
        return None
    try:
        d = pd.read_pickle(fs[-1])
        d["date"] = pd.to_datetime(d["date"], errors="coerce").dt.strftime("%Y%m%d")
        return d
    except Exception:  # noqa: BLE001
        return None


def _write(code: str, merged: pd.DataFrame) -> None:
    for f in glob.glob(os.path.join(CACHE, "%s_*.pkl" % code)):
        try:
            os.remove(f)
        except Exception:  # noqa: BLE001
            pass
    tag = "THS%s" % str(merged["date"].max())
    merged.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True) \
          .to_pickle(os.path.join(CACHE, "%s_%s.pkl" % (code, tag)))


def ensure_bars_official(codes: Iterable[str], target: str,
                         start: str = "20240101", chunk: int = 10,
                         workers: int = 4) -> Dict[str, str]:
    """官方批量补日线（10 只/请求，**多线程并行请求**）。返回 {code: 'ok:new|ok:merge|skip|fail:xx'}。"""
    from concurrent.futures import ThreadPoolExecutor

    from src.data import hithink as H

    if not H.enabled():
        return {"_": "no_key"}
    uniq: List[str] = []
    for c in codes:
        c = str(c).zfill(6)
        if c and c not in uniq:
            uniq.append(c)
    res: Dict[str, str] = {}
    todo: List[str] = []
    for c in uniq:
        old = _read_old(c)
        if old is not None and not old.empty and str(old["date"].max()) >= target:
            res[c] = "skip"
        else:
            todo.append(c)
    if not todo:
        return {"_": "uptodate:%d" % len(uniq), **res}

    parts = [todo[i:i + chunk] for i in range(0, len(todo), chunk)]

    def _one(part: List[str]):
        try:
            return part, H.history_batch(part, start, target, adjust="forward"), None
        except Exception as e:  # noqa: BLE001
            return part, {}, type(e).__name__

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for part, got, err in ex.map(_one, parts):
            for c in part:
                if err:
                    res[c] = "fail:%s" % err
                    continue
                new = _batch_df(got.get(c) or [])
                if new is None or new.empty:
                    res[c] = "fail:empty"
                    continue
                old = _read_old(c)
                if old is not None and not old.empty:
                    keep = old[~old["date"].isin(new["date"])]
                    merged, mode = pd.concat([keep, new], ignore_index=True), "merge"
                else:
                    merged, mode = new, "new"
                try:
                    _write(c, merged)
                    res[c] = "ok:%s" % mode
                except Exception as e:  # noqa: BLE001
                    res[c] = "fail:%s" % type(e).__name__
    ok = sum(1 for v in res.values() if v.startswith("ok:"))
    res["_"] = "official:ok=%d todo=%d batches=%d" % (ok, len(todo), len(parts))
    return res
