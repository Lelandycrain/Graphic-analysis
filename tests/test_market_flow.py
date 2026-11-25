# -*- coding: utf-8 -*-
"""M6 外围 / I6 ETF 解析（腾讯行情）。"""
from src.data.market_flow import format_etf_line, format_overseas_line, parse_quotes


def _qq(head, name, code, close, pct, amt, t="20261125161445"):
    f = ["0"] * 45
    f[1], f[2], f[3], f[30], f[32], f[37] = name, code, close, t, pct, amt
    return 'v_%s="%s";' % (head, "~".join(f))


OV_TEXT = (_qq("usDJI", "道琼斯", ".DJI", "49169.71", "-1.70", "3389288308486")
           + _qq("hkHSI", "恒生指数", "HSI", "21966.010", "-1.14", "22997632"))
ETF_TEXT = (_qq("sh510300", "沪深300ETF华泰柏瑞", "510300", "3.970", "-1.56", "791178")
            + _qq("sh588000", "科创50ETF华夏", "588000", "1.254", "-4.93", "987846")
            + _qq("sh512880", "证券ETF", "512880", "1.100", "0.55", "500000"))


def test_parse_overseas_units():
    d = parse_quotes(OV_TEXT, amount_unit="yuan")
    assert d["usDJI"]["pct"] == -1.70
    assert d["usDJI"]["name"] == "道琼斯"
    assert abs(d["usDJI"]["amount_yi"] - 3389288308486 / 1e8) < 1e-6    # 元 → 亿
    assert d["hkHSI"]["pct"] == -1.14


def test_parse_etf_units():
    d = parse_quotes(ETF_TEXT, amount_unit="wan")
    assert d["sh510300"]["pct"] == -1.56
    assert abs(d["sh510300"]["amount_yi"] - 79.1178) < 1e-6            # 万元 → 亿
    assert d["sh588000"]["pct"] == -4.93


def test_format_etf_line_wide_vs_industry():
    d = parse_quotes(ETF_TEXT, amount_unit="wan")
    line = format_etf_line(d)
    assert "宽基均值" in line and "行业均值" in line
    strong = line.split("｜弱")[0]
    weak = line.split("｜弱")[1]
    assert "证券ETF" in strong          # +0.55% 最强
    assert "科创50ETF" in weak          # -4.93% 最弱


def test_format_overseas_line_has_time_warning():
    d = parse_quotes(OV_TEXT, amount_unit="yuan")
    line = format_overseas_line(d)
    assert "道琼斯" in line and "次一交易日" in line


def test_parse_quotes_empty():
    assert parse_quotes("", "wan") == {}
