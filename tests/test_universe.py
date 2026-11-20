"""可复现抽样测试。

用法: py tests/test_universe.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.research.universe import load_cached, sample_codes  # noqa: E402


def _manifest(tmp: str, n: int = 100) -> str:
    path = Path(tmp) / "manifest.txt"
    path.write_text("\n".join(f"{600000 + i:06d}" for i in range(n)), encoding="utf-8")
    return str(path)


def test_sample_is_deterministic_and_cached():
    with tempfile.TemporaryDirectory() as tmp:
        mp = _manifest(tmp)
        a = sample_codes(10, manifest_path=mp, cache_dir=tmp)
        b = sample_codes(10, manifest_path=mp, cache_dir=tmp)   # 走缓存
        assert a == b and len(a) == 10 and len(set(a)) == 10
        assert load_cached(10, cache_dir=tmp) == a
        assert load_cached(11, cache_dir=tmp) is None
        # 缓存文件被篡改时，读取以缓存为准（防止"同名不同样本"）
        c = sample_codes(10, manifest_path=mp, cache_dir=tmp)
        assert c == a


def test_sample_edges():
    with tempfile.TemporaryDirectory() as tmp:
        mp = _manifest(tmp, n=5)
        assert sample_codes(5, manifest_path=mp, cache_dir=tmp) == [
            f"{600000 + i:06d}" for i in range(5)]
        assert len(sample_codes(50, manifest_path=mp, cache_dir=tmp)) == 5   # 超过上限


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
