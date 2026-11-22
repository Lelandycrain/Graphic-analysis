"""X6 可成交性测试（**不联网**）。

用法: py tests/test_tradability.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.tradability import (  # noqa: E402
    LIMIT_DOWN_3D,
    MEASURED_GAP_MEAN,
    YIZI_RATIO,
    assess_tradability,
    capacity,
    format_tradability_line,
    is_fillable,
    max_entry_premium,
)

_CFG = {"tradability": {"cost": 0.00102, "participation": 0.01}}


def test_measured_constants():
    """常量必须与实测一致（改了要同步文档）。"""
    assert abs(MEASURED_GAP_MEAN - 0.0269) < 1e-9
    assert abs(YIZI_RATIO - 0.069) < 1e-9
    assert abs(LIMIT_DOWN_3D - 0.141) < 1e-9


def test_max_entry_premium():
    # 打板：毛 2.37% − 成本 0.102% = 2.268%
    assert abs(max_entry_premium(0.0237, 0.00102) - 0.02268) < 1e-4   # 函数保留 4 位小数
    # 毛小于成本 -> 0（没有可接受溢价）
    assert max_entry_premium(0.0005, 0.00102) == 0.0


def test_fillable_vs_measured_gap():
    cap = max_entry_premium(0.0237, 0.00102)
    # 中位跳空 +1.95% < 2.27% -> 可成交
    assert is_fillable(0.0195, cap)["fillable"] is True
    # 平均跳空 +2.69% > 2.27% -> 不可成交
    assert is_fillable(MEASURED_GAP_MEAN, cap)["fillable"] is False


def test_capacity():
    c = capacity(3_000_000, 300_000_000, 0.01)      # 300 万 vs 3 亿×1%
    assert c["max_value"] == 3_000_000 and c["ok"] is True
    c2 = capacity(10_000_000, 300_000_000, 0.01)
    assert c2["ok"] is False and "超出容量" in c2["text"]
    assert capacity(1, 0)["max_value"] == 0.0


def test_assess_and_live_flag():
    # 平均高开 -> 不可做
    bad = assess_tradability(0.0237, MEASURED_GAP_MEAN, config=_CFG)
    assert bad["live"] is False and bad["fillable"] is False
    # 中位跳空 -> 可做
    good = assess_tradability(0.0237, 0.0195, config=_CFG)
    assert good["live"] is True and good["fillable"] is True
    # 毛期望低于成本 -> 无论如何不可做
    neg = assess_tradability(0.0005, 0.0, config=_CFG)
    assert neg["live"] is False


def test_format_line():
    r = assess_tradability(0.0237, 0.0195, config=_CFG)
    line = format_tradability_line(r)
    assert "X6" in line and "可成交" in line
    assert "不可成交" in format_tradability_line(assess_tradability(0.0237, 0.03, config=_CFG))
    assert format_tradability_line({}) == "X6: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
