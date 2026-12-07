# -*- coding: utf-8 -*-
"""X7 严重异动：官方名单 ∪ 自算（v7.05）。官方会漏 → 必须两侧并列。"""
from src.factors import risk_monitor as RM


def test_classify_type():
    assert RM.classify_type(1) == "严重异动"
    assert RM.classify_type(2) == "严重异动"
    assert RM.classify_type(3) == "重点监控"
    assert RM.classify_type(None) == "重点监控"


def test_from_review_rows_threshold():
    rows = [
        {"code": "002148", "name": "北纬科技", "dev10": 100.09, "dev30": 94.7},
        {"code": "002685", "name": "华东重机", "dev10": 94.27, "dev30": 91.5},
        {"code": "600000", "name": "浦发银行", "dev10": 10.2, "dev30": 5.0},
        {"code": "600001", "name": "无日线", "dev10": None, "dev30": None},
    ]
    ours = RM.from_review_rows(rows)
    codes = [x["code"] for x in ours]
    assert "002148" in codes and "002685" in codes      # 越线 / 贴线
    assert "600000" not in codes                        # 远未贴线
    assert "600001" not in codes                        # 无日线不参与
    lv = {x["code"]: x["level"] for x in ours}
    assert lv["002148"] == "涨·越线" and lv["002685"] == "涨·贴线"


def test_from_review_rows_downside():
    """向下异动同样算严重异动：10 日 −50% / 30 日 −70%（688613 实测 dev30 −66%）。"""
    rows = [{"code": "688613", "name": "奥精医疗", "dev10": -32.36, "dev30": -66.18}]
    ours = RM.from_review_rows(rows)
    assert len(ours) == 1
    assert ours[0]["dir"] == "跌"
    assert ours[0]["level"] == "跌·贴线"          # 66.18/70 = 94.5%


def test_merge_tags_three_ways():
    off = [{"code": "002148", "name": "北纬科技", "level": "严重异动",
            "start": "11-25", "end": "11-28", "source": "官方"},
           {"code": "600825", "name": "新华传媒", "level": "严重异动",
            "start": "11-20", "end": "11-27", "source": "官方"}]
    ours = [{"code": "002148", "name": "北纬科技", "level": "越线", "ratio": 1.0,
             "dev10": 100.0, "dev30": 94.0, "source": "自算"},
            {"code": "603324", "name": "盛剑科技", "level": "贴线", "ratio": 0.85,
             "dev10": 85.0, "dev30": 42.0, "source": "自算"}]
    m = RM.merge(off, ours)
    tags = {x["code"]: x["tag"] for x in m}
    assert tags["002148"] == "双方"
    assert tags["600825"] == "仅官方"          # 官方有、我们没覆盖
    assert tags["603324"] == "仅我们"          # **我们算出来、官方漏了**
    assert m[0]["code"] == "002148"            # 双方排最前


def test_format_lines_shows_both_sides():
    off = [{"code": "600825", "name": "新华传媒", "level": "严重异动",
            "start": "11-20", "end": "11-27", "source": "官方"}]
    ours = [{"code": "603324", "name": "盛剑科技", "level": "贴线", "ratio": 0.85,
             "dev10": 85.0, "dev30": 42.0, "source": "自算"}]
    txt = "\n".join(RM.format_lines(RM.merge(off, ours)))
    assert "仅官方 1" in txt and "仅我们 1" in txt
    assert "600825" in txt and "603324" in txt
    assert "官方可能漏" in txt


def test_empty_both_sides():
    txt = "\n".join(RM.format_lines([]))
    assert "都为空" in txt


def test_official_returns_empty_without_key(monkeypatch):
    monkeypatch.delenv("HITHINK_FINANCE_API_KEY", raising=False)
    monkeypatch.setattr("src.data.hithink._key_file", lambda: "")
    # 本机存在 `.hithink_key` 时需显式关闭（否则仍能取到数据）
    monkeypatch.setattr("src.data.hithink.enabled", lambda: False)
    assert RM.official("current") == []
