# -*- coding: utf-8 -*-
"""新增「每日快照 / 可回补」数据项（离线）：注册信息 + transform 形状 + 预取段。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data import repo, timeframe as TF  # noqa: E402


def test_registered_in_db():
    """新数据项都已注册，且指向正确表。"""
    want = {
        "stock_fund": "t_stock_fund_daily",
        "sector_rank": "t_sector_rank_daily",
        "unlock": "t_unlock",
        "holder_change": "t_holder_change",
        "skyrocket": "t_hot_rank",
    }
    for item, table in want.items():
        assert item in repo.DATA_ITEMS, item
        assert repo.DATA_ITEMS[item]["table"] == table


def test_prefetch_segments_cover_new_items():
    expect = {
        "unlock": ("pre", "after", "overnight", "weekly"),
        "holder_change": ("pre", "after", "overnight", "weekly"),
    }
    for item, segs in expect.items():
        assert repo._PREFETCH_SEGMENTS.get(item) == segs, item
        for s in segs:
            assert s in TF.SEGMENTS
    # 当日实时项：不进预取（由 09:26 / 15:35 定时 dump）
    # 注：auction_snapshot 保留「竞价两段」的就绪标记，但 realtime=True 仍会被预取层跳过
    for it in ("stock_fund", "sector_rank", "auction_snapshot", "anomaly", "skyrocket"):
        assert repo.DATA_ITEMS[it].get("realtime") is True, it
        assert it in repo.LIVE_ONLY, it
    for it in ("stock_fund", "sector_rank", "anomaly", "skyrocket"):
        assert it not in repo._PREFETCH_SEGMENTS, it


def test_stock_fund_transform():
    df = repo._t_stock_fund("20261204", [
        {"code": "600000", "name": "浦发银行", "period": 0, "side": "up", "net": 1.23},
        {"code": "1", "name": "短码", "period": 5, "side": "down", "net": -0.5},
    ])
    assert len(df) == 2
    assert set(df.columns) >= {"trade_date", "period", "side", "code", "name", "net"}
    assert df.iloc[0]["code"] == "600000"
    assert df.iloc[1]["code"] == "000001"     # 自动补 6 位


def test_sector_rank_transform():
    df = repo._t_sector_rank("20261204", [
        {"tag": "industry", "sector_code": "881101", "name": "半导体", "pct": 3.2, "rank_no": 1},
    ])
    assert len(df) == 1
    assert df.iloc[0]["tag"] == "industry" and float(df.iloc[0]["pct"]) == 3.2


def test_unlock_and_holder_transform():
    u = repo._t_unlock("20261204", [
        {"code": "600000", "release_date": "2026-12-04", "shares": 1000,
         "ratio": 1.5, "type": "定增"}])
    assert len(u) == 1 and str(u.iloc[0]["release_date"]) == "2026-12-04"
    h = repo._t_holder_change("20261204", [
        {"code": "600000", "ann_date": "2026-12-04", "holder": "某某",
         "change_shares": -1000, "change_ratio": 0.1, "change_type": "减持"}])
    assert len(h) == 1 and h.iloc[0]["change_type"] == "减持"


def test_skyrocket_rank_type():
    df = repo._t_skyrocket("20261204", [{"ticker": "600000", "name": "浦发", "rank": 3}])
    assert df.iloc[0]["rank_type"] == "skyrocket"
    assert df.iloc[0]["code"] == "600000"
