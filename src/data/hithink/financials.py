# -*- coding: utf-8 -*-
"""财务三表 / 财务指标。"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

from ._client import get, to_thscode, to_ticker, _ms

_FIN_PATHS = {
    "income": "/api/a-share/financials/income-statements",
    "balance": "/api/a-share/financials/balance-sheets",
    "cashflow": "/api/a-share/financials/cash-flow-statements",
}


def financials(kind: str, code: str, period: str = "annual", limit: int = 4,
               start: str = "", end: str = "") -> List[Dict[str, Any]]:
    """三表之一（kind: income/balance/cashflow）。limit 或 start+end 二选一。"""
    path = _FIN_PATHS.get(kind)
    if not path:
        raise ValueError("kind ∈ %s" % tuple(_FIN_PATHS))
    p: Dict[str, Any] = {"thscode": to_thscode(code), "period": period}
    if start and end:
        p["start"], p["end"] = _ms(start), _ms(end, end=True)
    else:
        p["limit"] = limit
    return get(path, p).get("item") or []


def financials_batch(kind: str, codes: Iterable[str], period: str = "annual",
                     limit: int = 4) -> Dict[str, List[Dict[str, Any]]]:
    """批量三表（单次 ≤10 只）。"""
    path = _FIN_PATHS.get(kind)
    if not path:
        raise ValueError("kind ∈ %s" % tuple(_FIN_PATHS))
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, List[Dict[str, Any]]] = {}
    for i in range(0, len(cs), 10):
        d = get(path + "-batch",
                {"thscodes": ",".join(cs[i:i + 10]), "period": period, "limit": limit})
        for grp in d.get("item") or []:
            out[to_ticker(grp.get("thscode"))] = grp.get("item") or []
    return out


def financial_indicators(code: str, report: str) -> Dict[str, Any]:
    """财务指标（必填 report，如 '2025-1'；返回五类 abilities[{ability, indicators[]}]）。"""
    return get("/api/a-share/financials/indicators",
               {"thscode": to_thscode(code), "report": report})
