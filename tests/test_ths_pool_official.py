# -*- coding: utf-8 -*-
"""官方池 → 网页池形状 的适配器测试（离线，monkeypatch H）。"""
import sys

import pytest

from src.data import ths_pool_official as PO


@pytest.fixture
def fake_H(monkeypatch):
    """伪造官方 API：2 只涨停（1 只 ST）+ 1 只炸板 + 1 只跌停。"""
    import src.data.hithink as mod

    def limit_up_pool(date):
        return [
            {"ticker": "603960", "name": "克来机电", "is_st": False,
             "continue_day_cnt": 6, "continue_day_text": "6连板",
             "limit_up_time": "09:25", "limit_up_reason": "工业机器人",
             "seal_money": 3.06e8, "max_seal_money": 4e8, "open_times": 0},
            {"ticker": "600180", "name": "*ST瑞茂", "is_st": True,
             "continue_day_cnt": 4, "continue_day_text": "4连板",
             "limit_up_time": "09:25", "limit_up_reason": "重整",
             "seal_money": 1e8, "max_seal_money": 1e8, "open_times": None},
        ]

    def limit_up_statistics(date):
        return {"limit_up_stock_count": 1, "touched_limit_up_stock_count": 2,
                "open_stock_count": 1}

    def limit_break_pool(date):
        return [{"ticker": "002219", "name": "新里程", "open_times": 5,
                 "first_seal_time": "14:18", "turnover": 4.56e8,
                 "turnover_ratio_pct": 7.19, "price_change_ratio_pct": 3.2}]

    def limit_down_pool(date):
        return [{"ticker": "600001", "name": "示例跌停", "first_limit_time": "09:35",
                 "turnover_ratio_pct": 4.2, "price_change_ratio_pct": -10.0}]

    monkeypatch.setattr(mod, "limit_up_pool", limit_up_pool)
    monkeypatch.setattr(mod, "limit_up_statistics", limit_up_statistics)
    monkeypatch.setattr(mod, "limit_break_pool", limit_break_pool)
    monkeypatch.setattr(mod, "limit_down_pool", limit_down_pool)
    return mod


def test_zt_rows_maps_and_drops_st(fake_H):
    rows, total, payload = PO.zt_rows("20261127")
    assert len(rows) == 1                       # ST 被单列
    r = rows[0]
    assert r["code"] == "603960" and r["name"] == "克来机电"
    assert r["high_days"] == "6连板"             # 直接用官方文本
    assert r["first_limit_up_time"] == "09:25"  # 保持 HH:MM（不臆造 epoch）
    assert r["order_amount"] == 3.06e8
    assert r["turnover_rate"] is None           # 官方无换手率 → None，不编 0
    assert r["limit_up_type"] == "-"            # 官方无类型
    assert r["reason_type"] == "工业机器人"
    assert payload["_st_n"] == 1 and payload["_stat_num"] == 1
    assert payload["_agg"] == "statistics"


def test_zt_rows_without_statistics(fake_H, monkeypatch):
    """统计接口挂了 → 仍返回行，_agg=none（不阻塞复盘）。"""
    def boom(date):
        raise RuntimeError("5003")

    monkeypatch.setattr(fake_H, "limit_up_statistics", boom)
    rows, total, payload = PO.zt_rows("20261127")
    assert len(rows) == 1 and payload["_agg"] == "none"
    assert "limit_up_count" not in payload


def test_zb_rows_shape(fake_H):
    rows, n = PO.zb_rows("20261127")
    assert n == 1
    z = rows[0]
    assert z["c"] == "002219" and z["n"] == "新里程"
    assert z["zbc"] == 5 and z["fbt"] == "14:18"
    assert z["fund"] is None                    # 官方无封单额
    assert z["turnover"] == 4.56e8


def test_dt_rows_shape(fake_H):
    rows, n = PO.dt_rows("20261127")
    assert n == 1 and rows[0]["fbt"] == "09:35"


def test_hhmm_validation():
    assert PO._hhmm("09:25") == "09:25"
    assert PO._hhmm("9:25") is None
    assert PO._hhmm(None) is None
