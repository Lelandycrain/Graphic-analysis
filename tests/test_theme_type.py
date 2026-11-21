"""主题类型分类器测试：行业 / 商品链 / 技术概念 / 科学叙事 / 名称梗。

用法: py tests/test_theme_type.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.theme_type import (  # noqa: E402
    ROUTE,
    THEME_TYPES,
    classify_theme,
    format_theme_line,
    name_share_ratio,
)


def test_official_industry():
    r = classify_theme("钢铁")
    assert r["type"] == "industry_chain"      # 钢铁有螺纹钢链条，优先判为 chain
    r2 = classify_theme("白酒")
    assert r2["type"] == "industry" and r2["verifiable"] is True
    assert r2["overnight"] is True


def test_commodity_chain():
    for name in ("钢铁", "工业金属", "煤炭开采加工", "化学制品", "建筑材料"):
        r = classify_theme(name)
        assert r["type"] == "industry_chain", name
        assert "商品链" in " ".join(r["reasons"])


def test_science_narrative():
    """室温超导：有科学名词、无渗透率 -> concept_science，且禁隔夜、最多 3 日。"""
    r = classify_theme("超导概念")
    assert r["type"] == "concept_science"
    assert r["overnight"] is False
    assert r["max_hold_days"] <= 3
    assert r["verifiable"] is False
    # 一旦有了可测渗透率，就应该升级为 tech（可跟踪）
    r2 = classify_theme("超导概念", has_penetration=True)
    assert r2["type"] != "concept_science"


def test_name_meme():
    """'羊'字辈：成分股名称共享'羊'、跨 6 个行业 -> name_meme，禁隔夜、最多 2 日。"""
    members = ["XX羊", "羊XX", "X羊X", "YY羊", "ZZ羊", "羊羊羊"]
    r = classify_theme("羊字辈", members=members, industry_count=6)
    assert r["type"] == "name_meme"
    assert r["overnight"] is False
    assert r["max_hold_days"] == 2
    assert r["share"]["best_char"] == "羊"
    assert r["share"]["ratio"] == 1.0
    # 跨行业只有 2 个 -> 不满足"跨行业"条件，不应判为名称梗
    r2 = classify_theme("羊字辈", members=members, industry_count=2)
    assert r2["type"] != "name_meme"


def test_tech_and_policy():
    assert classify_theme("人形机器人")["type"] == "concept_tech"
    assert classify_theme("长三角一体化")["type"] == "concept_policy"


def test_share_ratio_and_unknown():
    assert name_share_ratio([], "羊")["ratio"] == 0.0
    r = classify_theme("随便一个新词")
    assert r["type"] == "unknown"
    assert r["overnight"] is False          # 未知一律保守


def test_route_table_complete():
    for t in THEME_TYPES:
        assert t in ROUTE
        assert {"model", "data", "max_hold_days", "overnight", "note"} <= set(ROUTE[t])
    # 名称梗与科学叙事必须禁隔夜（核心结论）
    assert ROUTE["name_meme"]["overnight"] is False
    assert ROUTE["concept_science"]["overnight"] is False


def test_format():
    line = format_theme_line(classify_theme("超导概念"))
    assert "concept_science" in line and "隔夜 禁止" in line and "可证伪=否" in line


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
