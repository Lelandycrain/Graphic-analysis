"""`scripts/run_pool_history_official.py` 的盘中守卫测试（不触网、不需要 Key）。

注意：该脚本是「顶层执行式」，直接 import 会触发网络与写文件，
因此这里用 AST 抽取 `is_intraday_guard` 源码后独立 exec，避免副作用。
"""
from __future__ import annotations

import ast
import datetime as dt
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "scripts", "run_pool_history_official.py")


def _load_guard():
    tree = ast.parse(open(SRC, encoding="utf-8").read())
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "is_intraday_guard":
            mod = ast.Module(body=[node], type_ignores=[])
            ns = {"dt": dt}
            exec(compile(mod, SRC, "exec"), ns)  # noqa: S102
            return ns["is_intraday_guard"]
    raise AssertionError("未找到 is_intraday_guard")


guard = _load_guard()


def test_intraday_morning_blocks():
    now = dt.datetime(2026, 12, 2, 10, 23)
    assert guard("20261202", now) is True


def test_after_close_allows():
    now = dt.datetime(2026, 12, 2, 15, 6)
    assert guard("20261202", now) is False


def test_exactly_1505_allows():
    now = dt.datetime(2026, 12, 2, 15, 5)
    assert guard("20261202", now) is False


def test_history_always_allowed():
    now = dt.datetime(2026, 12, 2, 10, 23)
    assert guard("20261201", now) is False


def test_allow_flag_overrides():
    now = dt.datetime(2026, 12, 2, 10, 23)
    assert guard("20261202", now, allow=True) is False


def test_midnight_blocks():
    now = dt.datetime(2026, 12, 2, 0, 5)
    assert guard("20261202", now) is True
