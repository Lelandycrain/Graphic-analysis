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


def test_ths_preferred_fields():
    """v6.85：这几个字段的首选必须是同花顺（实测 THS 可取）。"""
    for f in ("指数快照", "当日成交额", "历史成交额", "C1财务", "炸板家数", "跌停家数",
              "涨停池", "行业概念地域"):
        assert SP.FIELDS[f]["prefer"][0] == "ths", f


def test_ths_market_mapping():
    """THS 指数代码映射（深成指/北证50 明确不在此表 —— THS 无端点）。"""
    from src.data import ths_market as M

    assert M.THS_CODES["上证"] == "1A0001"
    assert M.THS_CODES["创业板"] == "399006"
    assert M.THS_CODES["深证综指"] == "399106"
    assert "深成" not in M.THS_CODES and "399001" not in M.THS_CODES.values()


def test_ths_fin_parser(monkeypatch):
    """THS 财务 JSON（双重编码）解析出与新浪同键。"""
    import json as _json

    from src.data import fin_metrics as F

    payload = {
        "flashData": _json.dumps({
            "title": ["科目\\时间", ["净利润同比增长率", "", 0, False, True],
                      ["营业总收入同比增长率", "", 0, False, True],
                      ["销售毛利率", "%", 0, False, True],
                      ["资产负债率", "%", 0, False, True],
                      ["基本每股收益", "元", 0, False, True]],
            "report": [["2026-09-30", "2026-06-30"], ["-558.47", "-500.0"],
                       ["1.83", "2.0"], ["12.38", "11.0"], ["60.75", "58.0"],
                       ["-0.19", "-0.15"]],
        })
    }

    class _R:
        def json(self):
            return payload

    monkeypatch.setattr(F.requests, "get", lambda *a, **k: _R())
    out = F.fetch_ths_fin("002579", 2026)
    assert out["period"] == "2026-09-30"
    assert out["profit_yoy"] == -558.47
    assert out["revenue_yoy"] == 1.83
    assert out["gross_margin"] == 12.38
    assert out["debt_ratio"] == 60.75
    assert out["eps"] == -0.19
