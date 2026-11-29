# -*- coding: utf-8 -*-
"""Market Dumps 纯函数测试（离线，不下载）。"""
import pandas as pd

from src.data import hithink_dump as D


def _raw():
    """构造与官方 dump 同构的最小数据（date_ms 为东八区零点）。"""
    ms = int(pd.Timestamp("2026-11-27 00:00", tz="Asia/Shanghai").timestamp() * 1000)
    ms2 = int(pd.Timestamp("2026-11-26 00:00", tz="Asia/Shanghai").timestamp() * 1000)
    return pd.DataFrame([
        {"thscode": "600519.SH", "currency": "CNY", "interval": "1d", "adjusted": "none",
         "date_ms": ms2, "open_price": 1.0, "high_price": 1.1, "low_price": 0.9,
         "close_price": 1.0, "volume": 10, "turnover": 100},
        {"thscode": "600519.SH", "currency": "CNY", "interval": "1d", "adjusted": "none",
         "date_ms": ms, "open_price": 1.0, "high_price": 1.2, "low_price": 0.95,
         "close_price": 1.1, "volume": 12, "turnover": 120},
        {"thscode": "000001.SZ", "currency": "CNY", "interval": "1d", "adjusted": "none",
         "date_ms": ms, "open_price": 2.0, "high_price": 2.1, "low_price": 1.9,
         "close_price": 2.0, "volume": 20, "turnover": 400},
    ])


def test_to_daily_maps_columns_and_date():
    d = D.to_daily(_raw())
    assert list(d.columns) == ["ticker", "date", "open", "high", "low", "close",
                               "volume", "amount"]
    assert set(d["date"]) == {"20261126", "20261127"}          # 东八区日期，不偏移
    assert d[d["ticker"] == "600519"]["close"].tolist() == [1.0, 1.1]
    assert d[d["ticker"] == "600519"]["amount"].tolist() == [100, 120]


def test_summary_counts():
    s = D.summary(_raw())
    assert s["rows"] == 3
    assert s["stocks"] == 2
    assert s["dates"] == 2
    assert s["date_min"] == "20261126" and s["date_max"] == "20261127"
    assert s["per_day_min"] == 1 and s["per_day_max"] == 2


def test_download_kind_whitelist():
    import pytest

    with pytest.raises(ValueError):
        D.download("not-a-kind")
