"""X0 元因素测试（**不联网**）。

用法: py tests/test_meta_check.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.research.meta_check import (  # noqa: E402
    audit_period,
    bh_fdr,
    bonferroni,
    confidence_stars,
    format_meta_line,
)


def test_bonferroni():
    r = bonferroni(0.002, 25)
    assert abs(r["threshold"] - 0.002) < 1e-9
    assert r["pass"] is False            # 严格小于才通过
    assert bonferroni(0.001, 25)["pass"] is True
    assert bonferroni(0.04, 1)["pass"] is True      # m=1 时就是 0.05


def test_bh_fdr():
    # 一组 10 个 p：前 3 个很小，其余很大
    ps = [0.001, 0.002, 0.003, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
    res = bh_fdr(ps, 0.05)
    assert len(res) == 10
    passed = [r for r in res if r["pass"]]
    assert len(passed) >= 3               # 至少前三个存活
    # 单调性：rank 越小临界值越小
    assert res[0]["crit"] < res[1]["crit"]
    assert bh_fdr([], 0.05) == []


def test_confidence_stars():
    assert confidence_stars(None)["stars"] == "☆"
    assert confidence_stars(0.002, oos_same_sign=True,
                            passed_bonf=True)["stars"] == "★★★"
    assert confidence_stars(0.004)["stars"] == "★★"
    assert confidence_stars(0.03)["stars"] == "★"
    assert confidence_stars(0.20)["stars"] == "☆"


def test_audit_period():
    files = ["600000.pkl", "000001_20190101_20231231.pkl",
             "300750_20190101_20231231.pkl", "600519.pkl"]
    c = audit_period(files)
    assert c["无后缀"] == 2
    assert c["20190101_20231231"] == 2


def test_format_line():
    assert "X0" in format_meta_line({"stars": "★★", "p": 0.004, "threshold": 0.002})
    assert format_meta_line({}) == "X0: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
