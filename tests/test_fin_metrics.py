# -*- coding: utf-8 -*-
"""C1~C4 解析（新浪财务 / 腾讯估值 / THS 解禁与大事）。"""
import pandas as pd

from src.data.fin_metrics import (parse_sina_fin, parse_tencent_quotes,
                                  parse_ths_events, parse_ths_unlock)

SINA = """
<table><tr><th>报告期</th><th>2026-09-30</th><th>2026-06-30</th></tr>
<tr><td>净资产收益率(%)</td><td>-3.97</td><td>-2.11</td></tr>
<tr><td>净利润增长率(%)</td><td>-820.84</td><td>--</td></tr>
<tr><td>营业收入增长率(%)</td><td>12.35</td><td>8.10</td></tr>
<tr><td>资产负债率(%)</td><td>60.75</td><td>59.02</td></tr>
<tr><td>摊薄每股收益(元)</td><td>-0.1962</td><td>--</td></tr></table>
"""

def _tencent_line(code="002579", name="中京电子", close="17.82",
                  pe="-101.63", circ="103.97", mktcap="117.55", pb="3.97"):
    f = ["0"] * 60
    f[0], f[1], f[2], f[3] = "51", name, code, close
    f[39], f[44], f[45], f[46] = pe, circ, mktcap, pb
    return "v_sz%s=\"%s\";" % (code, "~".join(f))


TENCENT = _tencent_line()


def test_parse_sina_fin_period_and_values():
    d = parse_sina_fin(SINA)
    assert d["period"] == "2026-09-30"          # 取最近报告期，不是上市日
    assert d["roe"] == -3.97
    assert d["profit_yoy"] == -820.84           # 跳过 '--'
    assert d["debt_ratio"] == 60.75
    assert d["eps"] == -0.1962
    assert "gross_margin" not in d              # 该页没有此指标 → 不臆造


def test_parse_sina_fin_ignores_non_quarter_dates():
    html = "<td>上市日期</td><td>2005-04-08</td><td>2026-09-30</td>" + SINA
    assert parse_sina_fin(html)["period"] == "2026-09-30"


def test_parse_tencent_quotes_fields():
    d = parse_tencent_quotes(TENCENT)
    assert "002579" in d
    v = d["002579"]
    assert v["name"] == "中京电子"
    assert v["close"] == 17.82
    assert v["pe_ttm"] == -101.63
    assert v["mktcap_yi"] == 117.55


def test_parse_ths_unlock_sorted_and_units():
    html = """
    <tr><td>2011-05-06</td><td>9735.00万</td></tr>
    <tr><td>2027-04-21</td><td>4231.03万</td></tr>
    <tr><td>合计</td><td>--</td></tr>"""
    rows = parse_ths_unlock(html)
    assert [r["date"] for r in rows] == ["2011-05-06", "2027-04-21"]
    assert rows[1]["shares_wan"] == 4231.03


def test_parse_ths_events_clean_text():
    html = """
    <tr><td>2026-11-26</td><td>发布公告： 更多&gt;&gt; 《股票交易异常波动公告》</td></tr>
    <tr><td>无日期</td><td>噪音</td></tr>"""
    rows = parse_ths_events(html)
    assert len(rows) == 1
    assert "异常波动" in rows[0]["text"] and "&gt;" not in rows[0]["text"]
    assert "更多>>" not in rows[0]["text"]
