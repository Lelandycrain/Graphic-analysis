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


# ---------- P3：静态单文件导出 ----------

def test_export_filename():
    from src.output import review_build as RB

    fn = RB.export_filename("20261207", "close")
    assert fn == "A股复盘_20261207_收盘定稿.html"
    for seg in RB.SEGMENTS:
        name = RB.export_filename("2026-12-07", seg)
        assert name.startswith("A股复盘_20261207_") and name.endswith(".html")
        assert not any(ch in name for ch in '/\\:*?"<>|（）()')
    # 未知段名：原样回退，仍然可用
    assert RB.export_filename("20261207", "unknown_seg") == "A股复盘_20261207_unknown_seg.html"


def test_timebar_has_export_link():
    html = RH.render_html({"date": "20261207", "segment": "close",
                           "generated_at": "2026-12-07 16:00:00", "A": {"x": 1}})
    assert "⬇ 导出 HTML" in html
    assert "phase=close" in html and "download=1" in html


def test_export_is_self_contained():
    """离线可看：不得有任何外部资源引用（http(s):// / <link> / @import）。"""
    html = RH.render_html({"date": "20261207", "segment": "am", "A": {"x": 1}})
    assert "<link" not in html.lower()
    assert "@import" not in html
    assert "http://" not in html and "https://" not in html

