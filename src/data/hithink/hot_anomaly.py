# -*- coding: utf-8 -*-
"""热榜 / 异动 / 严重异动监控 / 集合竞价。"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

from ._client import get, to_thscode, _ms, _ymd


def hot_stock_list(period: str = "day", limit: int = 30) -> List[Dict[str, Any]]:
    """A股热股榜（period: day/hour；1~100 条；无日期、无分页）。"""
    return get("/api/a-share/special-data/hot-stock-list",
               {"period": period, "limit": limit}).get("item") or []


def skyrocket_list(period: str = "day", limit: int = 30) -> List[Dict[str, Any]]:
    """热度飙升榜（day / hour）。"""
    return get("/api/a-share/special-data/skyrocket-list",
               {"period": period, "limit": limit}).get("item") or []


def hot_stock_history(date: str) -> List[Dict[str, Any]]:
    """历史热股排行（date=yyyy-MM-dd，一年内，最多 30 条）。"""
    return get("/api/a-share/special-data/hot-stock-list-history",
               {"date": _ymd(date)}).get("item") or []


def hot_stock_rank_trend(code: str, start: str, end: str) -> List[Dict[str, Any]]:
    """个股热榜排名走势。"""
    return get("/api/a-share/special-data/hot-stock-rank-trend",
               {"thscode": to_thscode(code), "start_date": _ymd(start),
                "end_date": _ymd(end)}).get("item") or []


def anomaly_analysis_stock(codes: Iterable[str]) -> List[Dict[str, Any]]:
    """按股票批量查当日异动原因（≤50 个）。"""
    cs = [to_thscode(c) for c in codes]
    out: List[Dict[str, Any]] = []
    for i in range(0, len(cs), 50):
        d = get("/api/a-share/special-data/anomaly-analysis-stock",
                {"thscodes": ",".join(cs[i:i + 50])})
        out += d.get("item") or []
    return out


def anomaly_analysis_list(tag_codes: str = "") -> List[Dict[str, Any]]:
    """当日个股异动原因列表（可按 tag_codes 过滤，如 LIMIT_UP,SHARP_FALL）。"""
    p: Dict[str, Any] = {"tag_codes": tag_codes} if tag_codes else {}
    return get("/api/a-share/special-data/anomaly-analysis-list", p).get("item") or []


def abnormal_monitor(state: str = "current", size: int = 30,
                     max_pages: int = 10) -> List[Dict[str, Any]]:
    """严重异动 / 重点监控名单（state: current / history）。"""
    rows: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        d = get("/api/a-share/special-data/abnormal-monitor-list",
                {"state": state, "page": page, "size": size})
        item = d.get("item") or []
        rows += item
        if not item or not (d.get("pagination") or {}).get("has_next"):
            break
    return rows


def auction_snapshot(codes: Iterable[str], stage: str = "final") -> List[Dict[str, Any]]:
    """A股集合竞价快照（≤100 只；stage: live / final）。"""
    cs = [to_thscode(c) for c in codes]
    out: List[Dict[str, Any]] = []
    for i in range(0, len(cs), 100):
        d = get("/api/a-share/auction/snapshot",
                {"thscodes": ",".join(cs[i:i + 100]), "stage": stage})
        out += d.get("item") or []
    return out


def auction_benchmark() -> Dict[str, Any]:
    """短线风向标竞价基准。"""
    return get("/api/a-share/auction/short-term-benchmark")


def auction_opportunities(date: str = "", warn_types: str = "", market: str = "a_share",
                          exclude_st: bool = False, size: int = 20,
                          max_pages: int = 10) -> List[Dict[str, Any]]:
    """集合竞价机会筛选（每页 ≤20；warn_types 如 68710=涨停试盘）。"""
    rows: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        p: Dict[str, Any] = {"market": market, "exclude_st": str(bool(exclude_st)).lower(),
                             "page": page, "size": size}
        if date:
            p["date"] = _ymd(date)
        if warn_types:
            p["warn_types"] = warn_types
        d = get("/api/a-share/special-data/auction-stock-opportunities", p)
        item = d.get("item") or []
        rows += item
        if not item or not (d.get("pagination") or {}).get("has_next"):
            break
    return rows


def auction_opportunity_dates() -> Dict[str, Any]:
    """集合竞价可选交易日期（无参数；返回 dates / latest_date）。"""
    return get("/api/a-share/special-data/auction-opportunity-dates")
