# -*- coding: utf-8 -*-
"""按需查询型数据：取数 → 入库 helper（方式1，低频/需标的参数）。

这类表需要具体基金/合约/报告期，不适合每日全量预取；用户查询某标的时调一次即入库。

用法：
    from src.data import ondemand
    ondemand.sync_fund_nav("510300.SH", range="year")
    ondemand.sync_futures_position("CU2601.SHF", "CU", "20261204")
    ondemand.sync_financial_indicator("600519", "2025-1")
"""
from __future__ import annotations

import pandas as pd

from . import db, store
from .hithink import fund_info, futures as fut, options as opt, financial_indicators


def _eng():
    return db.get_engine()


def _ms_date(v):
    return pd.to_datetime(v, unit="ms").date() if isinstance(v, (int, float)) and v else None


def sync_fund_nav(fund_code: str, range: str = "") -> int:
    """基金净值 → t_fund_nav。"""
    rows = fund_info.performance_nav(fund_code, range=range)
    out = [{"fund_code": fund_code, "nav_date": _ms_date(r.get("nav_date")),
            "nav": r.get("unit_nav"), "acc_nav": r.get("adj_nav"),
            "cum_nav": None, "daily_return": None, "source": "ths"} for r in rows]
    return store.upsert_df(_eng(), "t_fund_nav", pd.DataFrame(out), ("fund_code", "nav_date"))


def sync_fund_profile(fund_code: str) -> int:
    data = fund_info.profile_detail(fund_code) or {}
    row = {"fund_code": fund_code, "name": data.get("name"),
           "company_id": data.get("company_id"), "company_name": data.get("company_name"),
           "manager_id": data.get("manager_id"), "manager_name": data.get("manager_name"),
           "fund_type": data.get("fund_type"), "establish_date": None,
           "scale": data.get("scale"), "detail_json": None, "source": "ths"}
    return store.upsert_df(_eng(), "t_fund_profile", pd.DataFrame([row]), ("fund_code",))


def sync_fund_holding(fund_code: str, report_date: str = "") -> int:
    data = fund_info.portfolio_holdings(fund_code) or {}
    out = [{"fund_code": fund_code, "report_date": report_date or None,
            "stock_code": str(r.get("thscode") or r.get("ticker") or "").split(".")[0].zfill(6),
            "stock_name": r.get("name"), "hold_ratio": r.get("hold_ratio"),
            "hold_shares": r.get("hold_shares"), "hold_value": r.get("hold_value"),
            "source": "ths"} for r in (data.get("item") or [])]
    return store.upsert_df(_eng(), "t_fund_holding", pd.DataFrame(out),
                           ("fund_code", "report_date", "stock_code"))


def sync_futures_position(thscode: str, variety: str, date: str) -> int:
    data = fut.positions_contract_daily(thscode, variety, date) or {}
    out = [{"trade_date": date, "contract_code": thscode,
            "company": r.get("company_name"),
            "long_pos": r.get("long_position"), "short_pos": r.get("short_position"),
            "long_avg": None, "short_avg": None, "source": "ths"}
           for r in (data.get("position_item") or [])]
    return store.upsert_df(_eng(), "t_futures_position", pd.DataFrame(out),
                           ("trade_date", "contract_code", "company"))


def sync_futures_warehouse(thscode: str, start_date: str, end_date: str) -> int:
    out = [{"trade_date": r.get("date"), "contract_code": thscode,
            "warehouse_receipt": r.get("amount"), "source": "ths"}
           for r in (fut.warehouse_receipts_historical(thscode, start_date, end_date) or [])]
    return store.upsert_df(_eng(), "t_futures_warehouse", pd.DataFrame(out),
                           ("trade_date", "contract_code"))


def sync_option_daily(thscode: str, start_date: str, end_date: str) -> int:
    out = [{"trade_date": _ms_date(r.get("timestamp")), "contract_code": thscode,
            "open": r.get("open_price"), "high": r.get("high_price"),
            "low": r.get("low_price"), "close": r.get("close_price"),
            "volume": r.get("volume"), "open_interest": None, "source": "ths"}
           for r in (opt.prices_daily(thscode, start_date, end_date) or [])]
    return store.upsert_df(_eng(), "t_option_daily", pd.DataFrame(out),
                           ("trade_date", "contract_code"))


def sync_financial_indicator(code: str, report: str) -> int:
    data = financial_indicators(code, report) or {}
    out = []
    for ab in data.get("abilities") or []:
        ability = ab.get("ability")
        for ind in ab.get("indicators") or []:
            val = ind.get("value")
            try:
                vnum = float(val) if val is not None else None
            except Exception:  # noqa: BLE001
                vnum = None
            out.append({"code": code, "report": report, "ability": ability,
                        "indicator": ind.get("name") or ind.get("indicator"),
                        "value_str": str(val) if val is not None else None,
                        "value_num": vnum, "source": "ths"})
    return store.upsert_df(_eng(), "t_financial_indicator", pd.DataFrame(out),
                           ("code", "report", "ability", "indicator"))
