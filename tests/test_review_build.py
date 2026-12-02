# -*- coding: utf-8 -*-
"""复盘模板编排（坏数据降级 + 规则结论 + 时段）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.output import review_build as RB  # noqa: E402


def test_sec_A_degrades_without_key(monkeypatch):
    monkeypatch.setattr(RB.H, "enabled", lambda: False)
    monkeypatch.setattr(RB, "index_snapshot", lambda: {"上证": {"pct": 0.4}})
    monkeypatch.setattr(RB, "index_amount", lambda: {"total": 18200.0, "hs": 17000.0})
    a = RB.sec_A("20261202")
    assert "上证 +" in a["指数"]
    assert "18200" in a["成交额"]
    assert "未取" in a["涨停/封板率/连板"]


def test_sec_B_shape_and_table(monkeypatch):
    monkeypatch.setattr(RB.H, "enabled", lambda: True)
    rows = [{"ticker": "002197", "name": "证通电子", "continue_day_cnt": 6,
             "limit_up_time": "14:53", "seal_money": 1.2e8, "limit_up_reason": "华为+算力"},
            {"ticker": "000158", "name": "常山北明", "continue_day_cnt": 5,
             "limit_up_time": "09:25", "seal_money": 8e7, "limit_up_reason": "华为+算力租赁"}]
    monkeypatch.setattr(RB.H, "limit_up_pool", lambda d: rows)
    out = RB.sec_B("20261202")
    assert out["明细(2板以上)"][0]["代码"] == "002197"
    assert "6板1家" in out["梯队形态"] and "5板1家" in out["梯队形态"]


def test_summarise_rules():
    hot = {"A": {"涨停/封板率/连板": "涨停 120 ｜ 封板率 80.0% ｜ 连板 30 ｜ 最高 6 板"},
           "E": {"跌停": "2 只", "炸板": "20 只"}, "F": "（空仓）"}
    bits, concl = RB.summarise(hot)
    assert any("涨停 120" in b for b in bits) and "偏热" in concl

    cold = {"A": {"涨停/封板率/连板": "涨停 30 ｜ 封板率 60.0% ｜ 连板 5 ｜ 最高 3 板"},
            "E": {"跌停": "35 只", "炸板": "10 只"}}
    _, concl2 = RB.summarise(cold)
    assert "退潮" in concl2

    mid = {"A": {"涨停/封板率/连板": "涨停 60 ｜ 封板率 70.0% ｜ 连板 8 ｜ 最高 4 板"},
           "E": {"跌停": "0 只", "炸板": "10 只"}}
    _, concl3 = RB.summarise(mid)
    assert "结构性" in concl3


def test_build_post_keys(monkeypatch):
    monkeypatch.setattr(RB, "sec_A", lambda d="": {"指数": "x"})
    monkeypatch.setattr(RB, "sec_B", lambda d="", cap=30: "b")
    monkeypatch.setattr(RB, "sec_C", lambda **k: {"行业": "c"})
    monkeypatch.setattr(RB, "sec_D", lambda **k: {"行业-即时": "d"})
    monkeypatch.setattr(RB, "sec_E", lambda d="", cap=10: {"跌停": "0 只", "炸板": "0 只"})
    monkeypatch.setattr(RB, "sec_F", lambda: "（空仓）")
    monkeypatch.setattr(RB, "sec_G", lambda *a, **k: "g")
    data = RB.build_post("20261202")
    for k in ("key_info", "conclusion", "A", "B", "C", "D", "E", "F", "G", "H"):
        assert k in data


def test_build_dispatch_and_bad_phase(monkeypatch):
    monkeypatch.setattr(RB, "sec_C", lambda **k: {})
    assert "周-情绪序列" in RB.build("weekly", "20261202") or "周-主线" in RB.build("weekly", "20261202")
    with pytest.raises(ValueError):
        RB.build("monthly", "20261202")


def test_ensure_bars_budget_does_not_block(monkeypatch):
    """补日线超预算 → 返回 False（不阻塞整篇），异常也返回 False。"""
    import time

    import src.data.review_bars as RBars

    monkeypatch.setattr(RBars, "ensure_bars", lambda codes, date: time.sleep(3) or {})
    monkeypatch.setattr(RBars, "clear_bars_cache", lambda: None)
    t0 = time.time()
    assert RB._ensure_bars_with_budget(["600001"], "20261202", budget=0.2) is False
    assert time.time() - t0 < 2.0

    monkeypatch.setattr(RBars, "ensure_bars", lambda codes, date: (_ for _ in ()).throw(RuntimeError("x")))
    assert RB._ensure_bars_with_budget(["600001"], "20261202", budget=1) is False
