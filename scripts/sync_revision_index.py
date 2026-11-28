# -*- coding: utf-8 -*-
"""把《修订记录》的最后 5 条同步到主文档「附录D」索引（唯一入口，避免手工漂移）。

用法：
    py scripts/sync_revision_index.py          # 同步（幂等）
    py scripts/sync_revision_index.py --check  # 只校验是否一致（不一致 exit 1）

约定（§0.4 / 文档维护流程）：
    · 完整历史在 docs/修订记录.md（唯一完整版，按版本升序）
    · 主文档附录D 只保留最近 5 条摘要，供速览
"""
from __future__ import annotations

import io
import os
import re
import sys

DOC = "docs/A股短线交易知识问答.md"
REC = "docs/修订记录.md"
CHECK = "--check" in sys.argv
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

if not os.path.exists(REC):
    sys.exit("缺少 %s" % REC)

rec = io.open(REC, encoding="utf-8", newline="").read()
rows = [ln for ln in rec.split("\n") if re.match(r"^\|\s*\*\*v[\d.]+\*\*", ln.strip())]
if not rows:
    sys.exit("《修订记录》没有版本行")

idx = []
for ln in rows[-5:]:
    v = re.match(r"^\|\s*\*\*(v[\d.]+)\*\*", ln.strip()).group(1)
    body = re.sub(r"\*\*|`", "", ln.strip().strip("|").split("|", 2)[-1].strip())
    idx.append("| %s | %s%s |" % (v, body[:88], "…" if len(body) > 88 else ""))

t = io.open(DOC, encoding="utf-8", newline="").read()
NL = "\r\n" if "\r\n" in t else "\n"
block = NL.join([
    "## 附录D 修订记录",
    "",
    "> **完整修订记录已迁出**：[《修订记录》](修订记录.md)（v1.0 → 最新，按版本升序，唯一完整版）。",
    "> 主文档只留最近 5 条；**改动仍须在此登记 1 行摘要**，再追加到该文件（同步：`py scripts/sync_revision_index.py`）。",
    "",
    "| 版本 | 修订内容（摘要，详情见 `docs/修订记录.md`） |",
    "|---|---|",
] + idx) + NL + NL

i = t.find("## 附录D 修订记录")
j = t.find("## 附录E", i)
if i < 0 or j <= i:
    sys.exit("主文档附录D 边界未找到")

if CHECK:
    cur = t[i:j]
    if cur.strip() != block.strip():
        sys.exit("附录D 索引与《修订记录》不一致（运行 py scripts/sync_revision_index.py 同步）")
    print("附录D 索引与《修订记录》一致（%d 条，末条 %s）" % (len(rows), idx[-1].split("|")[1].strip()))
else:
    io.open(DOC, "w", encoding="utf-8", newline="").write(t[:i] + block + t[j:])
    print("已同步附录D：%d 条历史 → 显示最近 5 条 %s"
          % (len(rows), ", ".join(x.split("|")[1].strip() for x in idx)))
