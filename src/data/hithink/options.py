# -*- coding: utf-8 -*-
"""期权：品种/合约/行情/时间轴（6 端点）。

端外限制：分时仅当前交易日（trade_date 仅 0）；K线仅日K（time_period 仅 day_1）。
期权 thscode 原样传（如 IO2601-C-4000.CFE）。
"""
from __future__ import annotations

from typing import Any, Dict, List

from ._client import get, _ms


def varieties_list() -> List[Dict[str, Any]]:
    """期权品种资料（无参数）。"""
    return get("/api/options/varieties/list").get("item") or []


def contracts_detail(thscode: str) -> Dict[str, Any]:
    """期权合约详情。"""
    return get("/api/options/contracts/detail", {"thscode": thscode})


def contracts_list(limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
    """期权合约基础信息列表（limit 1-1000，默认 100）。"""
    return get("/api/options/contracts/list",
               {"limit": limit, "offset": offset}).get("item") or []


def prices_intraday(thscode: str, session: str = "intraday", trade_date: str = "") -> Dict[str, Any]:
    """期权分时（端外 trade_date 仅允许 0）。"""
    p: Dict[str, Any] = {"thscode": thscode, "session": session}
    if trade_date:
        p["trade_date"] = "0"
    return get("/api/options/prices/intraday", p)


def prices_daily(thscode: str, start: str = "", end: str = "",
                 time_period: str = "day_1") -> List[Dict[str, Any]]:
    """期权K线（端外 time_period 仅 day_1）。"""
    p: Dict[str, Any] = {"thscode": thscode, "time_period": time_period}
    if start and end:
        p["start"], p["end"] = _ms(start), _ms(end, end=True)
    return get("/api/options/prices/daily", p).get("item") or []


def calendar_session_timeline(thscode: str) -> Dict[str, Any]:
    """期权会话时间轴（最近交易日）。"""
    return get("/api/options/calendar/session-timeline", {"thscode": thscode})
