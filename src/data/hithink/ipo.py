# -*- coding: utf-8 -*-
"""A股新股 / 可转债申购日历。"""
from __future__ import annotations

from typing import Any, Dict, List

from ._client import get

_IPO_MARKETS = ("sh_sz", "bj")
_IPO_STATUS = ("upcoming", "subscribable", "awaiting_listing")


def ipo_calendar(market: str = "sh_sz", status: str = "subscribable") -> List[Dict[str, Any]]:
    """新股/可转债申购日历（market 与 status 都是必填）。"""
    if market not in _IPO_MARKETS:
        raise ValueError("market ∈ %s" % (_IPO_MARKETS,))
    if status not in _IPO_STATUS:
        raise ValueError("status ∈ %s" % (_IPO_STATUS,))
    return get("/api/a-share/ipo/calendar-list",
               {"market": market, "status": status}).get("item") or []
