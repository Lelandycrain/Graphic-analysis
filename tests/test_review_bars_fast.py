# -*- coding: utf-8 -*-
"""官方批量补日线（② 提速）的纯函数测试，离线。"""
import pandas as pd
import pytest

from src.data import review_bars_fast as F


def test_batch_df_maps_and_pct():
    ms = int(pd.Timestamp("2026-11-26 00:00", tz="Asia/Shanghai").timestamp() * 1000)
    ms2 = int(pd.Timestamp("2026-11-27 00:00", tz="Asia/Shanghai").timestamp() * 1000)
    rows = [
        {"date_ms": ms, "open_price": 10.0, "high_price": 10.5, "low_price": 9.9,
         "close_price": 10.0, "volume": 1000, "turnover": 10000},
        {"date_ms": ms2, "open_price": 10.0, "high_price": 11.0, "low_price": 10.0,
         "close_price": 11.0, "volume": 1200, "turnover": 13000},
    ]
    d = F._batch_df(rows)
    assert list(d.columns) == F.COLS
    assert d["date"].tolist() == ["20261126", "20261127"]
    assert d["amount"].tolist() == [10000, 13000]
    assert round(float(d["pct_chg"].iloc[-1]), 6) == 10.0     # 10.0 → 11.0


def test_batch_df_empty():
    assert F._batch_df([]) is None


def test_ensure_requires_key(monkeypatch):
    import src.data.hithink as H

    monkeypatch.delenv(H.KEY_ENV, raising=False)
    monkeypatch.setattr(H, "_key_file", lambda: "")
    # 本机存在 `.hithink_key` 时，仅清环境变量不足以保证"无 Key" → 直接关掉
    monkeypatch.setattr(H, "enabled", lambda: False)
    assert F.ensure_bars_official(["600519"], "20261127") == {"_": "no_key"}
