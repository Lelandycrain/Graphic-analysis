# -*- coding: utf-8 -*-
"""src/factors/review_theme.py：名称族 / 概念落点。"""
from src.factors.review_theme import concept_landing, format_landing, name_families


def _rows():
    return [
        {"code": "000678", "name": "襄阳轴承", "h1": "汽车", "h3": "底盘与发动机系统",
         "reason": "机器人轴承+\"羊\"字辈"},
        {"code": "000798", "name": "中水渔业", "h1": "农林牧渔", "h3": "水产养殖",
         "reason": "远洋捕捞+\"羊\"字辈"},
        {"code": "002226", "name": "江南化工", "h1": "基础化工", "h3": "民爆制品",
         "reason": "民爆+\"羊\"字辈"},
        {"code": "600103", "name": "青山纸业", "h1": "轻工制造", "h3": "大宗用纸",
         "reason": "光模块"},
        {"code": "600127", "name": "金健米业", "h1": "商贸零售", "h3": "粮油加工",
         "reason": "粮油"},
    ]


def test_name_families_from_reason_meme():
    fams = dict(name_families(_rows(), min_n=3))
    assert "羊字辈" in fams
    assert len(fams["羊字辈"]) == 3


def test_name_families_tail_char_needs_min_n():
    # 尾字「业」不在白名单（公司后缀）→ 不输出
    fams = dict(name_families(_rows(), min_n=3))
    assert "尾字·业" not in fams
    # 尾字在题材白名单内才输出
    rows = [{"code": "1", "name": "甲羊", "reason": ""},
            {"code": "2", "name": "乙羊", "reason": ""},
            {"code": "3", "name": "丙羊", "reason": ""}]
    fams2 = dict(name_families(rows, min_n=3))
    assert "尾字·羊" in fams2 and len(fams2["尾字·羊"]) == 3
    # min_n 调到 4 时不应出现
    assert "尾字·羊" not in dict(name_families(rows, min_n=4))


def test_name_families_custom_meme_chars():
    rows = [{"code": "1", "name": "甲业", "reason": ""},
            {"code": "2", "name": "乙业", "reason": ""},
            {"code": "3", "name": "丙业", "reason": ""}]
    fams = dict(name_families(rows, min_n=3, meme_chars={"业"}))
    assert "尾字·业" in fams and len(fams["尾字·业"]) == 3


def test_name_families_homophone():
    # 羊字辈：羊/阳/洋/襄/扬 同音族
    rows = [{"code": "1", "name": "东方海洋", "reason": ""},
            {"code": "2", "name": "华阳国际", "reason": ""},
            {"code": "3", "name": "襄阳轴承", "reason": ""},
            {"code": "4", "name": "无关个股", "reason": ""}]
    fams = dict(name_families(rows, min_n=3))
    assert "羊字辈(谐音)" in fams and len(fams["羊字辈(谐音)"]) == 3
    # 关掉谐音后不应出现
    assert "羊字辈(谐音)" not in dict(name_families(rows, min_n=3, homophone=False))


def test_name_families_empty():
    assert name_families([], min_n=3) == []


def test_concept_landing_marks_chain_vs_cross():
    rows = _rows()
    conc = {
        "000678": ["国企改革"], "000798": ["国企改革"], "002226": ["国企改革"],
        "600103": ["国企改革"], "600127": ["国企改革"],
        "600103_x": [],
    }
    # 5 家全在一级「汽车/农林牧渔/基础化工/轻工制造」→ 跨行业
    land = {d["concept"]: d for d in concept_landing(rows, conc, min_n=5)}
    assert "国企改革" in land
    d = land["国企改革"]
    assert d["n"] == 5
    assert d["driver"] == "跨行业标签"

    # 同一概念全在同一个一级行业 → 产业链驱动
    conc2 = {r["code"]: ["化工系"] for r in rows[:3]}
    rows2 = [dict(r, h1="基础化工") for r in rows[:3]]
    land2 = {d["concept"]: d for d in concept_landing(rows2, conc2, min_n=3)}
    assert land2["化工系"]["driver"] == "产业链驱动"
    assert land2["化工系"]["h1_cover"] == 1.0


def test_concept_landing_min_n_filters():
    conc = {"000678": ["小概念"]}
    assert concept_landing(_rows(), conc, min_n=3) == []


def test_format_landing_lines():
    rows = _rows()
    conc = {r["code"]: ["国企改革"] for r in rows}
    d = concept_landing(rows, conc, min_n=5)[0]
    lines = format_landing(d, indent="  ")
    assert len(lines) == 4
    assert "国企改革" in lines[0] and "涨停 5 家" in lines[0]
