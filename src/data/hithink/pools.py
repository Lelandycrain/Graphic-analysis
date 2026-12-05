# -*- coding: utf-8 -*-
"""涨跌停池 / 连板天梯 / 涨停市场统计。"""
from __future__ import annotations

from typing import Any, Dict, List

from ._client import get, _ms, _ymd


def _paged(path: str, date: str = "", size: int = 200, max_pages: int = 8,
           sort_field: str = "", sort_dir: str = "desc") -> List[Dict[str, Any]]:
    """分页取全（size 上限 200；page 从 1 开始）。"""
    rows: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        p: Dict[str, Any] = {"page": page, "size": size}
        if date:
            p["date_ms"] = _ms(date)
        if sort_field:
            p["sort_field"] = sort_field
            p["sort_dir"] = sort_dir
        d = get(path, p)
        item = d.get("item") or []
        rows += item
        pg = d.get("pagination") or {}
        if not item or len(rows) >= int(pg.get("total") or 0):
            break
    return rows


def limit_up_pool(date: str) -> List[Dict[str, Any]]:
    """涨停池（含封板时间/原因/连板/封单/开板次数/ST/新股）。"""
    return _paged("/api/a-share/special-data/limit-up-pool", date, sort_field="limit_up_time")


def limit_down_pool(date: str) -> List[Dict[str, Any]]:
    """跌停池。"""
    return _paged("/api/a-share/special-data/limit-down-pool", date, sort_field="last_limit_time")


def limit_break_pool(date: str) -> List[Dict[str, Any]]:
    """炸板池（含 open_times / first_seal_time / turnover）。"""
    return _paged("/api/a-share/special-data/limit-break-pool", date, sort_field="open_times")


def limit_up_ladder() -> Dict[str, Any]:
    """连板天梯（近 30 交易日 × 6 板位；无入参）。"""
    return get("/api/a-share/special-data/limit-up-ladder")


def limit_up_statistics(date: str = "") -> Dict[str, Any]:
    """涨停市场统计：封板率 / 打开家数 / 档位晋级率 / 精确连板家数。"""
    p: Dict[str, Any] = {"date": _ymd(date)} if date else {}
    return get("/api/a-share/special-data/limit-up-statistics", p)
