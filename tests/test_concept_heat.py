"""I2/I5 概念集中度测试（**不联网**）。

用法: py tests/test_concept_heat.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.concept_heat import (  # noqa: E402
    chain_union,
    concept_hits,
    format_concept_line,
)

ZT = {"600000", "000001", "300750", "002594", "000002"}
MEMBERS = {
    "BK1": {"name": "人形机器人", "codes": ["600000", "000001", "300750", "600519"]},
    "BK2": {"name": "减速器", "codes": ["600000", "002594", "601318"]},
    "BK3": {"name": "空概念", "codes": ["601988"]},
}


def test_hits_counts_and_ratios():
    rows = concept_hits(ZT, MEMBERS)
    assert [r["name"] for r in rows] == ["人形机器人", "减速器"]     # 空概念不返回
    top = rows[0]
    assert top["n_zt"] == 3 and top["n_member"] == 4
    assert abs(top["ratio_of_zt"] - 3 / 5) < 1e-9
    assert abs(top["ratio_of_member"] - 3 / 4) < 1e-9
    assert top["hit"] == ["000001", "300750", "600000"]


def test_code_normalization():
    rows = concept_hits({"1", "600000"}, {"K": {"name": "x", "codes": ["000001", "600000"]}})
    assert rows[0]["n_zt"] == 2          # "1" 应归一为 000001


def test_chain_union_dedup():
    u = chain_union(ZT, MEMBERS, ["BK1", "BK2"], name="机器人链")
    assert u["name"] == "机器人链"
    assert u["n_zt"] == 4               # 600000 两个概念重叠，去重后 4 只
    assert u["n_member"] == 6           # 4 + 3 - 1（重叠 600000）
    assert abs(u["ratio_of_zt"] - 4 / 5) < 1e-9


def test_chain_union_default_keys_and_missing():
    u = chain_union(ZT, MEMBERS)
    assert u["n_zt"] == 4
    assert chain_union(set(), MEMBERS)["n_zt"] == 0
    assert chain_union(ZT, {})["n_zt"] == 0


def test_list_form_members():
    rows = concept_hits(ZT, {"简单概念": ["600000", "000001"]})
    assert rows[0]["name"] == "简单概念" and rows[0]["n_zt"] == 2


def test_format_line():
    assert "人形机器人" in format_concept_line(concept_hits(ZT, MEMBERS))
    assert format_concept_line([]) == "I2/I5: 概念数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
