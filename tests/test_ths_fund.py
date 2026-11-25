# -*- coding: utf-8 -*-
"""同花顺资金面解析（无需登录的服务端表格）。"""
from src.factors.ths_fund import parse_fund_table, parse_longhu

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
