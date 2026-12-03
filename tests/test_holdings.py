# -*- coding: utf-8 -*-
"""F 持仓来源：纸面账户 + 手动覆盖。"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.paper import holdings as HD  # noqa: E402
from src.paper import store  # noqa: E402
from src.paper.position_book import Lot, PositionBook  # noqa: E402


def _book(tmp_path):
    b = PositionBook(cash=100000.0)
    b.lots["600001"] = [Lot(code="600001", shares=1000, price=10.0, fee=5.0,
                            date=pd.Timestamp("2026-11-30"), reason="打板")]
    store.save_book(b, base=str(tmp_path))
    return b


def test_load_holdings_from_paper(tmp_path):
    _book(tmp_path)
    rows = HD.load_holdings(base=str(tmp_path))
    assert len(rows) == 1
    r = rows[0]
    assert r["code"] == "600001" and r["shares"] == 1000
    assert abs(r["avg_cost"] - 10.005) < 1e-9
    assert r["lots"] == 1 and r["first_date"] == "2026-11-30"


def test_load_holdings_empty_book(tmp_path):
    assert HD.load_holdings(base=str(tmp_path)) == []


def test_manual_save_load_and_merge(tmp_path):
    _book(tmp_path)
    mp = str(tmp_path / "holdings_manual.json")
    HD.save_manual([{"code": "600001", "shares": 500, "price": 9.5, "date": "2026-12-01"},
                    {"code": "000002", "shares": 2000, "price": 7.0, "date": "2026-12-01"}], mp)
    rows, src = HD.view_holdings(base=str(tmp_path), manual_path=mp)
    by = {r["code"]: r for r in rows}
    assert src == "paper+manual"
    assert by["600001"]["shares"] == 500 and by["600001"]["override"] is True
    assert by["600001"]["avg_cost"] == 9.5
    assert by["000002"]["shares"] == 2000 and by["000002"]["lots"] == 0


def test_manual_only_when_no_paper(tmp_path):
    mp = str(tmp_path / "m.json")
    HD.save_manual([{"code": "300001", "shares": 100, "price": 20.0, "date": "2026-12-01"}], mp)
    rows, src = HD.view_holdings(base=str(tmp_path / "empty"), manual_path=mp)
    assert src == "manual" and rows[0]["code"] == "300001"


def test_zero_shares_hides_paper(monkeypatch):
    """手动项 shares<=0 = 隐藏该代码（纸面账本不动，但报告 F 段不显示）。"""
    monkeypatch.setattr(HD, "load_holdings", lambda base=None: [
        {"code": "001326", "shares": 100, "avg_cost": 10.0, "lots": 1,
         "first_date": "", "last_date": ""},
        {"code": "002963", "shares": 200, "avg_cost": 20.0, "lots": 1,
         "first_date": "", "last_date": ""},
    ])
    monkeypatch.setattr(HD, "load_manual", lambda path=HD.MANUAL_FILE: [
        {"code": "001326", "shares": 0, "price": 0.0, "date": ""},
    ])
    rows, src = HD.view_holdings()
    assert [r["code"] for r in rows] == ["002963"]      # 001326 被隐藏
    assert src == "paper"                               # 没有可见手动项 → 仍算 paper


def test_zero_shares_alone_returns_empty(monkeypatch):
    monkeypatch.setattr(HD, "load_holdings", lambda base=None: [
        {"code": "001326", "shares": 100, "avg_cost": 10.0, "lots": 1,
         "first_date": "", "last_date": ""}])
    monkeypatch.setattr(HD, "load_manual", lambda path=HD.MANUAL_FILE: [
        {"code": "001326", "shares": 0, "price": 0.0, "date": ""}])
    rows, src = HD.view_holdings()
    assert rows == [] and src == "empty"


def test_manual_bad_file_returns_empty(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{not json", encoding="utf-8")
    assert HD.load_manual(str(p)) == []
