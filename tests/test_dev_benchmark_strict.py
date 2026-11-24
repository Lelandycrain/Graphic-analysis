# -*- coding: utf-8 -*-
"""偏离值基准指数：必须"按板块严格取"，取不到就是空（禁止替代）。"""
from src.utils import get_benchmark_index


def test_board_benchmark_mapping():
    assert get_benchmark_index("600000") == "000002"      # 沪主板
    assert get_benchmark_index("000001") == "399107"      # 深主板
    assert get_benchmark_index("300750") == "399102"      # 创业板
    assert get_benchmark_index("688001") == "000688"      # 科创板
    assert get_benchmark_index("830799") == "899050"      # 北交所
    assert get_benchmark_index("920001") == "899050"      # 北交所（92 段）


def test_unknown_board_returns_empty_not_proxy():
    """未识别板块必须返回空 —— 不允许回退到上证/深证等其它指数。"""
    assert get_benchmark_index("999999") == ""
    assert get_benchmark_index("") == ""


def test_price_limit_by_board_consistency():
    """基准指数与涨跌停幅度必须同一板块口径（防止两处映射漂移）。"""
    from src.factors.status import get_limit_pct

    assert get_benchmark_index("300001") == "399102" and abs(get_limit_pct("300001") - 0.20) < 1e-9
    assert get_benchmark_index("688001") == "000688" and abs(get_limit_pct("688001") - 0.20) < 1e-9
    assert get_benchmark_index("830799") == "899050" and abs(get_limit_pct("830799") - 0.30) < 1e-9
