"""信号合成（combiner）测试：等权 / IC 加权 / 缺样本退化 / 排序取前 N。

用法: py tests/test_signal_combiner.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.signal.combiner import (  # noqa: E402
    Signal, combine, ic_weights, rank_rows, to_signals, zscore,
)


def test_zscore_basic():
    z = zscore({"a": 1.0, "b": 2.0, "c": 3.0})
    assert abs(z["b"]) < 1e-9 and abs(z["a"] + z["c"]) < 1e-9
    assert zscore({"a": 5.0, "b": 5.0}) == {"a": 0.0, "b": 0.0}   # 零方差 → 只减均值
    assert zscore({}) == {}


def test_ic_weights_positive_and_auto():
    w = ic_weights({"A1": (0.08, 300), "A2": (-0.04, 300), "A3": (0.02, 10)})
    assert abs(w["A1"] - 0.08 / 0.12) < 1e-6           # auto：带符号
    assert abs(w["A2"] + 0.04 / 0.12) < 1e-6
    assert w["A3"] == 0.0                              # 样本不足 → 0
    wp = ic_weights({"A1": (0.08, 300), "A2": (-0.04, 300)}, sign="positive")
    assert abs(wp["A2"] - 0.04 / 0.12) < 1e-6          # 方向已知：取绝对值


def test_ic_weights_fallback_equal():
    w = ic_weights({"A1": (0.0, 300), "A2": (0.0, 300)})
    assert abs(w["A1"] - 0.5) < 1e-9 and abs(w["A2"] - 0.5) < 1e-9


def test_combine_equal_and_missing():
    s = {"A1": {"600000": 1.0, "000001": 3.0},
         "A2": {"600000": 3.0}}                 # 000001 缺 A2
    out = combine(s)
    # 标准化后 A1: 600000=-1, 000001=+1；A2 只有一只 → 只减均值 → 0
    assert abs(out["600000"] - (-0.5)) < 1e-6
    assert abs(out["000001"] - 1.0) < 1e-6     # 分母只算非缺失权重


def test_combine_weighted():
    s = {"A1": {"x": 1.0, "y": 2.0}, "A2": {"x": 2.0, "y": 1.0}}
    out = combine(s, weights={"A1": 1.0, "A2": 0.0})
    assert out["y"] > out["x"]                 # 只由 A1 决定


def test_to_signals_and_rank():
    sigs = to_signals({"600000": 0.9, "000001": 0.1, "300750": 0.5}, "2026-11-24", top_n=2)
    assert [s.code for s in sigs] == ["600000", "300750"]
    assert isinstance(sigs[0], Signal) and sigs[0].as_row()["action"] == "buy"
    rows = rank_rows({"600000": 0.9, "000001": 0.1}, "2026-11-24")
    assert rows[0]["rank"] == 1 and rows[0]["code"] == "600000"


def test_to_signals_min_score_and_ascending():
    sigs = to_signals({"600000": 0.1, "000001": 0.9}, "2026-11-24", top_n=5, min_score=0.5)
    assert len(sigs) == 1 and sigs[0].code == "000001"
    asc = to_signals({"600000": 0.1, "000001": 0.9}, "2026-11-24", ascending=True)
    assert asc[0].code == "600000"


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
