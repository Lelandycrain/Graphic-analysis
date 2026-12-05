# -*- coding: utf-8 -*-
"""场内基金行情（ETF/LOF）快照。新增基金全量接口见 fund_info.py。"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

from ._client import get, to_thscode


def fund_snapshot(codes: Iterable[str]) -> List[Dict[str, Any]]:
    """场内基金（ETF/LOF）行情快照（≤100 只；参数名是 thscode 单数）。"""
    cs = [to_thscode(c) for c in codes]
    out: List[Dict[str, Any]] = []
    for i in range(0, len(cs), 100):
        d = get("/api/fund/market/snapshot", {"thscode": ",".join(cs[i:i + 100])})
        out += d.get("item") or []
    return out
