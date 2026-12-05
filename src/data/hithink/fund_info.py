# -*- coding: utf-8 -*-
"""基金：资料/持仓/净值/业绩/行情/持有人/财务/分红/诊断（22 端点）。

thscode 原样传（含市场后缀 .SH/.SZ/.OF，勿用 A 股 to_thscode）。
可选参数（report_date/start/end）以文档为准，缺省不传。
"""
from __future__ import annotations

from typing import Any, Dict, List

from ._client import get, _ms


# ---------------- 资料 / 诊断 ----------------
def profile_detail(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/profile/detail", {"thscode": thscode})


def diagnostics_detail(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/diagnostics/detail", {"thscode": thscode})


# ---------------- 持仓 / 配置 ----------------
def portfolio_holdings(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/portfolio/holdings", {"thscode": thscode})


def portfolio_stock_history(thscode: str, report_date: str = "") -> Dict[str, Any]:
    p: Dict[str, Any] = {"thscode": thscode}
    if report_date:
        p["report_date"] = report_date
    return get("/api/fund/portfolio/stock-history", p)


def portfolio_stock_report_dates(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/portfolio/stock-report-dates", {"thscode": thscode})


def portfolio_bond_history(thscode: str, report_date: str = "") -> Dict[str, Any]:
    p: Dict[str, Any] = {"thscode": thscode}
    if report_date:
        p["report_date"] = report_date
    return get("/api/fund/portfolio/bond-history", p)


def portfolio_bond_report_dates(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/portfolio/bond-report-dates", {"thscode": thscode})


def portfolio_asset_allocation(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/portfolio/asset-allocation", {"thscode": thscode})


def portfolio_industry_allocation(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/portfolio/industry-allocation", {"thscode": thscode})


# ---------------- 净值 / 业绩 ----------------
def performance_nav(thscode: str, range: str = "", nav_type: str = "") -> List[Dict[str, Any]]:
    """净值（range: week/month/tmonth/hyear/year/twoyear/tyear/fyear；nav_type: unit/adj/unit,adj）。"""
    p: Dict[str, Any] = {"thscode": thscode}
    if range:
        p["range"] = range
    if nav_type:
        p["nav_type"] = nav_type
    return get("/api/fund/performance/nav", p).get("item") or []


def performance_nav_snapshot(thscodes: str) -> List[Dict[str, Any]]:
    """最新净值快照（thscodes: 1~20 个逗号分隔完整代码）。"""
    return get("/api/fund/performance/nav-snapshot", {"thscodes": thscodes}).get("item") or []


def performance_returns(thscode: str = "", thscodes: str = "") -> Dict[str, Any]:
    """区间收益（thscode 与 thscodes 二选一）。"""
    p: Dict[str, Any] = {}
    if thscode:
        p["thscode"] = thscode
    if thscodes:
        p["thscodes"] = thscodes
    return get("/api/fund/performance/returns", p)


def performance_indicators_historical(thscode: str, start: str = "",
                                       end: str = "") -> Dict[str, Any]:
    p: Dict[str, Any] = {"thscode": thscode}
    if start and end:
        p["start"], p["end"] = _ms(start), _ms(end, end=True)
    return get("/api/fund/performance/indicators-historical", p)


def performance_drawdowns(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/performance/drawdowns", {"thscode": thscode})


# ---------------- 场内行情（ETF） ----------------
def market_historical(thscode: str, start: str, end: str,
                      interval: str = "1d") -> List[Dict[str, Any]]:
    """ETF 历史日线（前复权；单只；窗口≤5自然年）。"""
    return get("/api/fund/market/historical",
               {"thscode": thscode, "interval": interval,
                "start": _ms(start), "end": _ms(end, end=True)}).get("item") or []


def market_historical_batch(thscodes: str, start: str, end: str,
                            interval: str = "1d") -> List[Dict[str, Any]]:
    """ETF 批量历史日线（≤10 只）。"""
    return get("/api/fund/market/historical-batch",
               {"thscodes": thscodes, "interval": interval,
                "start": _ms(start), "end": _ms(end, end=True)}).get("item") or []


# ---------------- 持有人 ----------------
def holders_detail(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/holders/detail", {"thscode": thscode})


def holders_top(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/holders/top", {"thscode": thscode})


# ---------------- 财务 / 分红 ----------------
def financials_indicators(thscode: str) -> List[Dict[str, Any]]:
    return get("/api/fund/financials/indicators", {"thscode": thscode}).get("item") or []


def financials_income_statements(thscode: str) -> List[Dict[str, Any]]:
    return get("/api/fund/financials/income-statements", {"thscode": thscode}).get("item") or []


def financials_balance_sheets(thscode: str) -> List[Dict[str, Any]]:
    return get("/api/fund/financials/balance-sheets", {"thscode": thscode}).get("item") or []


def corporate_actions_dividends(thscode: str) -> Dict[str, Any]:
    return get("/api/fund/corporate-actions/dividends", {"thscode": thscode})
