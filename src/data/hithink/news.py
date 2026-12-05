# -*- coding: utf-8 -*-
"""资讯：快讯 / 资讯与公告详情 / 异动解读。"""
from __future__ import annotations

from typing import Any, Dict, List

from ._client import get, to_thscode, _ymd


def news_flash(tag_id: int, seq: str = "0") -> List[Dict[str, Any]]:
    """快讯列表（首屏 seq 传字符串 '0'；后续传返回的 seq）。"""
    return get("/api/news/flash/list",
               {"tag_id": int(tag_id), "seq": str(seq)}).get("items") or []


def news_seq_from_url(encoded_url: str) -> str:
    """从 encoded_url 取 encoded_seq（URL 文件名主体，去扩展名）。"""
    base = str(encoded_url).rstrip("/").rsplit("/", 1)[-1]
    return base.split(".")[0]


def news_detail_by_url(encoded_url: str, client_type: str = "WEB") -> Dict[str, Any]:
    """按列表返回的 encoded_url 直接取详情。"""
    return news_article_detail(news_seq_from_url(encoded_url), client_type)


def news_article_detail(encoded_seq: str, client_type: str = "WEB") -> Dict[str, Any]:
    """资讯详情（client_type=WEB/WEB_ENCRYPTED/PC/PC_LIST + encoded_seq）。"""
    return get("/api/news/article/detail",
               {"client_type": client_type, "encoded_seq": encoded_seq})


def news_anomaly_analysis(begin: str, end: str) -> List[Dict[str, Any]]:
    """日期范围异动解读（日期用 yyyy-MM-dd；返回 data.items）。"""
    d = get("/api/news/anomaly/analysis",
            {"begin_date": _ymd(begin), "end_date": _ymd(end)})
    return d.get("items") or []


def news_flash_refresh(tag_id: int, seq: str, create_time_ms: int) -> List[Dict[str, Any]]:
    """快讯增量刷新（create_time_ms 为毫秒值，须能整除 1000）。"""
    return get("/api/news/flash/refresh",
               {"tag_id": int(tag_id), "seq": str(seq),
                "create_time_ms": int(create_time_ms)}).get("items") or []


def notice_detail(seq: str) -> Dict[str, Any]:
    """公告详情与解读（seq 为公告序号；含 summary / monthly_report_interpretation）。"""
    return get("/api/news/notice/detail", {"seq": str(seq)})


def stock_timeline_list(thscode: str, offset: str = "first",
                        size: int | None = None) -> Dict[str, Any]:
    """个股分时新闻（offset 首屏传 'first'，后续原样回传；size 1~100）。"""
    p: Dict[str, Any] = {"thscode": to_thscode(thscode), "offset": offset}
    if size:
        p["size"] = int(size)
    return get("/api/news/stock/timeline-list", p)


def topic_hot_list(tab_id: int, cursor: str = "", limit: int = 10,
                   important_only: bool = False) -> Dict[str, Any]:
    """热门深度专题（tab_id 必填；limit 1~10，默认 10）。"""
    p: Dict[str, Any] = {"tab_id": int(tab_id), "limit": int(limit),
                         "important_only": str(bool(important_only)).lower()}
    if cursor:
        p["cursor"] = cursor
    return get("/api/news/topic/hot-list", p)
