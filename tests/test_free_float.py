# -*- coding: utf-8 -*-
"""自由流通股本与「实际换手率」公式（v7.34）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data import free_float as FF  # noqa: E402


def test_em_symbol_mapping():
    assert FF.em_symbol("600519") == "SH600519"
    assert FF.em_symbol("688981") == "SH688981"
    assert FF.em_symbol("000001") == "SZ000001"
    assert FF.em_symbol("300750") == "SZ300750"
    assert FF.em_symbol("830799") == "BJ830799"


def test_parse_em_free_shares():
    txt = '{"ssbk":[{"FREE_SHARES":1250081601,"NON_FREE_SHARES":0}]}'
    assert FF.parse_em_free_shares(txt) == 1250081601.0
    assert FF.parse_em_free_shares('{"a":1}') is None
    assert FF.parse_em_free_shares("") is None


def test_turnover_pct_formula():
    # 成交股数 1,000 万股 / 自由流通 5,000 万股 = 20%
    assert FF.turnover_pct(volume_shares=1e7, free_share=5e7) == 20.0
    # 无股数时用 成交额/价格 估算：3 亿 / 30 元 = 1000 万股 → 20%
    assert FF.turnover_pct(amount=3e8, price=30.0, free_share=5e7) == 20.0
    # 缺关键项 → None
    assert FF.turnover_pct(volume_shares=1e7) is None
    assert FF.turnover_pct(amount=3e8, price=None, free_share=5e7) is None
    assert FF.turnover_pct(volume_shares=1e7, free_share=0) is None


def test_free_shares_prefers_em_and_caches(monkeypatch):
    calls = []

    def fake_fetch(code, **kw):
        calls.append(code)
        return 5e7

    monkeypatch.setattr(FF, "fetch_em_free_shares", fake_fetch)
    FF._CACHE.clear()
    shares, basis = FF.free_shares("600001", prefer="em")
    assert shares == 5e7 and basis == "em_free"
    FF.free_shares("600001", prefer="em")          # 命中缓存
    assert len(calls) == 1
    FF._CACHE.clear()


def test_free_shares_none_when_unavailable(monkeypatch):
    monkeypatch.setattr(FF, "fetch_em_free_shares", lambda *a, **k: None)
    FF._CACHE.clear()
    assert FF.free_shares("600002", prefer="em") == (None, None)
    FF._CACHE.clear()
