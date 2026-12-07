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
    monkeypatch.setattr(CH, "chain_history", lambda k, d, n=5: [
        {"date": "20261204", "limit": 2, "break": 0, "avg_pct": 1.2},
        {"date": "20261207", "limit": 1, "break": 1, "avg_pct": 7.15}])
    sec = RB.sec_CHAIN("20261207", key="x")
    blocks = sec["chains"]
    assert len(blocks) == 1
    assert "涨停 1" in blocks[0]["摘要"] and "炸板 1" in blocks[0]["摘要"]
    assert len(blocks[0]["分层强度"]) == 1
    assert len(blocks[0]["演进"]) == 2 and "1207" in blocks[0]["演进"][1]
    html = RH.render_html({"date": "20261207", "CHAIN": sec})
    assert "产业链" in html and "2板" in html and "近 5 日演进" in html


def test_match_chains_by_keywords(monkeypatch):
    """主线词 → 按 keywords 命中数排序；未命中不返回。"""
    monkeypatch.setattr(CH, "list_chains", lambda: ["ai", "robot_humanoid", "huawei_compute"])
    monkeypatch.setattr(CH, "load_chain", lambda k: {
        "ai": {"keywords": ["人工智能", "算力", "CPO"]},
        "robot_humanoid": {"keywords": ["机器人", "减速器"]},
        "huawei_compute": {"keywords": ["昇腾", "算力"]},
    }[k])
    m = CH.match_chains(["算力", "CPO", "光模块", "减速器"])
    assert m[0][0] == "ai" and m[0][1] == 2 and m[0][2] == ["算力", "CPO"]
    rest = sorted(x[0] for x in m[1:])
    assert rest == ["huawei_compute", "robot_humanoid"]
    assert CH.match_chains(["白酒"]) == []


def test_sec_chain_filters_by_mainline(monkeypatch):
    """默认只展示命中主线的链，并注明匹配依据。"""
    from src.output import review_build as RB

    monkeypatch.setattr(CH, "mainline_terms", lambda d, **kw: ["人工智能", "算力"])
    monkeypatch.setattr(CH, "match_chains", lambda t: [("ai", 2, ["人工智能", "算力"])])
    monkeypatch.setattr(CH, "chain_snapshot", lambda k, d: {
        "key": k, "name": "人工智能（AI）产业链", "layers": [], "rows": [],
        "summary": {"total": 10, "limit": 2, "break": 1, "down": 0,
                    "avg_pct": 3.1, "with_pct": 10}})
    monkeypatch.setattr(CH, "chain_history", lambda k, d, n=5: [])
    sec = RB.sec_CHAIN("20261207")
    assert [b["名称"] for b in sec["chains"]] == ["人工智能（AI）产业链"]
    assert "命中" in sec["匹配"]
