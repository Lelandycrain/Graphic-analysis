# -*- coding: utf-8 -*-
"""除复权事件流（分红 / 送股 / 配股）。"""
from __future__ import annotations

from typing import Any, Dict

from ._client import get, to_thscode, _ymd


def adjustment_factors(code: str, from_date: str = "", to_date: str = "") -> Dict[str, Any]:
    """单只标的 A 股复权因子事件流（每次仅一个 thscode，不接受逗号）。

    返回 data.item[]：ticker / ex_date_ms / dividend_per_share / per_share_bonus。
    """
    p: Dict[str, Any] = {"thscode": to_thscode(code)}
    if from_date:
        p["from"] = _ymd(from_date)
    if to_date:
        p["to"] = _ymd(to_date)
    return get("/api/a-share/corporate-actions/adjustment-factors", p)
