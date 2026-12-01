"""baostock 补数脚本的 schema 映射测试（保证与回测口径一致）。

用法: py tests/test_bs_schema.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.download_hist_2019_2023 import rows_to_frame, to_bs_code  # noqa: E402

ROW = ["2019-01-02", "sh.600000", "6.90", "7.05", "6.85", "6.95", "6.90",
       "1000000", "6900000", "1.5", "0.72", "0"]
ROW2 = ["2019-01-03", "sh.600000", "6.95", "7.00", "6.80", "7.00", "6.95",
        "1200000", "8400000", "1.8", "", "0"]      # pctChg 缺失 -> 用收盘价补
ROW_SUSPEND = ["2019-01-04", "sh.600000", "0", "0", "0", "0", "7.00",
               "0", "0", "0", "", "1"]              # 停牌（close=0）应被剔除


def test_to_bs_code():
    assert to_bs_code("600000") == "sh.600000"
    assert to_bs_code("688981") == "sh.688981"
    assert to_bs_code("000001") == "sz.000001"
    assert to_bs_code("300750") == "sz.300750"
    assert to_bs_code("830799") == "bj.830799"
    assert to_bs_code("920001") == "bj.920001"


def test_rows_to_frame_schema():
    df = rows_to_frame([ROW, ROW2])
    assert list(df.columns) == ["date", "open", "high", "low", "close",
                                "volume", "amount", "pct_chg", "turnover"]
    assert len(df) == 2
    assert str(df["date"].dtype).startswith("datetime64")
    # turn 百分比 -> 小数
    assert abs(df["turnover"].iloc[0] - 0.015) < 1e-12
    assert abs(df["pct_chg"].iloc[0] - 0.72) < 1e-9
    # pctChg 缺失时用收盘价推算（6.95 -> 7.00 = +0.72%）
    assert abs(df["pct_chg"].iloc[1] - (7.00 / 6.95 - 1) * 100) < 1e-6


def test_rows_to_frame_filters_suspension_and_empty():
    df = rows_to_frame([ROW, ROW_SUSPEND])
    assert len(df) == 1                       # 停牌（close=0）被剔除
    assert rows_to_frame([]).empty
    assert rows_to_frame([ROW_SUSPEND]).empty


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
