# -*- coding: utf-8 -*-
"""产业链知识库 + sec_CHAIN 离线测试（不访问网络/数据库）。"""
import pandas as pd
import pytest

from src.factors import chain as CH


def test_config_layers_and_codes():
    keys = CH.list_chains()
    assert "huawei_compute" in keys
    cfg = CH.load_chain("huawei_compute")
    layers = cfg["layers"]
    assert len(layers) >= 8
    codes = [s["code"] for L in layers for nd in L["nodes"] for s in nd["stocks"]]
    assert len(codes) >= 60
    assert all(len(c.split(".")[0]) == 6 for c in codes)
    # 每个环节都要有 role（知识资产，不是裸代码）
    assert all(s.get("role") for L in layers for nd in L["nodes"] for s in nd["stocks"])


def test_status_cross_by_code_not_name(monkeypatch):
    """同名/改名不会错配：只按代码交叉。"""
    cfg = {"layers": [{"layer": "L1", "desc": "", "nodes": [
        {"seg": "S1", "stocks": [
            {"name": "同名股", "code": "600001.SH", "role": "r"},
            {"name": "同名股", "code": "600002.SH", "role": "r"},
            {"name": "另一股", "code": "600003.SH", "role": "r"}]}]}]}
    monkeypatch.setattr(CH, "load_chain", lambda k: cfg)
    monkeypatch.setattr(CH, "_pool_maps", lambda d: (
        {"600001": {"continue_day_cnt": 3, "seal_money": 1e8}},
        {"600002": {"open_times": 2}},
        {"600003": {"code": "600003"}}))
    monkeypatch.setattr(CH, "_pct_map", lambda codes, d: {"600001": 10.0, "600002": -2.5})

    snap = CH.chain_snapshot("x", "20261207")
    st = {s["code"]: s["status"] for L in snap["layers"] for nd in L["nodes"] for s in nd["stocks"]}
    assert st["600001.SH"] == "涨停"
    assert st["600002.SH"] == "炸板"
    assert st["600003.SH"] == "跌停"
    assert snap["summary"] == {"total": 3, "limit": 1, "break": 1, "down": 1,
                               "avg_pct": 3.75, "with_pct": 2}


def test_snapshot_rows_shape(monkeypatch):
    cfg = {"layers": [{"layer": "L", "desc": "", "nodes": [
        {"seg": "S", "stocks": [{"name": "A", "code": "000001.SZ", "role": "r"}]}]}]}
    monkeypatch.setattr(CH, "load_chain", lambda k: cfg)
    monkeypatch.setattr(CH, "_pool_maps", lambda d: ({}, {}, {}))
    monkeypatch.setattr(CH, "_pct_map", lambda codes, d: {"000001": 1.23})
    rows = CH.snapshot_rows("x", "2026-12-07")
    assert len(rows) == 1
    r = rows[0]
    assert r["trade_date"] == "20261207"
    assert r["code"] == "000001" and r["status"] == "—" and r["pct"] == 1.23


def test_sec_chain_render_offline(monkeypatch):
    from src.output import report_html as RH
    from src.output import review_build as RB

    fake = {"key": "x", "name": "链", "desc": "", "date": "20261207",
            "layers": [{"layer": "上游 · 设备", "desc": "d", "nodes": [
                {"seg": "光模块", "stocks": [
                    {"name": "龙头", "code": "300308.SZ", "role": "r", "pct": 10.0,
                     "status": "涨停", "boards": 2, "boards_text": "2板",
                     "seal_yi": 1.5, "reason": "", "time": ""},
                    {"name": "炸板股", "code": "002396.SZ", "role": "r", "pct": 4.3,
                     "status": "炸板", "open_times": 2}]}]}],
            "summary": {"total": 2, "limit": 1, "break": 1, "down": 0,
                        "avg_pct": 7.15, "with_pct": 2},
            "rows": []}
    monkeypatch.setattr(CH, "chain_snapshot", lambda k, d: fake)
    sec = RB.sec_CHAIN("20261207")
    assert "涨停 1" in sec["摘要"] and "炸板 1" in sec["摘要"]
    assert len(sec["分层强度"]) == 1 and len(sec["分层"]) == 1
    html = RH.render_html({"date": "20261207", "CHAIN": sec})
    assert "产业链（华为算力）" in html and "2板" in html and "炸板" in html
