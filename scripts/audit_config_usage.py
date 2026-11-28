# -*- coding: utf-8 -*-
"""config.yaml 使用面审计：哪些段/键真正被代码引用，哪些可能已过时。"""
from __future__ import annotations

import glob
import io
import json
import os
import re

import yaml

CFG = "config/config.yaml"
OUT = "output/config_usage_audit.md"
src_files = [f for f in glob.glob("src/**/*.py", recursive=True) + glob.glob("*.py")]
texts = {}
for f in src_files:
    try:
        texts[f] = io.open(f, encoding="utf-8").read()
    except Exception:  # noqa: BLE001
        pass
ALL = "\n".join(texts.values())

cfg = yaml.safe_load(io.open(CFG, encoding="utf-8"))


def walk(d, prefix=""):
    for k, v in (d or {}).items():
        p = "%s.%s" % (prefix, k) if prefix else k
        if isinstance(v, dict):
            yield from walk(v, p)
        else:
            yield p, v


leaves = dict(walk(cfg))
sections = list(cfg.keys())

o = io.open(OUT, "w", encoding="utf-8")
o.write("# config.yaml 使用面审计\n\n")
o.write("- 文件：`%s`\n- 顶层段：%d 个｜叶子键：%d 个\n- 扫描：%d 个 .py\n\n"
        % (CFG, len(sections), len(leaves), len(texts)))

o.write("## 一、顶层段 → 引用文件（按 `CONFIG[\"段\"]` / `cfg[\"段\"]` / `.get(\"段\"` 统计）\n\n")
o.write("| 段 | 叶子键 | 命中文件数 | 主要引用文件 | 判定 |\n|---|---|---|---|---|\n")
no_hit = []
for sec in sections:
    pat = re.compile(r'(?:CONFIG|cfg|config|_CFG)\s*(?:\[|\.get\()\s*["\']%s["\']' % re.escape(sec))
    hits = [f for f, t in texts.items() if pat.search(t)]
    if not hits:
        # 退化匹配：段名作为字符串常量出现
        hits = [f for f, t in texts.items() if ('"%s"' % sec) in t or ("'%s'" % sec) in t]
        judge = "⚠️ 无 CONFIG 取值（仅字符串出现）" if hits else "❌ 无任何引用"
    else:
        judge = "✅ 被取值"
    if judge.startswith("❌"):
        no_hit.append(sec)
    o.write("| %s | %d | %d | %s | %s |\n"
            % (sec, sum(1 for k in leaves if k.split(".")[0] == sec), len(hits),
               "、".join(os.path.basename(x) for x in hits[:3]) or "—", judge))

o.write("\n## 二、叶子键 → 是否在代码里以字符串出现（0 次 = 可能过时/未接线）\n\n")
zero = []
for path, val in sorted(leaves.items()):
    key = path.split(".")[-1]
    n = len(re.findall(r'["\']%s["\']' % re.escape(key), ALL))
    if n == 0:
        zero.append((path, val))
o.write("共 **%d** 个叶子键在代码里找不到同名字符串：\n\n" % len(zero))
o.write("| 配置路径 | 当前值 |\n|---|---|\n")
for p, v in zero[:80]:
    o.write("| `%s` | `%s` |\n" % (p, json.dumps(v, ensure_ascii=False)[:60]))
if len(zero) > 80:
    o.write("| …（其余 %d 个省略） | |\n" % (len(zero) - 80))

o.write("\n## 三、结论\n\n")
o.write("- 无任何引用的段：%s\n" % ("、".join(no_hit) if no_hit else "无"))
o.write("- 字符串未出现的叶子键：%d 个（多为**注释性/展示性**参数，或已废弃）\n" % len(zero))
o.write("- 复核方式：`py scripts/audit_config_usage.py`\n")
o.close()
print("done ->", OUT, "sections=%d leaves=%d zero=%d" % (len(sections), len(leaves), len(zero)))
