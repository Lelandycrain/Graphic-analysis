# -*- coding: utf-8 -*-
"""板块（概念/行业/特色）当日涨跌排名。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors import sector_rank as SR  # noqa: E402

CAT = [{"thscode": "886001.TI", "name": "A概念"},
       {"thscode": "886002.TI", "name": "B概念"},
       {"thscode": "886003.TI", "name": "C概念"},
       {"thscode": "886004.TI", "name": "D概念"}]

SNAP = {"886001.TI": {"price_change_ratio_pct": 3.2},
        "886002.TI": {"price_change_ratio_pct": -1.5},
        "886003.TI": {"price_change_ratio_pct": 5.0},
        "886004.TI": {"price_change_ratio_pct": None}}


def test_rank_top_bottom_and_skip_none(monkeypatch):
    monkeypatch.setattr(SR.H, "index_snapshot", lambda codes: {c: SNAP[c] for c in codes if c in SNAP})
    r = SR.rank("cn_concept", top=2, bottom=1, catalog=CAT)
    assert r["total"] == 3                       # None 的那只被剔除
    assert [x["code"] for x in r["top"]] == ["886003.TI", "886001.TI"]
    assert [x["code"] for x in r["bottom"]] == ["886002.TI"]
    assert r["top"][0]["pct"] == 5.0


def test_rank_rejects_bad_tag():
    with pytest.raises(ValueError):
        SR.rank("sw_industry", catalog=CAT)


def test_day_pct_chunks(monkeypatch):
    calls = []

    def fake(codes):
        calls.append(list(codes))
        return {c: {"price_change_ratio_pct": 1.0} for c in codes}

    monkeypatch.setattr(SR.H, "index_snapshot", fake)
    codes = ["886%03d.TI" % i for i in range(120)]
    out = SR.day_pct(codes)
    assert len(out) == 120 and [len(c) for c in calls] == [50, 50, 20]


def test_rank_multi_tolerates_failure(monkeypatch):
    def boom(tag):
        if tag == "tszs":
            raise RuntimeError("no permission")
        return CAT

    monkeypatch.setattr(SR.H, "index_catalog", boom)
    monkeypatch.setattr(SR.H, "index_snapshot", lambda codes: {c: SNAP[c] for c in codes if c in SNAP})
    out = SR.rank_multi(("cn_concept", "tszs"), top=1)
    assert out["cn_concept"]["total"] == 3
    assert out["tszs"] == {"tag": "tszs", "total": 0, "top": [], "bottom": []}
