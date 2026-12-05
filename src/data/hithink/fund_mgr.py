# -*- coding: utf-8 -*-
"""基金经理 / 公司 / 资讯 / 募集 / 回测 / QDII 额度（11 端点）。"""
from __future__ import annotations

from typing import Any, Dict

from ._client import get


# ---------------- 基金经理 ----------------
def managers_detail(manager_id: str) -> Dict[str, Any]:
    return get("/api/fund/managers/detail", {"manager_id": manager_id})


def managers_experience(manager_id: str) -> Dict[str, Any]:
    return get("/api/fund/managers/experience", {"manager_id": manager_id})


def managers_investment_style(manager_id: str) -> Dict[str, Any]:
    return get("/api/fund/managers/investment-style", {"manager_id": manager_id})


def managers_performance(manager_id: str) -> Dict[str, Any]:
    return get("/api/fund/managers/performance", {"manager_id": manager_id})


# ---------------- 基金公司 ----------------
def companies_detail(company_id: str) -> Dict[str, Any]:
    return get("/api/fund/companies/detail", {"company_id": company_id})


# ---------------- 资讯 / 募集 ----------------
def news_article_list(thscode: str, limit: int = 20, offset: str = "") -> Dict[str, Any]:
    """基金资讯（游标分页；下一页原样回传 data.offset）。"""
    p: Dict[str, Any] = {"thscode": thscode, "limit": int(limit)}
    if offset:
        p["offset"] = offset
    return get("/api/fund/news/article-list", p)


def offerings_list(subscribe: str = "active") -> Dict[str, Any]:
    """新发基金募集（subscribe: active 当前募集 / upcoming 即将募集）。"""
    return get("/api/fund/offerings/list", {"subscribe": subscribe})


# ---------------- 在线回测 ----------------
def backtest_indicators() -> Dict[str, Any]:
    """基金回测可用指标（无参数）。"""
    return get("/api/fund/backtest/indicators")


def backtest_result(params: Dict[str, Any]) -> Dict[str, Any]:
    """基金在线回测（参数较多，按文档原样透传 params）。"""
    return get("/api/fund/backtest/result", params)


# ---------------- QDII 额度 ----------------
def quota_summary() -> Dict[str, Any]:
    """QDII 额度汇总（无参数）。"""
    return get("/api/fund/quota/summary")


def quota_list() -> Dict[str, Any]:
    """QDII 额度列表（无参数）。"""
    return get("/api/fund/quota/list")
