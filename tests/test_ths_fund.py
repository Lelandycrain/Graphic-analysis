# -*- coding: utf-8 -*-
"""同花顺资金面解析（无需登录的服务端表格）。"""
from src.factors.ths_fund import (fetch_fund_flow, fund_url, parse_fund_table,
                                  parse_longhu, parse_period_fund, parse_stock_fund)

FUND_HTML = """
<table class="m-table"><thead><tr><th>序号</th><th>行业</th><th>行业指数</th><th>涨跌幅</th>
<th>流入资金(亿)</th><th>流出资金(亿)</th><th>净额(亿)</th><th>公司家数</th><th>领涨股</th>
<th>涨跌幅</th><th>当前价(元)</th></tr></thead><tbody>
<tr><td>1</td><td>青蒿素</td><td>1812.83</td><td>1.42%</td><td>9.82</td><td>8.15</td>
<td>1.67</td><td>11</td><td>德龙汇能</td><td>10.02%</td><td>6.14</td></tr>
<tr><td>2</td><td>仿制药一致性评价</td><td>1369.69</td><td>0.72%</td><td>77.85</td>
<td>78.69</td><td>-0.85</td><td>145</td><td>康芝药业</td><td>20.00%</td><td>9.30</td></tr>
</tbody></table>
"""

LONGHU_HTML = """
<table class="m-table"><thead><tr><th></th><th>代码</th><th>名称</th><th>现价</th>
<th>涨跌幅</th><th>成交金额</th><th>净买入额</th></tr></thead><tbody>
<tr><td></td><td>000530</td><td>冰山冷热</td><td>14.70</td><td>9.54%</td><td>8.89亿</td>
<td>-7300.48万</td></tr>
<tr><td></td><td>002242</td><td>九阳股份</td><td>21.11</td><td>10.01%</td><td>18.02亿</td>
<td>3.72亿</td></tr>
</tbody></table>
"""


def test_parse_fund_table():
    rows = parse_fund_table(FUND_HTML)
    assert len(rows) == 2
    a = rows[0]
    assert a["name"] == "青蒿素" and a["pct"] == 1.42
    assert a["inflow"] == 9.82 and a["outflow"] == 8.15 and a["net"] == 1.67
    assert a["n_company"] == 11 and a["leader"] == "德龙汇能"
    assert rows[1]["net"] == -0.85


def test_parse_longhu_units_and_sort():
    rows = parse_longhu(LONGHU_HTML)
    assert len(rows) == 2
    top = rows[0]                                   # 按净买入降序
    assert top["code"] == "002242" and top["name"] == "九阳股份"
    assert top["pct"] == 10.01 and top["amount"] == 18.02 and top["net_buy"] == 3.72
    sell = rows[1]
    assert sell["net_buy"] == -0.730048             # 万 → 亿
    assert sell["amount"] == 8.89


def test_parse_fund_ignores_other_tables():
    html = "<table><tr><td>1</td><td>x</td></tr></table>" + FUND_HTML
    assert len(parse_fund_table(html)) == 2


def test_parse_longhu_empty():
    assert parse_longhu("") == []


STOCK_HTML = """
<table class="m-table"><thead><tr><th>序号</th><th>股票代码</th><th>股票简称</th>
<th>最新价</th><th>涨跌幅</th><th>换手率</th><th>流入资金(元)</th><th>流出资金(元)</th>
<th>净额(元)</th><th>成交额(元)</th><th>大单流入(元)</th></tr></thead><tbody>
<tr><td>1</td><td>688845</td><td>傲拓科技</td><td>75.66</td><td>316.17%</td><td>75.44%</td>
<td>8.38亿</td><td>7.67亿</td><td>7037.64万</td><td>16.05亿</td><td>3.32亿</td></tr>
<tr><td>2</td><td>300366</td><td>创意信息</td><td>7.19</td><td>20.03%</td><td>20.86%</td>
<td>2.14亿</td><td>5.24亿</td><td>-3.10亿</td><td>7.39亿</td><td>1.44亿</td></tr>
</tbody></table>
"""

PERIOD_HTML = """
<table class="m-table"><thead><tr><th>序号</th><th>股票代码</th><th>股票简称</th>
<th>最新价</th><th>阶段涨跌幅</th><th>连续换手率</th><th>资金流入净额(元)</th></tr></thead><tbody>
<tr><td>1</td><td>688845</td><td>傲拓科技</td><td>75.66</td><td>316.17%</td><td>75.44%</td><td>7037.64万</td></tr>
<tr><td>2</td><td>688489</td><td>三未信安</td><td>34.59</td><td>53.94%</td><td>29.46%</td><td>-1.57亿</td></tr>
</tbody></table>
"""


def test_parse_stock_fund_columns_and_units():
    rows = parse_stock_fund(STOCK_HTML)
    assert len(rows) == 2
    a = rows[0]
    assert a["code"] == "688845" and a["name"] == "傲拓科技"
    assert a["pct"] == 316.17 and a["turnover"] == 75.44
    assert a["inflow"] == 8.38 and a["outflow"] == 7.67
    assert abs(a["net"] - 0.703764) < 1e-9          # 万 → 亿
    assert a["amount"] == 16.05
    assert rows[1]["net"] == -3.10


def test_parse_period_fund_has_no_in_out_split():
    rows = parse_period_fund(PERIOD_HTML)
    assert len(rows) == 2
    assert rows[0]["code"] == "688845"
    assert rows[0]["pct"] == 316.17 and rows[0]["cum_turnover"] == 75.44
    assert abs(rows[0]["net"] - 0.703764) < 1e-9
    assert "inflow" not in rows[0]


SECTOR_PERIOD_HTML = """
<table class="m-table"><thead><tr><th>序号</th><th>行业</th><th>公司家数</th><th>行业指数</th>
<th>阶段涨跌幅</th><th>流入资金(亿)</th><th>流出资金(亿)</th><th>净额(亿)</th></tr></thead><tbody>
<tr><td>1</td><td>IT服务</td><td>84</td><td>1447.85</td><td>-1.04%</td><td>168.97</td>
<td>145.03</td><td>23.61</td></tr>
<tr><td>2</td><td>白酒</td><td>20</td><td>22120.10</td><td>0.84%</td><td>220.15</td>
<td>239.30</td><td>-19.15</td></tr>
</tbody></table>
"""


def test_parse_period_fund_sector_table_uses_name():
    """行业/概念 N 日档是 8 列表（无代码、无连续换手率）→ 按名称识别。"""
    rows = parse_period_fund(SECTOR_PERIOD_HTML)
    assert len(rows) == 2
    assert rows[0]["name"] == "IT服务" and rows[0]["code"] == ""
    assert rows[0]["pct"] == -1.04 and rows[0]["net"] == 23.61
    assert rows[1]["net"] == -19.15


def test_fund_url_instant_vs_period():
    assert fund_url("stock", 0) == \
        "https://data.10jqka.com.cn/funds/ggzjl/field/je/order/desc/page/1/"
    assert fund_url("stock", 5, order="asc", page=2) == \
        "https://data.10jqka.com.cn/funds/ggzjl/board/5/field/je/order/asc/page/2/"
    assert fund_url("concept", 3).endswith("/funds/gnzjl/board/3/field/je/order/desc/page/1/")


def test_fetch_fund_flow_dispatch(monkeypatch):
    """kind/period 决定 URL 与解析器（不联网）。"""
    seen = []

    class R:
        def __init__(self, text):
            self.text, self.encoding = text, "gbk"

    def fake_get(url, **kw):
        seen.append(url)
        return R(STOCK_HTML if "ggzjl" in url and "board" not in url else PERIOD_HTML)

    monkeypatch.setattr("src.factors.ths_fund.requests.get", fake_get)
    rows = fetch_fund_flow("stock", pages=1)
    assert rows[0]["code"] == "688845" and "board" not in seen[0]
    seen.clear()
    rows2 = fetch_fund_flow("stock", pages=1, period=3)
    assert "board/3" in seen[0] and "cum_turnover" in rows2[0]

