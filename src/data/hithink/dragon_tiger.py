# -*- coding: utf-8 -*-
"""龙虎榜 / 机构席位 / 营业部。"""
from __future__ import annotations

from typing import Any, Dict, List

from ._client import get, to_thscode, _ymd

_MIN_NET_BUY = (5_000_000, 30_000_000, 50_000_000, 100_000_000)


def dragon_tiger(date: str = "", board_type: str = "all") -> Dict[str, Any]:
    """龙虎榜（返回整个 data：stock_items / hot_money_items，非分页）。"""
    p: Dict[str, Any] = {"board_type": board_type}
    if date:
        p["date"] = _ymd(date)
    return get("/api/a-share/special-data/dragon-tiger-list", p)


def dragon_tiger_institution(code: str, date: str) -> Dict[str, Any]:
    """个股机构交易详情（机构买入/卖出/净买入、机构数、营业部身份）。"""
    return get("/api/a-share/special-data/dragon-tiger-stock-institution",
               {"thscode": to_thscode(code), "date": _ymd(date)})


def dragon_tiger_department(department_id: str) -> Dict[str, Any]:
    """营业部身份 + 一条代表战绩（department_id 是业务标识，不是名称）。"""
    if not department_id:
        raise ValueError("department_id 不能为空")
    return get("/api/a-share/special-data/dragon-tiger-department-classic-record",
               {"department_id": str(department_id)})


def dragon_tiger_department_history(
    department_id: str, page: int = 1, size: int = 30, min_net_buy_amount: int = 0,
    sort_field: str = "trade_date", sort_dir: str = "desc", max_pages: int = 1,
) -> List[Dict[str, Any]]:
    """营业部历史上榜记录（分页；size ≤ 30；min_net_buy_amount 是档位 0/500万/3000万/5000万/1亿）。"""
    if not department_id:
        raise ValueError("department_id 不能为空")
    if int(min_net_buy_amount) not in (0,) + _MIN_NET_BUY:
        raise ValueError("min_net_buy_amount ∈ %s（0=不筛）" % (_MIN_NET_BUY,))
    size = max(1, min(int(size), 30))
    rows: List[Dict[str, Any]] = []
    cur = max(1, int(page))
    for _ in range(max(1, int(max_pages))):
        p: Dict[str, Any] = {"department_id": str(department_id), "page": cur,
                             "size": size, "sort_field": sort_field, "sort_dir": sort_dir}
        if int(min_net_buy_amount):
            p["min_net_buy_amount"] = int(min_net_buy_amount)
        d = get("/api/a-share/special-data/dragon-tiger-department-history", p)
        item = d.get("item") or []
        rows += item
        pg = d.get("pagination") or {}
        if not item or not pg.get("has_next"):
            break
        cur += 1
    return rows
