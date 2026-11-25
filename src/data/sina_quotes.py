# -*- coding: utf-8 -*-
"""新浪日线（非东财）：用于 C5「60 日位置」等个股量价位置判断。

接口：money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData
      ?symbol=sz002579&scale=240&ma=no&datalen=70      # 240=日线
返回：[{day, open, high, low, close, volume}, ...] 前复权口径（新浪为不复权，用于位置判断够用）
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import requests

UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
URL = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
       "CN_MarketData.getKLineData?symbol=%s&scale=240&ma=no&datalen=%d")


def _sina_symbol(code: str) -> str:
    c = str(code).zfill(6)
    if c[0] == "6":
        return "sh" + c
    if c[:2] in ("43", "83", "87", "92"):
        return "bj" + c
    return "sz" + c


def daily_bars(code: str, n: int = 70) -> List[Dict[str, Any]]:
    try:
        r = requests.get(URL % (_sina_symbol(code), n), headers=UA, timeout=10)
        r.encoding = "gbk"
        txt = (r.text or "").strip()
        if not txt.startswith("["):
            return []
        rows = json.loads(txt)
        return [{"day": x["day"], "open": float(x["open"]), "high": float(x["high"]),
                 "low": float(x["low"]), "close": float(x["close"]),
                 "volume": float(x.get("volume") or 0)} for x in rows]
    except Exception:  # noqa: BLE001
        return []


def position_60(bars: List[Dict[str, Any]], window: int = 60) -> Optional[Dict[str, Any]]:
    """60 日位置：close 在 [min(low), max(high)] 中的百分位；附 20 日涨幅、距高点回撤。"""
    if not bars or len(bars) < 5:
        return None
    w = bars[-window:]
    lo = min(b["low"] for b in w)
    hi = max(b["high"] for b in w)
    close = w[-1]["close"]
    pos = 0.0 if hi <= lo else 100.0 * (close - lo) / (hi - lo)
    ret20 = None
    if len(bars) >= 21:
        base = bars[-21]["close"]
        ret20 = 100.0 * (close / base - 1) if base else None
    return {
        "pos60": round(pos, 1),
        "close": close,
        "high60": hi,
        "low60": lo,
        "drawdown_from_high": round(100.0 * (close / hi - 1), 2) if hi else None,
        "ret20": round(ret20, 2) if ret20 is not None else None,
        "bars": len(bars),
        "last_day": bars[-1]["day"],
    }
