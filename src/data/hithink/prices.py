# -*- coding: utf-8 -*-
"""个股 / 指数行情：快照 / 日K / 批量 / 估值。"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

from ._client import get, to_thscode, to_ticker, _ms


def snapshot(codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """个股行情快照（批量，按入参顺序，不分页）→ {ticker: item}。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(cs), 50):
        d = get("/api/a-share/prices/snapshot", {"thscodes": ",".join(cs[i:i + 50])})
        for it in d.get("item") or []:
            out[to_ticker(it.get("thscode"))] = it
    return out


def history(code: str, start: str, end: str, adjust: str = "forward") -> List[Dict[str, Any]]:
    """单只日 K（窗口 ≤10 年）。"""
    d = get("/api/a-share/prices/historical",
            {"thscode": to_thscode(code), "interval": "1d",
             "start": _ms(start), "end": _ms(end, end=True), "adjust": adjust})
    return d.get("item") or []


def history_batch(codes: Iterable[str], start: str, end: str, adjust: str = "forward",
                  interval: str = "1d") -> Dict[str, List[Dict]]:
    """批量日 K（单次 ≤10 只；interval 支持 1d/1w/1mo）。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, List[Dict]] = {}
    for i in range(0, len(cs), 10):
        d = get("/api/a-share/prices/historical-batch",
                {"thscodes": ",".join(cs[i:i + 10]), "interval": interval,
                 "start": _ms(start), "end": _ms(end, end=True), "adjust": adjust})
        for grp in d.get("item") or []:
            out[to_ticker(grp.get("thscode"))] = grp.get("item") or []
    return out


def index_snapshot(codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """指数/板块行情快照（必须传 thscodes）。"""
    cs = [to_thscode(c) for c in codes]
    d = get("/api/a-share-index/prices/snapshot", {"thscodes": ",".join(cs)})
    return {it.get("thscode"): it for it in (d.get("item") or [])}


def index_history(code: str, start: str, end: str, adjust: str = "none",
                  interval: str = "1d") -> List[Dict[str, Any]]:
    """指数历史 K 线（默认不复权）。"""
    d = get("/api/a-share-index/prices/historical",
            {"thscode": to_thscode(code), "interval": interval,
             "start": _ms(start), "end": _ms(end, end=True), "adjust": adjust})
    return d.get("item") or []


def index_history_batch(codes: Iterable[str], start: str, end: str,
                        adjust: str = "none", interval: str = "1d") -> Dict[str, List[Dict]]:
    """指数批量历史 K 线（单次 ≤10 只）。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, List[Dict]] = {}
    for i in range(0, len(cs), 10):
        d = get("/api/a-share-index/prices/historical-batch",
                {"thscodes": ",".join(cs[i:i + 10]), "interval": interval,
                 "start": _ms(start), "end": _ms(end, end=True), "adjust": adjust})
        for grp in d.get("item") or []:
            out[to_ticker(grp.get("thscode"))] = grp.get("item") or []
    return out


def valuations(codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """估值快照（pe_ttm / pe_mrq / pb_mrq / ps_ttm / pcf_ttm）→ {ticker: item}。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(cs), 50):
        d = get("/api/a-share/valuations/snapshot", {"thscodes": ",".join(cs[i:i + 50])})
        for it in d.get("item") or []:
            out[to_ticker(it.get("thscode"))] = it
    return out
