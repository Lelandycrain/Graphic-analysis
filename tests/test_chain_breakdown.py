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
    assert position_of("医药生物", "原料药") == "上游"        # h3 覆盖优先
    assert position_of("医药生物", "医药流通") == "下游"


def test_chain_breakdown_groups_and_order():
    """4 只医药（核心）+1 只化工：中游/上游分组；化工进"跨行业"并带理由。"""
    codes = ["000756", "002275", "002900", "300086", "600227"]
    meta = {
        "000756": {"h1": "医药生物", "h3": "原料药"},
        "002275": {"h1": "医药生物", "h3": "中药Ⅲ"},
        "002900": {"h1": "医药生物", "h3": "化学制剂"},
        "300086": {"h1": "医药生物", "h3": "化学制剂"},
        "600227": {"h1": "基础化工", "h3": "氮肥"},
    }
    names = {"600227": "赤天化", "002900": "哈三联"}
    reasons = {"600227": "尿素+煤化工", "002900": "创新药"}
    res = chain_breakdown(codes, meta, names, reasons)
    assert res["mode"] == "chain"
    assert res["order"] == ["上游", "中游", "沾边"]            # 上→中→沾边（outside-core 无主题词）
    assert res["parts"]["上游"]["n"] == 1                     # 原料药
    assert res["parts"]["中游"]["n"] == 3                     # 中药Ⅲ + 制剂×2
    assert res["parts"]["沾边"]["n"] == 1                    # 化工不是医药链
    assert "赤天化" in res["parts"]["沾边"]["stocks"][0]
    assert "尿素" in res["parts"]["沾边"]["stocks"][0]        # 带涨停理由
    assert res["parts"]["中游"]["h3"][0] == ("化学制剂", 2)


def test_label_mode_when_industries_scattered():
    """机器人概念那种「跨 9 个行业」的情况：必须判 label，不得硬套上下游。"""
    codes = ["002548", "002242", "603360", "002164", "002579"]
    meta = {
        "002548": {"h1": "农林牧渔", "h3": "畜禽饲料"},
        "002242": {"h1": "家用电器", "h3": "厨房小家电"},
        "603360": {"h1": "基础化工", "h3": "农药"},
        "002164": {"h1": "机械设备", "h3": "金属制品"},
        "002579": {"h1": "电子", "h3": "印制电路板"},
    }
    res = chain_breakdown(codes, meta, {}, {})
    assert res["mode"] == "label"
    assert "跨行业标签" in res["verdict"]
    assert res["order"] == ["其他"]                     # 全部归"其他"，不标上游/下游
    assert res["parts"]["其他"]["n"] == 5


def test_chain_mode_with_core_industry():
    """医药概念（核心 医药生物 覆盖 92%）：原料药=上游、制剂=中游、流通=下游、化妆品=跨行业。"""
    codes = ["000756", "002275", "600829", "600223"]
    meta = {
        "000756": {"h1": "医药生物", "h3": "原料药"},
        "002275": {"h1": "医药生物", "h3": "中药Ⅲ"},
        "600829": {"h1": "医药生物", "h3": "医药流通"},
        "600223": {"h1": "商贸零售", "h3": "品牌化妆品"},
    }
    res = chain_breakdown(codes, meta, {}, {})
    assert res["mode"] == "chain" and res["cover"] == 0.75
    assert res["order"] == ["上游", "中游", "下游", "沾边"]
    assert res["parts"]["上游"]["n"] == 1               # 原料药
    assert res["parts"]["下游"]["n"] == 1               # 医药流通（h3 覆盖生效）
    assert res["parts"]["沾边"]["n"] == 1               # 化妆品零售，不是医药链


def test_cross_entry_vs_touch():
    """机器人概念：理由含机器人关键词→跨界进入；不含→沾边。"""
    codes = ["603926", "603960", "002164", "002548", "603360"]
    meta = {
        "603926": {"h1": "汽车", "h3": "底盘与发动机系统"},
        "603960": {"h1": "汽车", "h3": "底盘与发动机系统"},
        "002164": {"h1": "机械设备", "h3": "金属制品"},
        "002548": {"h1": "农林牧渔", "h3": "畜禽饲料"},
        "603360": {"h1": "基础化工", "h3": "农药"},
    }
    names = {"002164": "宁波东力", "002548": "金新农", "603360": "百傲化学"}
    reasons = {"002164": "人形机器人+精密减速器", "002548": "生猪养殖+猪饲料",
               "603360": "回购+半导体设备"}
    res = chain_breakdown(codes, meta, names, reasons, theme="机器人概念")
    assert res["mode"] == "label"
    assert "跨界进入" in res["order"] and "其他" in res["order"]
    cross = " ".join(res["parts"]["跨界进入"]["stocks"])
    touch = " ".join(res["parts"]["其他"]["stocks"])
    assert "宁波东力" in cross                     # 理由含"人形机器人"
    assert "金新农" in touch and "百傲化学" in touch  # 理由与机器人无关 → 沾边（label 下归其他）


def test_keywords_from_theme_alias():
    from src.factors.chain_breakdown import theme_keywords

    assert "机器人" in theme_keywords("机器人概念")
    assert "流感" in theme_keywords("流感")
    assert theme_keywords("某个自定义概念") == ["某个自定义"]
    codes = ["000756", "301211"]
    meta = {"000756": {"h1": "医药生物", "h3": "原料药"},
            "301211": {"h1": "医药生物", "h3": "原料药"}}
    names = {"000756": "新华制药", "301211": "亨迪药业"}
    reasons = {"000756": "流感+解热镇痛", "301211": "流感+布洛芬"}
    res = chain_breakdown(codes, meta, names, reasons)
    stocks = res["parts"]["上游"]["stocks"]
    assert len(stocks) == 2                              # 全列，不只 top3
    assert all("（" in st for st in stocks)              # 带涨停理由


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
