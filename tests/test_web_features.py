"""功能清单（src/web/features.py）测试：分组/条目/app 标记/交易日。

用法: py tests/test_web_features.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.web import features as F  # noqa: E402
from src.web.tasks import KINDS  # noqa: E402


def test_groups_and_counts():
    d = F.as_json()
    assert len(d["groups"]) == 4
    names = [g["name"] for g in d["groups"]]
    assert names == ["复盘", "研究 / 因子", "数据运维", "研究结论"]
    counts = [len(g["items"]) for g in d["groups"]]
    assert counts == [12, 8, 8, 6], counts


def test_app_flag_matches_kinds():
    d = F.as_json()
    for g in d["groups"]:
        for it in g["items"]:
            assert it["app"] == (it["key"] in KINDS), it["key"]
    app_items = [i for g in d["groups"] for i in g["items"] if i["app"]]
    assert len(app_items) >= 12


def test_fields_present():
    for g in F.as_json()["groups"]:
        for it in g["items"]:
            for k in ("key", "name", "desc", "entry"):
                assert it.get(k), (it.get("key"), k)
            assert it.get("cli"), it["key"]


def test_trading_days_type():
    ds = F.trading_days(5)
    assert isinstance(ds, list) and len(ds) <= 5
    for x in ds:
        assert len(x) == 8 and x.isdigit()


def test_labels_from_kinds():
    d = F.as_json()
    review = [i for g in d["groups"] for i in g["items"] if i["key"] == "review"][0]
    assert review["label"] == KINDS["review"]["label"]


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
