# -*- coding: utf-8 -*-
"""全市场 Parquet 导出（预签名 URL，5 分钟有效）。"""
from __future__ import annotations

from typing import Any, Dict

from ._client import get, HithinkError

_DUMP_IDS = {"daily-k": "a_share_daily_k_1d_none_10y",
             "daily-k-10d": "a_share_daily_k_1d_none_10d",
             "adjustment-factors": "a_share_adjustment_factors_event_none_all"}


def dump_url(kind: str = "daily-k") -> str:
    """全市场 Parquet 预签名 URL（5 分钟有效，勿落盘/勿打印/勿缓存）。"""
    if kind not in _DUMP_IDS:
        raise ValueError("kind ∈ %s" % (tuple(_DUMP_IDS),))
    d = get("/api/dump/market-dumps/%s/download-url" % kind)
    for k in ("presigned_url", "download_url", "url", "signed_url"):
        if d.get(k):
            return str(d[k])
    raise HithinkError(-2, "download-url 响应无可识别字段 keys=%s" % sorted(d.keys()))


def dump_meta(kind: str = "daily-k") -> Dict[str, Any]:
    """完整响应（用于探针查看字段名，不含 URL 内容）。"""
    d = get("/api/dump/market-dumps/%s/download-url" % kind)
    return {k: (("<url len=%d>" % len(v)) if isinstance(v, str) and len(v) > 60 else v)
            for k, v in d.items()}
