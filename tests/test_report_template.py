# -*- coding: utf-8 -*-
"""复盘模板渲染（txt / md）：顺序、表格、缺失段与落盘。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.output import report_template as RT  # noqa: E402

DATA = {
    "date": "20261202",
    "key_info": ["沪指 +0.40%，成交 1.82 万亿（−813 亿）", "涨停 85 / 炸板 29 / 封板率 75%"],
    "conclusion": "缩量普涨，华为算力主线扩散，情绪修复。",
    "A": {"指数": "沪 +0.40% / 创 +0.62%", "成交": "1.82 万亿"},
    "B": [{"板数": 6, "代码": "002197", "名称": "证通电子"},
          {"板数": 5, "代码": "000158", "名称": "常山北明"}],
    "F": [],
}


def test_txt_order_and_basic_blocks():
    out = RT.render(DATA, "txt")
    assert out.startswith("=== 20261202 中短线复盘 ===")
    i_key = out.index("【关键信息】")
    i_con = out.index("【一句话结论】")
    i_a = out.index("【A 大盘与情绪】")
    assert i_key < i_con < i_a
    assert "- 沪指 +0.40%" in out
    assert "板数=6" in out and "002197" in out
    assert "【F 持仓诊断】" in out and RT.EMPTY in out


def test_md_tables_and_headings():
    out = RT.render(DATA, "md")
    assert out.startswith("# 20261202 中短线复盘")
    assert "## 关键信息" in out
    assert "| 板数 | 代码 | 名称 |" in out
    assert "| 6 | 002197 | 证通电子 |" in out


def test_missing_sections_are_skipped():
    out = RT.render({"date": "20261202", "conclusion": "只有结论"}, "txt")
    assert "【一句话结论】" in out
    assert "【A 大盘与情绪】" not in out


def test_render_rejects_bad_fmt():
    with pytest.raises(ValueError):
        RT.render(DATA, "html")


def test_save_writes_html_only_by_default(tmp_path):
    """默认只出 HTML（P2 起 txt/md 不再作为主产物）；显式 txt=True 才写 txt/md。"""
    paths = RT.save(DATA, date="20261202", out_dir=str(tmp_path))
    assert "txt" not in paths and "md" not in paths
    assert paths["html"].endswith("review_template_20261202.html")
    assert "<!DOCTYPE html>" in Path(paths["html"]).read_text(encoding="utf-8")

    dbg = RT.save(DATA, date="20261202", out_dir=str(tmp_path), txt=True)
    assert dbg["txt"].endswith("review_template_20261202.txt")
    assert dbg["md"].endswith("review_template_20261202.md")
    assert "关键信息" in Path(dbg["txt"]).read_text(encoding="utf-8")
    assert "## 关键信息" in Path(dbg["md"]).read_text(encoding="utf-8")


def test_txt_strips_markdown_bold():
    txt = RT.render({"date": "20261202", "C": {"读法": "按**主线级别**对待"}}, fmt="txt")
    assert "**" not in txt and "主线级别" in txt


def test_render_shows_generated_at():
    data = {"date": "20261202", "generated_at": "2026-12-03 10:31:22",
            "conclusion": "x"}
    assert "生成时间：2026-12-03 10:31:22" in RT.render(data, "txt")
    assert "> 生成时间：2026-12-03 10:31:22" in RT.render(data, "md")
    # 没时间戳时不硬造假值
    assert "生成时间" not in RT.render({"date": "20261202"}, "txt")
