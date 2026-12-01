# -*- coding: utf-8 -*-
"""把 `src/web/features.py` 导出成静态 `web/features.json`。

为什么需要：
    GitHub Pages 是纯静态托管，**没有后端** → `/api/features` 取不到，
    前端「功能介绍」与分组宫格会空着。导出静态快照后，Pages 首屏也能展示全部 34 项。

防漂移：
    CI 的 test job 会跑 `--check`（生成到内存后与仓库内文件比对），不一致即失败；
    本地改完 features.py 记得重新生成并提交。

用法：
    py scripts/gen_web_features.py           # 生成/更新 web/features.json
    py scripts/gen_web_features.py --check   # 只校验是否与仓库一致（CI 用）
"""
from __future__ import annotations

import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.web.features import as_json  # noqa: E402

OUT = os.path.join(ROOT, "web", "features.json")
OUT_MD = os.path.join(ROOT, "docs", "功能清单.md")


def _md(data) -> str:
    """同一份数据渲染成 Markdown（给 README/文档引用，避免再手写一遍）。"""
    n = sum(len(g["items"]) for g in data["groups"])
    app = sum(1 for g in data["groups"] for i in g["items"] if i["app"])
    L = ["# 功能清单（自动生成，请勿手改）", "",
         "> 唯一来源：`src/web/features.py`；由 `py scripts/gen_web_features.py` 生成。",
         "> 共 **%d** 项，分 **%d** 组，其中 **%d** 项可在手机端一键运行。" % (n, len(data["groups"]), app),
         "", "手机/网页里「功能介绍」读的是同一份数据（在线走 `/api/features`，离线回退 `web/features.json`）。", ""]
    for g in data["groups"]:
        L.append("## %s（%d 项）" % (g["name"], len(g["items"])))
        L.append("")
        L.append("> %s" % (g.get("hint") or ""))
        L.append("")
        L.append("| 功能 | 说明 | 入口 | 手机端 | 命令 |")
        L.append("|---|---|---|---|---|")
        for it in g["items"]:
            L.append("| %s | %s | `%s` | %s | `%s` |" % (
                it["name"], it.get("desc", ""), it.get("entry", ""),
                "✅ 可一键" if it["app"] else "电脑端", it.get("cli", "")))
        L.append("")
    return "\n".join(L) + "\n"


def main() -> int:
    check = "--check" in sys.argv[1:]
    data = as_json()
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    md = _md(data)
    if check:
        bad = []
        if not os.path.exists(OUT):
            bad.append("缺少 web/features.json")
        elif io.open(OUT, encoding="utf-8").read() != text:
            bad.append("web/features.json 与源码不一致")
        if not os.path.exists(OUT_MD):
            bad.append("缺少 docs/功能清单.md")
        elif io.open(OUT_MD, encoding="utf-8").read() != md:
            bad.append("docs/功能清单.md 与源码不一致")
        if bad:
            print("[FAIL] " + "；".join(bad))
            print("       请运行 py scripts/gen_web_features.py 后提交")
            return 1
        print("[OK] web/features.json 与 docs/功能清单.md 均与源码一致")
        return 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    io.open(OUT, "w", encoding="utf-8", newline="\n").write(text)
    io.open(OUT_MD, "w", encoding="utf-8", newline="\n").write(md)
    n = sum(len(g["items"]) for g in data["groups"])
    print("[OK] 已写出 %s 与 %s（%d 组 / %d 项 / %d 项可一键）"
          % (os.path.relpath(OUT, ROOT), os.path.relpath(OUT_MD, ROOT),
             len(data["groups"]), n,
             sum(1 for g in data["groups"] for i in g["items"] if i["app"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
