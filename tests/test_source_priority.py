# -*- coding: utf-8 -*-
"""§0.5 ⑦-1 数据源台账（v6.84）：record / violations / format_ledger。"""
import pytest

from src.data import source_priority as SP


@pytest.fixture(autouse=True)
def _clean():
    SP.clear()
    yield
    SP.clear()


def test_preferred_is_clean():
    SP.record("涨停池", "ths")
    assert SP.violations() == []
    assert any("涨停池=同花顺" in x for x in SP.format_ledger())


def test_downgrade_without_reason_is_violation():
    SP.record("炸板家数", "em")           # 允许降级，但 need_reason=True
    v = SP.violations()
    assert len(v) == 1 and v[0]["field"] == "炸板家数"
    assert any("✗" in x for x in SP.format_ledger())


def test_downgrade_with_reason_is_ok():
    SP.record("北证成交额", "em", "THS zs_899050 404")
    assert SP.violations() == []
    txt = "\n".join(SP.format_ledger())
    assert "降级（已注明理由）" in txt and "北证成交额" in txt


def test_forbidden_source_is_violation():
    SP.record("行业概念地域", "em")       # allow 只有 ths
    assert len(SP.violations()) == 1


def test_unknown_field_raises():
    with pytest.raises(KeyError):
        SP.record("没登记过的字段", "ths")


def test_hist_pool_field_registered():
    """历史复盘用到的字段必须已登记（否则 record 会抛 KeyError）。"""
    for f in ("涨停池", "炸板家数", "跌停家数", "历史成交额", "北证成交额",
              "基准指数日线", "个股日线"):
        assert f in SP.FIELDS, f
