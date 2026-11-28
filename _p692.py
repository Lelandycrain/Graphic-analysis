# -*- coding: utf-8 -*-
"""v6.92：CI 测试子集 + 修订记录。"""
import io
import subprocess

REC = "docs/修订记录.md"
r = io.open(REC, encoding="utf-8", newline="").read()
NL = "\r\n" if "\r\n" in r else "\n"
if "**v6.92**" not in r:
    r = r.rstrip() + NL + (
        "| **v6.92** | 2026-11-29 | **CI 转绿（首次推送暴露：全量 pytest 在 CI 上必失败）**："
        "仓库不含 `data/cache`（体积大、不入库），而 tests 里有一部分要读本地缓存/外部接口 → 首次 push 与 v6.91 tag 均红。"
        "改为**纯逻辑子集**（11 个文件 / **100 项**：source_priority、dev_windows、severe_abnormal、first_board_grade、"
        "concept_heat、chain_heat、vol_pullback、sector_scores、risk_events、accounts、strong_score），"
        "并在 workflow 里写明原因；实测 `main` push → **success**（文档自检 + 100 项测试全过） |") + NL
    io.open(REC, "w", encoding="utf-8", newline="").write(r)
print("ok")
print(subprocess.run(["py", "scripts/sync_revision_index.py"], capture_output=True).stdout.decode("utf-8", "replace"))
