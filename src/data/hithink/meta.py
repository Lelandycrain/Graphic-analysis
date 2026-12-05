# -*- coding: utf-8 -*-
"""公共基础：标的检索 / 代码表 / 交易日历。"""
from __future__ import annotations

from typing import Any, Dict, List

from ._client import get, to_thscode


def ticker_search(q: str, limit: int = 20) -> List[Dict[str, Any]]:
    """按名称 / thscode / ticker 检索标的。"""
    return get("/api/meta/tickers/search", {"q": q, "limit": limit}).get("item") or []


def tickers_list(asset_type: str = "a-share", limit: int = 1000,
                 offset: int = 0) -> List[Dict[str, Any]]:
    """代码表（asset_type: a-share / a-share-index / fund-etf / fund-lof / futures / options）。"""
    return get("/api/meta/tickers/list",
               {"asset_type": asset_type, "limit": limit, "offset": offset}).get("item") or []


def all_a_share_codes(page: int = 10000) -> List[str]:
    """全 A thscode（分页拉完，约 5600 只）。"""
    out: List[str] = []
    off = 0
    while True:
        item = tickers_list("a-share", limit=page, offset=off)
        if not item:
            break
        out += [to_thscode(x.get("ticker") or x.get("thscode")) for x in item]
        if len(item) < page:
            break
        off += page
    return out


def trading_days(start: str = "", end: str = "") -> List[str]:
    """交易日序列（yyyyMMdd）。省略则取 [今日-1年, 今日]。"""
    p: Dict[str, Any] = {}
    if start and end:
        p = {"start_date": str(start).replace("-", "")[:8],
             "end_date": str(end).replace("-", "")[:8]}
    d = get("/api/a-share/calendar/trading-days", p)
    out: List[str] = []
    for x in d.get("item") or []:
        if isinstance(x, dict):
            out.append(str(x.get("date") or ""))
        else:
            out.append(str(x))
    return [x for x in out if x]
