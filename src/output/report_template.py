# -*- coding: utf-8 -*-
"""复盘模板渲染器（txt / Markdown）—— **纯函数，无大模型、无 I/O 依赖**。

固定结构（2026-12-02 用户确认）：
    关键信息 → 一句话结论 → A 大盘与情绪 → B 连板梯队 → C 主线题材 →
    D 资金面 → E 亏钱效应 → F 持仓诊断 → G 明日预案 → H 边际变化与消息

输入 `data` 约定（未提供的段自动跳过，不补 0）：
    {"date": "20261202",
     "key_info": ["指数 ...", "成交 ..."],          # str / list[str]
     "conclusion": "缩量普跌，情绪退潮 ...",          # str
     "A": {...} | [ {...}, ... ] | "文本",          # dict → 键值行；list[dict] → 表格
     "B": [{"板数":6,"代码":"002197", ...}], ...}
"""
from __future__ import annotations

import io
import os
from typing import Any, Dict, List, Mapping, Sequence, Tuple

SECTION_TITLES: List[Tuple[str, str]] = [
    ("key_info", "关键信息"),
    ("conclusion", "一句话结论"),
    ("A", "A 大盘与情绪"),
    ("B", "B 连板梯队与龙头"),
    ("C", "C 主线题材与板块强度"),
    ("D", "D 资金面与龙虎榜"),
    ("E", "E 亏钱效应与风险排查"),
    ("F", "F 持仓诊断"),
    ("G", "G 明日预案与观察池"),
    ("H", "H 边际变化与消息面"),
    # 周复盘专用（v7.53：原先这两个 key 不在列表里 → 周复盘只剩"关键信息/结论"两条）
    ("周-情绪序列", "周复盘 · 情绪序列（近 5 日）"),
    ("周-主线", "周复盘 · 主线（行业/概念 Top）"),
]
EMPTY = "（无数据）"


def _fmt_val(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return ("%.4f" % v).rstrip("0").rstrip(".")
    return str(v)


def _table(rows: Sequence[Mapping[str, Any]], fmt: str) -> List[str]:
    headers: List[str] = []
    for r in rows:
        for k in r.keys():
            if k not in headers:
                headers.append(str(k))
    if not headers:
        return []
    if fmt == "md":
        out = ["| " + " | ".join(headers) + " |",
               "|" + "|".join(["---"] * len(headers)) + "|"]
        out += ["| " + " | ".join(_fmt_val(r.get(h)) for h in headers) + " |" for r in rows]
        return out
    return ["  " + " | ".join("%s=%s" % (h, _fmt_val(r.get(h))) for h in headers) for r in rows]


def _value_lines(value: Any, fmt: str, indent: int = 0) -> List[str]:
    pad = "  " * indent
    if value is None or value == [] or value == {}:
        return [pad + EMPTY]
    if isinstance(value, str):
        return [pad + ln for ln in value.strip().splitlines()] or [pad + EMPTY]
    if isinstance(value, Mapping):
        rows = []
        for k, v in value.items():
            if isinstance(v, (Mapping, list, tuple)):
                rows.append(pad + "**%s**" % k if fmt == "md" else pad + "%s：" % k)
                rows += _value_lines(v, fmt, indent + 1)
            else:
                rows.append(pad + ("- **%s**：%s" % (k, _fmt_val(v)) if fmt == "md"
                                   else "- %s：%s" % (k, _fmt_val(v))))
        return rows
    if isinstance(value, (list, tuple)):
        if value and all(isinstance(x, Mapping) for x in value):
            return [pad + ln for ln in _table(value, fmt)]
        return [pad + "- " + _fmt_val(x) for x in value]
    return [pad + _fmt_val(value)]


def render(data: Mapping[str, Any], fmt: str = "txt") -> str:
    """把 `data` 渲染成 txt 或 md 文本（顺序固定）。"""
    if fmt not in ("txt", "md"):
        raise ValueError("fmt ∈ ('txt','md')")
    date = str(data.get("date") or "")
    lines: List[str] = []
    lines.append("# %s 中短线复盘" % date if fmt == "md" else "=== %s 中短线复盘 ===" % date)
    if data.get("generated_at"):
        lines.append("> 生成时间：%s" % data["generated_at"] if fmt == "md"
                     else "生成时间：%s" % data["generated_at"])
    lines.append("")
    for key, title in SECTION_TITLES:
        if key not in data:
            continue
        lines.append("## " + title if fmt == "md" else "【%s】" % title)
        lines += _value_lines(data[key], fmt)
        lines.append("")
    text = "\n".join(lines).rstrip() + "\n"
    return text.replace("**", "") if fmt == "txt" else text


def save(data: Mapping[str, Any], date: str = "", out_dir: str = "output",
         prefix: str = "review_template", txt: bool = False) -> Dict[str, str]:
    """只写 `.html`（默认）；`txt=True` 时额外写 .txt/.md 供调试。返回路径 dict。

    说明：v7.55 起**不再默认产生 txt/md 中间产物**——报告最终载体是单文件 HTML。
    """
    d = str(date or data.get("date") or "")
    if not d:
        raise ValueError("缺少 date")
    os.makedirs(out_dir, exist_ok=True)
    paths: Dict[str, str] = {}
    if txt:  # 仅调试：额外落 txt/md
        for fmt, ext in (("txt", ".txt"), ("md", ".md")):
            p = os.path.join(out_dir, "%s_%s%s" % (prefix, d, ext))
            with io.open(p, "w", encoding="utf-8", newline="") as fh:
                fh.write(render(dict(data, date=d), fmt=fmt))
            paths[fmt] = p
    try:
        from src.output.report_html import render_html
        p_html = os.path.join(out_dir, "%s_%s.html" % (prefix, d))
        with io.open(p_html, "w", encoding="utf-8", newline="") as fh:
            fh.write(render_html(dict(data, date=d)))
        paths["html"] = p_html
    except Exception:  # noqa: BLE001
        pass
    return paths
