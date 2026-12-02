# -*- coding: utf-8 -*-
"""G 观察池规则（v7.34）单测：涨停/炸板天数、换手序列、五条件筛选与排序。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors import watchlist as W  # noqa: E402


def _pools():
    return {
        "20260101": {"zt": ["600001", "600002"], "zb": []},
        "20260102": {"zt": ["600001"], "zb": ["600003"]},
        "20260103": {"zt": [], "zb": ["600001", "600003"]},
        "20260104": {"zt": ["600002"], "zb": []},
    }


def test_active_days_counts_zt_or_zb_distinct_dates():
    p = _pools()
    assert W.active_days("600001", p) == 3        # 0101 zt + 0102 zt + 0103 zb
    assert W.active_days("600003", p) == 2        # 0102 zb + 0103 zb
    assert W.active_days("600002", p) == 2
    assert W.active_days("600009", p) == 0


def test_active_days_respects_window():
    p = _pools()
    assert W.active_days("600001", p, window=2) == 1   # 只看 0103(zb)/0104
    assert W.active_days("600002", p, window=1) == 1   # 只看 0104(zt)


def test_turnover_series_and_zero_guard():
    s = W.turnover_series(amounts=[1e8, 2e8], closes=[10.0, 20.0], shares=1e8)
    assert abs(s[0] - 0.1) < 1e-9 and abs(s[1] - 0.1) < 1e-9
    assert W.turnover_series([1e8], [10.0], None) == [None]
    assert W.turnover_series([1e8], [0.0], 1e8) == [None]


def test_turnover_days_threshold():
    s = [0.05, 0.20, 0.25, None, 0.199]
    assert W.turnover_days(s) == 2
    assert W.turnover_days(s, threshold=0.05) == 4


def _row(code, pct10=0.25, ma=True, listed=300):
    return {"code": code, "name": "N" + code, "pct10": pct10,
            "ma_bullish": ma, "listed_days": listed}


def _base(**kw):
    hot = kw.pop("hot", ["600001", "600002", "600003"])
    active = kw.pop("active", {"600001": 2, "600002": 2, "600003": 2})
    turn = kw.pop("turn", {"600001": 2, "600002": 2, "600003": 2})
    rows = kw.pop("rows", [_row("600001", 0.30), _row("600002", 0.25), _row("600003", 0.21)])
    return W.watchlist(rows, hot_codes=hot, active_count=active,
                       turnover_count=turn, **kw)


def test_watchlist_passes_and_sorts_by_pct10():
    out = _base()
    assert [r["code"] for r in out] == ["600001", "600002", "600003"]


def test_watchlist_hard_filters():
    # 10 日涨幅不足
    assert [r["code"] for r in _base(rows=[_row("600001", 0.19)])] == []
    # 非多头
    assert [r["code"] for r in _base(rows=[_row("600001", ma=False)])] == []
    # 次新（上市 <120 日）
    assert [r["code"] for r in _base(rows=[_row("600001", listed=100)])] == []
    # ST（只给 1 只，且它在 ST 名单里）
    assert [r["code"] for r in _base(rows=[_row("600001")], st_codes={"600001"})] == []
    # ST 只影响命中的那只
    assert [r["code"] for r in _base(st_codes={"600001"})] == ["600002", "600003"]
    # 热度不在 1~200
    assert [r["code"] for r in _base(hot={"600002"})] == ["600002"]
    # 活跃天数不足
    assert [r["code"] for r in _base(active={"600001": 1})] == []
    # 换手天数不足
    assert [r["code"] for r in _base(turn={"600001": 1})] == []


def test_watchlist_top_n_and_missing_fields_are_conservative():
    rows = [_row("600001", 0.30), {"code": "600002", "name": "x", "pct10": None,
                                   "ma_bullish": True, "listed_days": 300}]
    out = W.watchlist(rows, hot_codes=["600001", "600002"],
                      active_count={"600001": 2, "600002": 2},
                      turnover_count={"600001": 2, "600002": 2}, top=1)
    assert [r["code"] for r in out] == ["600001"]


def test_load_pools_reads_dict_and_string(tmp_path):
    (tmp_path / "20260101.json").write_text(
        json.dumps({"date": "20260101", "zt": [{"ticker": "600001"}, "600002"],
                    "zb": [{"code": "600003"}], "dt": []}, ensure_ascii=False),
        encoding="utf-8")
    (tmp_path / "20260102.json").write_text(
        json.dumps({"date": "20260102", "zt": ["600001"], "zb": []}, ensure_ascii=False),
        encoding="utf-8")
    p = W.load_pools(str(tmp_path))
    assert p["20260101"]["zt"] == ["600001", "600002"]
    assert p["20260101"]["zb"] == ["600003"]
    assert W.active_days("600001", p) == 2


def test_load_pools_reads_official_shape(tmp_path):
    """真实结构：{date, zt:{total,item:[{thscode,ticker,...}]}, zb:{...}}。"""
    (tmp_path / "20261202.json").write_text(
        json.dumps({"date": "20261202",
                    "zt": {"total": 2, "item": [{"thscode": "000158.SZ", "ticker": "000158"},
                                                {"thscode": "002197.SZ", "ticker": "002197"}]},
                    "zb": {"total": 1, "item": [{"thscode": "300369.SZ"}]},
                    "dt": {"total": 0, "item": []}}, ensure_ascii=False),
        encoding="utf-8")
    p = W.load_pools(str(tmp_path))
    assert p["20261202"]["zt"] == ["000158", "002197"]
    assert p["20261202"]["zb"] == ["300369"]      # 只有 thscode 也能取
    assert W.active_days("000158", p) == 1
