# -*- coding: utf-8 -*-
"""HTML 报告模板化 + 出稿自检（P2）离线测试。"""
import os

import pytest

from src.output import report_html as RH


def _minimal_data():
    return {"date": "20261207", "generated_at": "2026-12-07 16:00:00",
            "A": {"指数": "上证 +0.10%"}, "B": ["3板：某某"]}


def test_template_file_exists_and_has_placeholders():
    assert os.path.exists(RH._TPL_PATH), "缺少 src/output/templates/review.html"
    tpl = RH._load_template()
    for ph in ("{{VERSION}}", "{{TITLE}}", "{{HERO}}", "{{SECTIONS}}", "{{FOOT}}", "{{SCRIPTS}}"):
        assert ph in tpl
    assert "--accent" in tpl and "@media" in tpl


def test_render_uses_template_and_no_residual_placeholder():
    html = RH.render_html(_minimal_data())
    assert not RH._PLACEHOLDER_RE.findall(html), "存在未替换的模板占位符"
    assert html.startswith("<!DOCTYPE html>")
    assert "report-version" in html and RH.REPORT_VERSION in html
    assert "20261207" in html


def test_validate_flags_residual_placeholder():
    with pytest.raises(RuntimeError):
        RH._validate_html("<p>{{TITLE}}</p>", {}, [])


def test_validate_flags_missing_section():
    data = {"A": {"x": 1}, "B": ["y"]}
    html = RH._sec_a(data["A"])
    with pytest.raises(RuntimeError):
        RH._validate_html(html, data, ["A", "B"])


def test_validate_passes_for_complete_render():
    html = RH.render_html(_minimal_data())
    RH._validate_html(html, _minimal_data(), ["A", "B"])


def test_template_fallback_when_missing(monkeypatch):
    monkeypatch.setattr(RH, "_TPL_PATH", os.path.join("nope", "review.html"))
    RH._TPL_CACHE.update(mtime=None, text="")
    html = RH.render_html(_minimal_data())
    assert "<!DOCTYPE html>" in html and "20261207" in html
    RH._TPL_CACHE.update(mtime=None, text="")
