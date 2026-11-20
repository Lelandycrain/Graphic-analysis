"""同花顺个股日线（2021 起）补数工具。

用途：只在本地缓存（东财/新浪）缺年/缺票时**局部补齐**，不做全市场重下。
接口：http://d.10jqka.com.cn/v6/line/hs_{code}/01/{year}.js
      失败自动重试；深市偶发 502，需放慢间隔。
口径：与本地前复权价基本一致（实测 600000/688981 完全一致，300750 差 0.05%）。
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
import requests

BASE = "http://d.10jqka.com.cn/v6/line/hs_{code}/01/{year}.js"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Referer": "http://q.10jqka.com.cn/",
    "Accept": "*/*",
}
CACHE_DIR = Path("data/cache/ths_stock")
COLS = ["date", "open", "high", "low", "close", "volume", "amount"]


def _get_jsonp(url: str, timeout: int = 15) -> dict:
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    text = r.text or ""
    a, b = text.find("("), text.rfind(")")
    if a < 0 or b <= a:
        raise RuntimeError("非 JSONP")
    return json.loads(text[a + 1:b])


def _parse(js: dict) -> pd.DataFrame:
    rows = []
    for rec in str(js.get("data", "") or "").split(";"):
        f = rec.split(",")
        if len(f) >= 6 and f[0].isdigit():
            rows.append(f[:7] + [""] * (7 - len(f[:7])))
    if not rows:
        return pd.DataFrame(columns=COLS)
    df = pd.DataFrame(rows, columns=COLS)
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d", errors="coerce")
    for c in COLS[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["date", "close"]).sort_values("date")


def fetch_stock_year(code: str, year: int, attempts: int = 4,
                     backoff: float = 1.2) -> pd.DataFrame:
    """单票单年，带退避重试（同花顺对高频请求返回 502/504）。"""
    last_err = ""
    for i in range(attempts):
        try:
            return _parse(_get_jsonp(BASE.format(code=code, year=year)))
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
            time.sleep(backoff * (i + 1))
    raise RuntimeError(f"{code} {year} 失败：{last_err}")


def fetch_stock_daily(code: str, start_year: int = 2021, end_year: Optional[int] = None,
                      sleep: float = 1.0, use_cache: bool = True) -> pd.DataFrame:
    """多年度合并；按年算 pct_chg（避免跨年跳变）。"""
    code = str(code).strip().zfill(6)
    end_year = int(end_year or pd.Timestamp.today().year)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / f"{code}_{start_year}_{end_year}.csv"
    if use_cache and cache.exists():
        return pd.read_csv(cache, parse_dates=["date"])
    frames: List[pd.DataFrame] = []
    for year in range(start_year, end_year + 1):
        try:
            df = fetch_stock_year(code, year)
        except Exception:  # noqa: BLE001
            df = pd.DataFrame(columns=COLS)
        if not df.empty:
            frames.append(df)
        time.sleep(sleep)
    if not frames:
        return pd.DataFrame(columns=COLS + ["pct_chg"])
    out = (pd.concat(frames, ignore_index=True)
           .drop_duplicates("date").sort_values("date").reset_index(drop=True))
    out["pct_chg"] = out.groupby(out["date"].dt.year)["close"].pct_change() * 100.0
    out.to_csv(cache, index=False, encoding="utf-8-sig")
    return out


def coverage_of_bulk(codes: List[str], year: int = 2021,
                     bulk_dir: str = "data/cache/bulk_hist") -> pd.DataFrame:
    """本地 bulk_hist 的年内覆盖（用于挑出需要补的票）。"""
    rows: List[Dict[str, object]] = []
    for c in codes:
        p = Path(bulk_dir) / f"{c}.pkl"
        n = 0
        if p.exists():
            try:
                d = pd.read_pickle(p)
                d = d.copy()
                d["date"] = pd.to_datetime(d["date"])
                n = int(((d["date"] >= f"{year}-01-01") &
                         (d["date"] <= f"{year}-12-31")).sum())
            except Exception:  # noqa: BLE001
                n = 0
        rows.append({"code": c, "rows": n, "missing": n < 200})
    return pd.DataFrame(rows)
