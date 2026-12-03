# -*- coding: utf-8 -*-
"""HTML 渲染：结构、自包含、组件与降级。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.output import report_html as RH  # noqa: E402

DATA = {
    "date": "20261202",
    "generated_at": "2026-12-03 10:31:22",
    "key_info": ["涨停 83 / 炸板 29"],
    "conclusion": "缩量普涨，只做主线低吸。",
    "A": {"指数": "上证 +0.40% ｜ 深成 +0.55%",
          "成交额": "沪深京 18350 亿（沪深 18183 亿）",
          "涨停/封板率/连板": "涨停 83 ｜ 炸板 29 ｜ 封板率 74.1% ｜ 连板 12 ｜ 最高 6 板"},
    "B": {"梯队形态": "连续", "明细(2板以上)": [
        {"板数": 6, "代码": "002197", "名称": "证通电子", "题材": "算力", "首封": "13:15", "封单(亿)": 0.06}]},
    "C": {"读法": "华为系 4 个概念同时进入前 10——按**主线级别**对待。",
          "概念": {"涨幅Top": [{"名称": "华为昇腾", "涨跌幅%": 6.56}],
                   "跌幅Top": [{"名称": "金属钴", "涨跌幅%": -0.92}]},
          "行业": {"涨幅Top": [{"名称": "彩电", "涨跌幅%": 5.99}], "跌幅Top": []},
          "特色指数": "（未取：无权限）"},
    "D": {"读法": "3 日与 20 日同向。",
          "行业-即时": {"净流入Top": [{"名称": "IT服务", "净额(亿)": 26.46}],
                        "净流出Top": [{"名称": "电池", "净额(亿)": -27.26}]},
          "行业-3日": {"净流入Top": [{"名称": "半导体", "净额(亿)": 239.59}],
                       "净流出Top": []}},
    "E": {"跌停": "1 只", "炸板": "29 只", "读法": "亏钱效应不重。",
          "炸板明细(前10)": [{"代码": "300369", "名称": "绿盟科技", "开板次数": 9}]},
    "F": {"来源": "paper", "持仓": [{"代码": "001326", "股数": 1800, "成本": 56.56,
                                    "现价": 64.3, "涨跌幅%": 2.08, "覆盖": "纸面"}]},
    "G": {"候选": 30, "过期跳过": 0, "换手口径": "em_free", "数据截至": "2026-12-02",
          "观察池": [{"代码": "002579", "名称": "中京电子", "10日涨幅%": 102.26}]},
    "H": "（未取：消息面分级待接入）",
}


def test_html_is_self_contained_and_structured():
    h = RH.render_html(DATA)
    assert h.startswith("<!DOCTYPE html>")
    assert 'class="hero"' in h and 'class="toc"' in h
    for anchor in ("a", "b", "c", "d", "e", "f", "g", "h"):
        assert 'id="%s"' % anchor in h
    assert "<table" in h and "证通电子" in h
    assert "<link" not in h and "src=" not in h          # 无外部资源


def test_html_components():
    h = RH.render_html(DATA)
    assert "上证" in h and "+0.40%" in h                   # 指数卡
    assert "18,350" in h or "18350" in h                  # 成交额卡
    assert "华为昇腾" in h and "cat" in h                  # 概念芯片
    assert "降杠杆" not in h                              # 读法来自数据
    assert "半导体 +239.59亿" in h or "半导体 +239.59" in h  # D 段
    assert "绿盟科技" in h and "开板次数" in h              # E 表
    assert "+13.68%" in h                                  # F 浮动盈亏
    assert "em_free" in h and "中京电子" in h              # G
    assert "未取" in h                                     # H
    assert "<b>主线级别</b>" in h and "**主线级别**" not in h  # 读法粗体转 HTML
    assert "生成 2026-12-03 10:31:22" in h                  # hero 时间胶囊（完整日期）
    assert "生成于 <code>2026-12-03 10:31:22</code>" in h   # 页脚生成时间
    assert 'class="rnow"' in h and "setInterval" in h       # 实时当前时间


def test_timebar_is_prominent():
    h = RH.render_html(DATA)
    assert 'class="timebar"' in h
    assert "数据日" in h and "2026-12-03" in h
    assert "生成于" in h and "生成" in h
    # 时间条必须在第一个 section（A）之前，才叫"显眼"
    assert h.index('class="timebar"') < h.index('id="a"')


def test_daystrip_marks_missing_days_and_shows_mask():
    """没生成过的日期标「待生成」，并带加载遮罩（避免"点了没反应"）。"""
    data = dict(DATA, phase="intra",
                recent_days=["20261203", "20261202", "20261201"],
                recent_ready=["20261203", "20261202"])
    h = RH.render_html(data)
    assert 'class="day need"' in h              # 12-01 未生成
    assert 'data-d="20261201"' in h
    assert "待生成" in h
    assert 'id="genmask"' in h and "正在生成报告" in h


def test_daystrip_no_need_when_ready_unknown():
    """没有 recent_ready 信息时不要乱标「待生成」（CSS 里始终有该文案，故只查 class）。"""
    data = dict(DATA, recent_days=["20261203", "20261202"])
    h = RH.render_html(data)
    assert 'class="day need"' not in h


def test_report_version_meta_and_back_link():
    """版面版本戳（供 /report 缓存自愈）+ 返回主界面入口。"""
    h = RH.render_html(DATA)
    assert ('<meta name="report-version" content="%s">' % RH.REPORT_VERSION) in h
    assert 'class="back" href="/"' in h and "主界面" in h
    # 版本戳必须在 <head> 里（服务端只读文件头 4KB 判断）
    assert h.index('name="report-version"') < 4096


def test_daystrip_renders_recent_days():
    """近 5 个交易日切换条：相对链接 + cached=1 + 当天高亮。"""
    data = dict(DATA, phase="intra",
                recent_days=["20261203", "20261202", "20261201", "20261128", "20261127"])
    h = RH.render_html(data)
    assert "近 5 个交易日" in h
    assert 'href="?phase=intra&date=20261202&cached=1"' in h
    assert 'class="day on"' in h                     # 当天高亮
    assert h.index('class="daybar"') < h.index('id="a"')


def test_no_daystrip_without_recent_days():
    h = RH.render_html(DATA)                          # DATA 里没有 recent_days
    assert "近 5 个交易日" not in h and 'class="daybar"' not in h


def test_daystrip_skips_bad_dates():
    data = dict(DATA, recent_days=["20261203", "", "abc", None])
    h = RH.render_html(data)
    assert "近 1 个交易日" not in h and 'class="daybar"' not in h   # <2 个有效日 → 不渲染


def test_html_skips_missing_sections():
    h = RH.render_html({"date": "20261202", "conclusion": "只有结论"})
    assert 'id="a"' not in h and 'id="h"' not in h
    assert "只有结论" in h


def test_html_escapes_text():
    h = RH.render_html({"date": "20261202", "conclusion": "<script>x</script>"})
    # 数据里的脚本必须被转义；页面自带的脚本（时钟 + 切日遮罩）是固定写死的，不受影响
    assert "<script>x</script>" not in h
    assert "&lt;script&gt;x&lt;/script&gt;" in h
    assert h.count("<script>") == 2


def test_html_has_token_injection_for_day_links():
    """切日链接必须自动带 token（曾因丢 token 报 {"error":"token 无效"}）。"""
    h = RH.render_html(DATA)
    assert "searchParams.set('token'" in h
    assert "daybar a" in h


def test_sec_h_dict_renders_list():
    h = RH.render_html({"date": "20261202",
                        "H": {"统计": "去重 3 条 ｜ S 1 ｜ A 1 ｜ B 0 ｜ C 1",
                              "S 级（政策/监管）": ["09:00 央行降准"],
                              "说明": "规则关键词，不构成投资建议"}})
    assert "规则分级" in h
    assert "S 级（政策/监管）" in h and "央行降准" in h
    assert "<ul" in h


def test_sec_h_string_is_empty_card():
    h = RH.render_html({"date": "20261202", "H": "（未取：无快讯缓存）"})
    assert "未取" in h

