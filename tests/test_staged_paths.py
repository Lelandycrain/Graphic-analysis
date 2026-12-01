"""提交路径检查（scripts/check_staged_paths.py）测试：临时/运行态文件必须被拦。

用法: py tests/test_staged_paths.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.check_staged_paths import check  # noqa: E402


def test_rejects_root_underscore_temp():
    bad = check(["_demo.txt", "_fix.py", "_runs.json", "tmp_x.py"])
    names = [b[0] for b in bad]
    assert "_demo.txt" in names and "_fix.py" in names
    assert "_runs.json" in names and "tmp_x.py" in names


def test_rejects_runtime_dirs():
    cases = [
        "output/review_20261127_ths.txt",
        "data/cache/bulk_hist/600000.pkl",
        "dist/Graphic analysis.apk",
        ".tools/jdk17/bin/java.exe",
        "android/build/aligned.apk",
        "cloudflared.exe",
        ".hithink_key",
        "src/__pycache__/a.cpython-312.pyc",
        ".pytest_cache/v/cache/lastfailed",
    ]
    got = {b[0] for b in check(cases)}
    assert got == set(cases), "未被拦截：%s" % (set(cases) - got)


def test_allows_normal_files():
    ok = [
        "README.md", "run.py", "scripts/check_staged_paths.py",
        "scripts/__init__.py", "src/web/tasks.py",
        "docs/功能清单.md", "web/app.js", "data/macro/events.csv",
        "tests/test_core.py",
    ]
    assert check(ok) == []


def test_underscore_allowed_for_package_markers():
    assert check(["scripts/__init__.py", "src/__main__.py"]) == []


def test_empty_input():
    assert check([]) == [] and check(None) == []


def test_rejects_data_dir_except_macro():
    """data/ 只允许 data/macro/（静态数据）；日志/临时一律拒绝。"""
    bad = {b[0] for b in check([
        "data/run_all_log.txt",
        "data/run_daily_out.txt",
        "data/_diag.txt",
        "data/_yearly.py",
        "data/whatever.csv",
    ])}
    assert bad == {"data/run_all_log.txt", "data/run_daily_out.txt",
                   "data/_diag.txt", "data/_yearly.py", "data/whatever.csv"}, bad
    # 合法：data/macro 下的静态表
    assert check(["data/macro/events.csv", "data/macro/policy.csv"]) == []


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
