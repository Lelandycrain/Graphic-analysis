# -*- coding: utf-8 -*-
"""期货：品种/合约/行情/持仓/仓单/基差/日历（20 端点）。

端外限制：prices/intraday 的 trade_date 仅允许 0（当前交易日）；
          prices/daily 的 time_period 仅 day_1（日K）。
期货 thscode 不做 A 股映射（如 CU2601.SHF / 850002.TI 原样传）。
"""
from __future__ import annotations

from typing import Any, Dict, List

from ._client import get, _ms, _ymd


# ---------------- 品种 / 合约 ----------------
def varieties_list() -> List[Dict[str, Any]]:
    """期货品种资料（无参数）。"""
    return get("/api/futures/varieties/list").get("item") or []


def variety_plates_list() -> List[Dict[str, Any]]:
    """期货品种板块（无参数）。"""
    return get("/api/futures/variety-plates/list").get("item") or []


def contracts_detail(thscode: str) -> Dict[str, Any]:
    """期货合约详情。"""
    return get("/api/futures/contracts/detail", {"thscode": thscode})


def contracts_list(limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
    """合约基础信息列表（limit 1-1000，默认 100）。"""
    return get("/api/futures/contracts/list",
               {"limit": limit, "offset": offset}).get("item") or []


def contracts_main_list(limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
    """主力合约列表。"""
    return get("/api/futures/contracts/main-list",
               {"limit": limit, "offset": offset}).get("item") or []


def contracts_secondary_main_list(limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
    """次主力合约列表。"""
    return get("/api/futures/contracts/secondary-main-list",
               {"limit": limit, "offset": offset}).get("item") or []


def contracts_main_continuous_list(limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
    """主连列表。"""
    return get("/api/futures/contracts/main-continuous-list",
               {"limit": limit, "offset": offset}).get("item") or []


def contracts_commodity_index_list(limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
    """期货商品指数资料。"""
    return get("/api/futures/contracts/commodity-index-list",
               {"limit": limit, "offset": offset}).get("item") or []


# ---------------- 行情 ----------------
def prices_intraday(thscode: str, session: str = "intraday", trade_date: str = "") -> Dict[str, Any]:
    """期货分时（端外 trade_date 仅允许 0；session: pre_market/intraday/post_market）。"""
    p: Dict[str, Any] = {"thscode": thscode, "session": session}
    if trade_date:
        p["trade_date"] = "0"      # 端外仅允许当前交易日
    return get("/api/futures/prices/intraday", p)


def prices_daily(thscode: str, start: str = "", end: str = "",
                 time_period: str = "day_1") -> List[Dict[str, Any]]:
    """期货K线（端外 time_period 仅 day_1；start/end 成对毫秒，省略取最近 100 根）。"""
    p: Dict[str, Any] = {"thscode": thscode, "time_period": time_period}
    if start and end:
        p["start"], p["end"] = _ms(start), _ms(end, end=True)
    return get("/api/futures/prices/daily", p).get("item") or []


# ---------------- 持仓 ----------------
def positions_variety_daily(date: str) -> List[Dict[str, Any]]:
    """品种日持仓（date=yyyy-MM-dd）。"""
    return get("/api/futures/positions/variety-daily",
               {"date": _ymd(date)}).get("item") or []


def positions_company_variety_daily(date: str, varieties: str) -> List[Dict[str, Any]]:
    """公司品种日持仓（varieties: 1~5 个逗号分隔的大写品种代码）。"""
    return get("/api/futures/positions/company-variety-daily",
               {"date": _ymd(date), "varieties": varieties}).get("item") or []


def positions_contract_daily(thscode: str, variety: str, date: str) -> Dict[str, Any]:
    """公司合约日持仓（thscode + variety 须一致）。"""
    return get("/api/futures/positions/contract-daily",
               {"thscode": thscode, "variety": variety, "date": _ymd(date)})


def positions_contract_historical(thscode: str, variety: str, company: str,
                                  start_date: str) -> Dict[str, Any]:
    """公司合约历史持仓（start_date 一年内，结束日固定为调用日）。"""
    return get("/api/futures/positions/contract-historical",
               {"thscode": thscode, "variety": variety,
                "company": company, "start_date": _ymd(start_date)})


def positions_company_list() -> List[Dict[str, Any]]:
    """期货公司列表（无参数）。"""
    return get("/api/futures/positions/company-list").get("item") or []


# ---------------- 仓单 / 基差 / 日历 ----------------
def warehouse_receipts_historical(thscode: str, start_date: str,
                                  end_date: str) -> List[Dict[str, Any]]:
    """期货历史仓单（date=yyyy-MM-dd）。"""
    return get("/api/futures/warehouse-receipts/historical",
               {"thscode": thscode, "start_date": _ymd(start_date),
                "end_date": _ymd(end_date)}).get("item") or []


def basis_historical(thscode: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
    """历史基差。"""
    return get("/api/futures/basis/historical",
               {"thscode": thscode, "start_date": _ymd(start_date),
                "end_date": _ymd(end_date)}).get("item") or []


def basis_main_continuous_latest(variety: str = "") -> Dict[str, Any]:
    """主连最新基差（variety 可选）。"""
    p: Dict[str, Any] = {"variety": variety} if variety else {}
    return get("/api/futures/basis/main-continuous-latest", p)


def calendar_trading_schedule(thscode: str, start_date: str, end_date: str) -> Dict[str, Any]:
    """期货交易日与交易时段安排。"""
    return get("/api/futures/calendar/trading-schedule",
               {"thscode": thscode, "start_date": _ymd(start_date),
                "end_date": _ymd(end_date)})


def calendar_session_timeline(thscode: str) -> Dict[str, Any]:
    """期货会话时间轴（最近交易日）。"""
    return get("/api/futures/calendar/session-timeline", {"thscode": thscode})
