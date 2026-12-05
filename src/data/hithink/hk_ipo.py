# -*- coding: utf-8 -*-
"""港股新股：递表 / 认购上市日历 / 发行详情。"""
from __future__ import annotations

from typing import Any, Dict

from ._client import get


def application_list(page: int = 1) -> Dict[str, Any]:
    """港股公司递表记录（分页，每页 50 条）。"""
    return get("/api/hk-share/ipo/application-list", {"page": int(page)})


def calendar_list(status: str = "subscribable") -> Dict[str, Any]:
    """港股认购/待上市日历（status: subscribable / awaiting_listing）。"""
    return get("/api/hk-share/ipo/calendar-list", {"status": status})


def issue_detail(issue_code: str) -> Dict[str, Any]:
    """港股新股发行详情（issue_code 最多 32 字符）。"""
    return get("/api/hk-share/ipo/issue-detail", {"issue_code": str(issue_code)})
