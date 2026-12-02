# -*- coding: utf-8 -*-
"""G 观察池数据装配（本地日线 → watchlist 输入）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors import watchlist_scan as WS  # noqa: E402


def _bars(n=300, jump=False):
    """jump=True：前段横盘、最后 11 根连涨 2%/日（10 日涨幅 ≈ 21.9%，均线仍多头）。"""
    if jump:
        close = [10.0] * (n - 11) + [10.0 * (1.02 ** k) for k in range(1, 12)]
    else:
        close = [10.0 + 0.02 * i for i in range(n)]
    return pd.DataFrame({
        "date": pd.bdate_range("2025-01-01", periods=n),
        "open": close, "high": [c * 1.01 for c in close],
        "low": [c * 0.99 for c in close], "close": close,
        "volume": [1e6] * n, "amount": [1e8] * n,
    })


def _pools(code="600001", days=2):
    return {"202601%02d" % (i + 1): {"zt": [code] if i < days else [], "zb": []}
            for i in range(30)}


def test_row_from_bars_rejects_short_series():
    assert WS.row_from_bars("600001", _bars(n=10)) is None
    assert WS.row_from_bars("600001", None) is None


def test_row_from_bars_fields():
    r = WS.row_from_bars("600001", _bars(), name="测试")
    assert r["code"] == "600001" and r["name"] == "测试"
    assert r["listed_days"] == 300
    assert r["ma_bullish"] is True            # 单调上涨 → 严格多头
    assert r["pct10"] > 0
    assert len(r["amounts"]) == 30 and len(r["closes"]) == 30


def test_assemble_includes_when_all_conditions_met():
    # 换手：amount/(close*shares)；shares=2e7 → 约 33%（>=20%）
    out = WS.assemble({"600001": _bars(jump=True)}, names={"600001": "测试"},
                      shares={"600001": 2e7}, pools=_pools(),
                      hot_codes=["600001"], st_codes=set(), top=10)
    assert [r["code"] for r in out] == ["600001"]


def test_assemble_excludes_without_free_shares():
    """没有自由流通股本 → 换手天数=0 → 不进池（不猜）。"""
    out = WS.assemble({"600001": _bars()}, shares={"600001": None}, pools=_pools(),
                      hot_codes=["600001"], top=10)
    assert out == []


def test_is_fresh_guard():
    df = _bars()
    assert WS.is_fresh(df) is True                       # 不传 as_of 不校验
    assert WS.is_fresh(df, "20261202") is False          # 数据止于 2026-03，过期
    last = df["date"].max().strftime("%Y%m%d")
    assert WS.is_fresh(df, last) is True


def test_row_from_bars_rejects_stale_and_truncates():
    df = _bars()
    assert WS.row_from_bars("600001", df, as_of="20261202") is None      # 落后 >3 天 → 不出
    last = df["date"].max().strftime("%Y%m%d")
    r = WS.row_from_bars("600001", df, as_of=last)
    assert r["as_of"] == "%s-%s-%s" % (last[:4], last[4:6], last[6:8])
    mid = df["date"].iloc[-6].strftime("%Y%m%d")                        # 截断后仍 >=11 根
    r2 = WS.row_from_bars("600001", df, as_of=mid)
    assert r2["as_of"] == "%s-%s-%s" % (mid[:4], mid[4:6], mid[6:8])


def test_assemble_excludes_when_not_hot():
    out = WS.assemble({"600001": _bars()}, shares={"600001": 2e7}, pools=_pools(),
                      hot_codes=["600002"], top=10)
    assert out == []
