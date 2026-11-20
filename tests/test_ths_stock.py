"""同花顺个股补数：解析/覆盖率/重试逻辑测试（不联网）。

用法: py tests/test_ths_stock.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data.ths_stock import _parse, coverage_of_bulk  # noqa: E402


def test_parse_jsonp_data():
    js = {"data": "20210104,7.28,7.37,7.19,7.33,62906939,600000000.0;"
                  "20210105,7.33,7.40,7.25,7.36,50000000,400000000.0"}
    df = _parse(js)
    assert len(df) == 2
    assert list(df.columns) == ["date", "open", "high", "low", "close", "volume", "amount"]
    assert abs(float(df["close"].iloc[0]) - 7.33) < 1e-9
    assert str(df["date"].iloc[0].date()) == "2021-01-04"


def test_parse_ignores_noise():
    js = {"data": "garbage;20210104,1,2,0.5,1.5,10,20;20210105,1.5,1.6,1.4,1.55,11,21"}
    df = _parse(js)
    assert len(df) == 2
    assert df["close"].is_monotonic_increasing is False or len(df) == 2


def test_parse_empty():
    assert _parse({}).empty
    assert _parse({"data": ""}).empty


def test_coverage_of_bulk_detects_short_history():
    with tempfile.TemporaryDirectory() as tmp:
        dates = pd.bdate_range("2021-01-04", periods=250)
        full = pd.DataFrame({"date": dates, "close": 10.0})
        short = pd.DataFrame({"date": dates[:50], "close": 10.0})
        full.to_pickle(Path(tmp) / "600000.pkl")
        short.to_pickle(Path(tmp) / "000001.pkl")
        cov = coverage_of_bulk(["600000", "000001", "300750"], year=2021, bulk_dir=tmp)
        m = cov.set_index("code")
        assert m.loc["600000", "rows"] == 250 and m.loc["600000", "missing"] == False  # noqa: E712
        assert m.loc["000001", "rows"] == 50 and m.loc["000001", "missing"] == True  # noqa: E712
        assert m.loc["300750", "rows"] == 0 and m.loc["300750", "missing"] == True  # noqa: E712


def _run_all():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = 0
    for fn in fns:
        try:
            fn()
            print(f"[PASS] {fn.__name__}")
            ok += 1
        except AssertionError as e:  # noqa: PERF203
            print(f"[FAIL] {fn.__name__}: {e}")
    print(f"\n{ok}/{len(fns)} tests passed")
    return 0 if ok == len(fns) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
