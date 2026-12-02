# -*- coding: utf-8 -*-
"""排雷 `evaluate_risk` 的 ST 名单接入（v7.33）。

三档行为：
    不传 st_codes  → 自动读本地名称缓存（零请求）
    传 set()       → 关闭名单兜底，只看名称
    传集合         → 用调用方名单（可来自盘中池 is_st）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.risk_filter import evaluate_risk  # noqa: E402


def _bars(closes, start="2026-01-01"):
    n = len(closes)
    return pd.DataFrame({
        "date": pd.bdate_range(start, periods=n),
        "close": closes,
        "pct_chg": pd.Series(closes).pct_change().fillna(0).values * 100.0,
    })


def _flat(n=40, level=10.0):
    return _bars([level] * n)


def _idx(n=40):
    return _bars([3000.0] * n)


def test_st_by_name_blocks():
    r = evaluate_risk("600001", _flat(), _idx(), stock_name="*ST某某", st_codes=set())
    assert r["passed"] is False and r["st_by"] == "name"


def test_st_by_list_blocks_when_name_missing():
    r = evaluate_risk("600001", _flat(), _idx(), stock_name="", st_codes={"600001"})
    assert r["passed"] is False and r["st_by"] == "list"
    assert any("ST名单" in x for x in r["reasons"])


def test_empty_set_disables_list_fallback():
    """显式 set() → 不读缓存，名称也没有 → 不因名单误杀。"""
    r = evaluate_risk("600001", _flat(), _idx(), stock_name="", st_codes=set())
    assert r["st_by"] is None and r["passed"] is True


def test_normal_stock_passes_with_name():
    r = evaluate_risk("600519", _flat(), _idx(), stock_name="贵州茅台", st_codes=set())
    assert r["passed"] is True and r["st_by"] is None
