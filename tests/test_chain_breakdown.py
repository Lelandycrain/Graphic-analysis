# -*- coding: utf-8 -*-
"""通用产业链拆解（行业 → 链位）+ 资金流排序解析。"""
import io

from src.factors.chain_breakdown import chain_breakdown, format_chain_breakdown, position_of
from src.factors.ths_fund import parse_fund_table

META = {
    "600227": {"h1": "基础化工", "h2": "农化制品", "h3": "氮肥"},
    "002900": {"h1": "医药生物", "h2": "化学制药", "h3": "化学制剂"},
    "600223": {"h1": "商贸零售", "h2": "化妆品", "h3": "品牌化妆品"},
}
NAMES = {"600227": "赤天化", "002900": "哈三联", "600223": "福瑞达"}
REASONS = {"600227": "尿素+化肥", "002900": "创新药", "600223": "零售+化妆品"}


def test_position_of_mapping():
    assert position_of("医药生物") == "中游"
    assert position_of("有色金属") == "上游"
    assert position_of("商贸零售") == "下游"
    assert position_of("未知行业") == "其他"


def test_chain_breakdown_groups_and_order():
    res = chain_breakdown(["600227", "002900", "600223"], META, NAMES, REASONS)
    assert res["order"] == ["上游", "中游", "下游"]          # 严格按上→中→下游
    assert res["total"] == 3
    assert res["parts"]["上游"]["n"] == 1
    assert res["parts"]["中游"]["h3"][0] == ("化学制剂", 1)
    assert "赤天化" in res["parts"]["上游"]["reps"][0]
    assert "尿素" in res["parts"]["上游"]["reps"][0]        # 带催化词
    line = format_chain_breakdown(res)
    assert "上游 1" in line and "中游 1" in line and "下游 1" in line


def test_chain_breakdown_missing_meta():
    res = chain_breakdown(["999999"], {}, {}, {})
    assert res["order"] == ["其他"] and res["parts"]["其他"]["n"] == 1


def test_fund_table_sort_hint_documented():
    """资金流必须能按净额排序：解析结果 net 应为数值且可比较。"""
    html = """
    <table><tr><th>净额(亿)</th></tr>
    <tr><td>1</td><td>高股息精选</td><td>1</td><td>-1.12%</td><td>1</td><td>1</td>
    <td>48.06</td><td>285</td><td>桂林三金</td><td>1%</td><td>1</td></tr>
    <tr><td>2</td><td>融资融券</td><td>1</td><td>-2.00%</td><td>1</td><td>1</td>
    <td>-401.02</td><td>300</td><td>某股</td><td>1%</td><td>1</td></tr>
    </table>"""
    rows = parse_fund_table(html)
    nets = sorted((r["net"] for r in rows), reverse=True)
    assert nets[0] == 48.06 and nets[-1] == -401.02
