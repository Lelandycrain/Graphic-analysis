# -*- coding: utf-8 -*-
"""复盘模板编排（坏数据降级 + 规则结论 + 时段）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.output import review_build as RB  # noqa: E402


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """单测禁止打网络：按日补指数 / 东财自由流通 / 资金流 一律 no-op。"""
    monkeypatch.setattr("src.data.repo.ensure_index_day", lambda d: 0, raising=False)
    monkeypatch.setattr("src.data.free_float.free_shares",
                        lambda c, prefer="tushare": (None, None), raising=False)
    monkeypatch.setattr("src.factors.ths_fund.fetch_fund_flow",
                        lambda *a, **k: [], raising=False)
    monkeypatch.setattr("src.data.repo.get_data",
                        lambda *a, **k: (None, "test"), raising=False)
    monkeypatch.setattr("src.data.repo.save_item_rows", lambda *a, **k: 0, raising=False)
    monkeypatch.setattr(RB, "_hot_codes", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(RB, "_free_shares_with_budget", lambda *a, **k: {}, raising=False)


def test_sec_A_degrades_without_key(monkeypatch):
    """库/接口都取不到 → 表内全部「—」并给出来源说明（**不再回退实时**）。"""
    import pandas as pd

    monkeypatch.setattr(RB.H, "enabled", lambda: False)
    monkeypatch.setattr("src.data.query.limit_up_stat_df", lambda d="": pd.DataFrame())
    monkeypatch.setattr("src.data.query.index_daily_all", lambda: pd.DataFrame())
    monkeypatch.setattr("src.data.query.amount_by_date", lambda d: None)
    monkeypatch.setattr("src.data.query.pool_history_list", lambda k="ths": [])
    monkeypatch.setattr("src.data.query.prev_trade_date", lambda d: None)
    a = RB.sec_A("20261202")
    assert isinstance(a.get("表"), list) and len(a["表"]) >= 6
    assert all(r["今日"] == "—" for r in a["表"])
    assert "t_index_daily" in a["来源"]


def test_sec_A_table_shape(monkeypatch):
    """有库数据时：今日/昨日两列 + 6 个指标 + 特色指数块。"""
    import pandas as pd

    idx = pd.DataFrame([
        {"trade_date": "2026-12-03", "index_code": "000001", "close": 100.0},
        {"trade_date": "2026-12-04", "index_code": "000001", "close": 101.0},
    ])
    stat = pd.DataFrame([{"zt_count": 30, "seal_rate": 0.8, "lianban_count": 10,
                          "max_board": 5, "dt_count": 2, "zb_count": 5}])
    monkeypatch.setattr("src.data.query.index_daily_all", lambda: idx)
    monkeypatch.setattr("src.data.query.limit_up_stat_df", lambda d="": stat)
    monkeypatch.setattr("src.data.query.amount_by_date", lambda d: 1.0e12)
    monkeypatch.setattr("src.data.query.prev_trade_date", lambda d: "20261203")
    monkeypatch.setattr("src.data.query.pool_history_list", lambda k="ths": [
        {"date": "20261203", "zt_codes": ["1", "2"]},
        {"date": "20261204", "zt_codes": ["1", "2"]}])
    monkeypatch.setattr("src.data.query.sector_rank_rows", lambda d, t="": pd.DataFrame())
    a = RB.sec_A("20261204")
    m = {r["指标"]: r for r in a["表"]}
    assert m["上证指数"]["今日"] == "+1.00%"
    assert m["涨停板数"]["今日"] == "30"
    assert m["连板晋级率"]["今日"] == "100.0%"
    assert "特色指数" in a and len(a["特色指数"]) == 8


def test_sec_B_shape_and_table(monkeypatch):
    """sec_B 走库优先（_pool_rows）；给定 rows 输出梯队形态与明细。"""
    rows = [{"ticker": "002197", "name": "证通电子", "continue_day_cnt": 6,
             "limit_up_time": "14:53", "seal_money": 1.2e8, "limit_up_reason": "华为+算力"},
            {"ticker": "000158", "name": "常山北明", "continue_day_cnt": 5,
             "limit_up_time": "09:25", "seal_money": 8e7, "limit_up_reason": "华为+算力租赁"}]
    monkeypatch.setattr(RB, "_pool_rows", lambda item, d: rows)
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
    monkeypatch.setattr(RB, "sec_C", lambda *a, **k: {"行业": "c"})
    monkeypatch.setattr(RB, "sec_D", lambda *a, **k: {"行业-即时": "d"})
    monkeypatch.setattr(RB, "sec_E", lambda d="", cap=10: {"跌停": "0 只", "炸板": "0 只"})
    monkeypatch.setattr(RB, "sec_F", lambda: "（空仓）")
    monkeypatch.setattr(RB, "sec_G", lambda *a, **k: "g")
    data = RB.build_post("20261202")
    for k in ("key_info", "conclusion", "A", "B", "C", "D", "E", "F", "G", "H"):
        assert k in data


def test_build_dispatch_and_bad_phase(monkeypatch):
    monkeypatch.setattr(RB, "sec_C", lambda *a, **k: {})
    assert "周-情绪序列" in RB.build("weekly", "20261202") or "周-主线" in RB.build("weekly", "20261202")
    with pytest.raises(ValueError):
        RB.build("monthly", "20261202")


def test_grade_news_rules():
    """消息分级：S 政策/监管 → A 产业催化 → B 公司事件 → C 其他。"""
    assert RB.grade_news("央行宣布降准0.5个百分点") == "S"
    assert RB.grade_news("某公司中标5亿元订单") == "A"
    assert RB.grade_news("某公司回购股份并注销") == "B"
    assert RB.grade_news("乳业板块直线拉升") == "C"


def test_sec_H_reads_db_and_grades(monkeypatch):
    """sec_H 只读所选日期（两库合并）；无当日数据**不回退最新**。"""
    import pandas as pd

    rows = [{"title": "央行降准", "create_time_ms": 1700000000000},
            {"title": "公司中标订单", "create_time_ms": 1700000001000},
            {"title": "闲聊两句", "create_time_ms": 1700000002000}]
    monkeypatch.setattr("src.data.query.news_flash_df", lambda *a, **k: pd.DataFrame(rows))
    monkeypatch.setattr("src.data.query.cls_telegraph_df", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr("src.data.query.limit_up_pool_df", lambda *a, **k: pd.DataFrame())
    out = RB.sec_H("20261203")
    assert isinstance(out, dict)
    assert "S 1" in out["统计"] and "A 1" in out["统计"]
    assert "t_news_flash 3 条" in out["检索"]


def test_sec_H_no_data_no_fallback(monkeypatch):
    """当日两库都空 → 明确注明，不拿最新新闻糊弄。"""
    import pandas as pd

    monkeypatch.setattr("src.data.query.news_flash_df", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr("src.data.query.cls_telegraph_df", lambda *a, **k: pd.DataFrame())
    out = RB.sec_H("20261203")
    assert isinstance(out, str) and "未取" in out and "不回退" in out


def test_sec_H_without_data_is_honest(monkeypatch):
    """库也没有快讯时，sec_H 返回"未取"字符串而不是假装 0 条。"""
    import pandas as pd

    monkeypatch.setattr("src.data.query.news_flash_df",
                        lambda *a, **k: pd.DataFrame())
    out = RB.sec_H("20261203")
    assert isinstance(out, str) and "未取" in out


def test_recent_days_merges_pool_files(monkeypatch, tmp_path):
    """交易日 = limit_pool 文件名 ∪ features.trading_days ∪ 当天，倒序取前 N。"""
    import os

    monkeypatch.chdir(tmp_path)
    os.makedirs(os.path.join("data", "cache", "limit_pool"))
    for d in ("20261201", "20261202", "bad-name"):
        with open(os.path.join("data", "cache", "limit_pool", d + ".json"), "w") as fh:
            fh.write("{}")

    import src.web.features as F
    monkeypatch.setattr(F, "trading_days", lambda n=60: ["20261127"])

    assert RB.recent_days("20261203", 5)[:4] == ["20261203", "20261202", "20261201", "20261127"]
    # 历史日期：不包含"未来"的数据，且含自身
    assert RB.recent_days("20261201", 5)[0] == "20261201"
    assert "20261202" not in RB.recent_days("20261201", 5)
    # 参数保护
    assert len(RB.recent_days("20261203", 0)) == 1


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


def _stub_intra(monkeypatch, zt=None, zb=None, dn=None):
    zt = zt or [
        {"ticker": "000158", "name": "常山北明", "continue_day_cnt": 6,
         "limit_up_reason": "华为昇腾+算力", "limit_up_time": "09:25", "seal_money": 1.2e9},
        {"ticker": "000536", "name": "华映科技", "continue_day_cnt": 2,
         "limit_up_reason": "面板", "limit_up_time": "09:30", "seal_money": 4.5e8},
        {"ticker": "600000", "name": "浦发银行", "continue_day_cnt": 1,
         "limit_up_reason": "银行", "limit_up_time": "10:01", "seal_money": 1e8},
    ]
    zb = zb or [{"ticker": "300572", "name": "安车检测", "open_times": 17,
                 "price_change_ratio_pct": 4.1}]
    dn = dn or []
    monkeypatch.setattr(RB, "sec_C", lambda *a, **k: {"概念": {"涨幅Top": [], "跌幅Top": []}})
    monkeypatch.setattr(RB, "sec_D", lambda *a, **k: {"行业-即时": {"净流入Top": []}})
    monkeypatch.setattr(RB, "sec_F", lambda: {"来源": "paper", "持仓": []})
    monkeypatch.setattr(RB.H, "enabled", lambda: True)
    monkeypatch.setattr(RB.H, "limit_up_pool", lambda d: zt)
    monkeypatch.setattr(RB.H, "limit_break_pool", lambda d: zb)
    monkeypatch.setattr(RB.H, "limit_down_pool", lambda d: dn)
    monkeypatch.setattr(RB, "index_snapshot",
                        lambda: {"上证": {"pct": -0.18, "close": 3660.0, "amount_yi": 2000}})
    monkeypatch.setattr(RB, "index_amount",
                        lambda markets=None: {"sh": 2000, "sz": 2800, "bj": 50,
                                              "hs": 4800, "total": 4850})


def test_intra_uses_pool_counts_and_template_keys(monkeypatch):
    """盘中：用池子计家数（不用 statistics）、模板 A~F 齐全、结论为规则生成。"""
    _stub_intra(monkeypatch)
    data = RB.build_intra("20261203")
    for k in ("A", "B", "C", "D", "E", "F", "key_info", "conclusion"):
        assert k in data
    a = data["A"]["涨停/封板率/连板"]
    assert "涨停 3" in a and "炸板 1" in a and "跌停 0" in a and "最高 6 板" in a
    assert "75.0%" in a                       # 3/(3+1)
    assert "断层" in data["B"]["梯队形态"]
    assert "盘中涨停 3 家" in data["conclusion"]
    assert "不追高" in data["conclusion"]


def test_intra_shares_one_pool_snapshot(monkeypatch):
    """A 段与 E 段必须用**同一批**池子，避免家数相差 1~2。"""
    calls = {"up": 0, "br": 0, "dn": 0}

    def up(d):
        calls["up"] += 1
        return [{"ticker": "1", "continue_day_cnt": 1, "seal_money": 0}]

    def br(d):
        calls["br"] += 1
        return [{"ticker": "2", "open_times": 1}]

    def dn(d):
        calls["dn"] += 1
        return []

    monkeypatch.setattr(RB, "sec_C", lambda *a, **k: {})
    monkeypatch.setattr(RB, "sec_D", lambda *a, **k: {})
    monkeypatch.setattr(RB, "sec_F", lambda: "（空仓）")
    monkeypatch.setattr(RB.H, "enabled", lambda: True)
    monkeypatch.setattr(RB.H, "limit_up_pool", up)
    monkeypatch.setattr(RB.H, "limit_break_pool", br)
    monkeypatch.setattr(RB.H, "limit_down_pool", dn)
    monkeypatch.setattr(RB, "index_snapshot", lambda: {})
    monkeypatch.setattr(RB, "index_amount", lambda markets=None: {})
    RB.build_intra("20261203")
    assert calls["up"] <= 2 and calls["br"] <= 2      # 主取 1 次 + sec_B 1 次


def test_phase_detection_and_prefix():
    import datetime as dt

    def at(h, m, wd=0):
        return dt.datetime(2026, 12, 7, h, m)  # 2026-12-07 是周一

    assert RB.detect_phase(at(8, 50)) == "pre"
    assert RB.detect_phase(at(9, 29)) == "pre"
    assert RB.detect_phase(at(9, 31)) == "intra"
    assert RB.detect_phase(at(12, 0)) == "intra"     # 午休仍算盘中
    assert RB.detect_phase(at(14, 56)) == "intra"    # 14:57 前仍是连续竞价（intra）
    assert RB.detect_phase(at(15, 0)) == "post"      # 15:00 起为收盘定稿（post）
    assert RB.detect_phase(at(19, 30)) == "post"     # 隔夜 → post
    assert RB.detect_phase(at(3, 0)) == "post"       # 凌晨 → overnight → post
    assert RB.detect_phase(dt.datetime(2026, 12, 5, 10, 0)) == "weekly"   # 周六
    assert RB.resolve_phase("auto", at(10, 0)) == "intra"
    assert RB.resolve_phase("post") == "post"
    with pytest.raises(ValueError):
        RB.resolve_phase("monthly")
    assert RB.PREFIX["post"] == "review_template"
    assert RB.PREFIX["intra"] == "review_intra"
    assert set(RB.PREFIX) == set(RB.PHASES)

