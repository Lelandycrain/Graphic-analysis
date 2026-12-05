# -*- coding: utf-8 -*-
"""指数/板块目录、成分股、个股反查。"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

from ._client import get, to_thscode, to_ticker


def index_catalog(tag: str = "cn_concept") -> List[Dict[str, Any]]:
    """同花顺指数/板块目录（tag: cn_concept / region / tszs / industry，单次全量）。"""
    return get("/api/a-share-index/catalog/ths-index-list", {"tag": tag}).get("item") or []


def index_constituents(index_code: str) -> List[Dict[str, Any]]:
    """单个指数/板块成分股（参数名是 thscode，不接受逗号）。"""
    return get("/api/a-share-index/constituents/ths-stock-list",
               {"thscode": str(index_code).strip().upper()}).get("item") or []


def sector_memberships(codes: Iterable[str], type_: str = "") -> Dict[str, List[Dict[str, Any]]]:
    """个股 → 概念/行业/地域/特色（批量 ≤100；替代逐股 F10 反查）。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, List[Dict[str, Any]]] = {}
    for i in range(0, len(cs), 100):
        p: Dict[str, Any] = {"thscode": ",".join(cs[i:i + 100])}
        if type_:
            p["type"] = type_
        d = get("/api/a-share-index/constituents/ths-index-list-by-stock", p)
        for grp in d.get("item") or []:
            out[to_ticker(grp.get("thscode"))] = grp.get("index_list") or []
    return out
