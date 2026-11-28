# -*- coding: utf-8 -*-
"""v6.94：CI 授予 contents: write（Release 上传）→ 修订记录 + 同步。"""
import io
import subprocess

REC = "docs/修订记录.md"
r = io.open(REC, encoding="utf-8", newline="").read()
NL = "\r\n" if "\r\n" in r else "\n"
if "**v6.94**" not in r:
    row = ("| **v6.94** | 2026-11-29 | **CI 出包收口**：v6.93 的 `apk` job 已能**成功构建** APK（aapt→javac→d8→zipalign→apksigner 全绿），"
           "仅 `上传 APK 到 Release` 失败——原因是 `GITHUB_TOKEN` 默认只读；"
           "workflow 增加 `permissions: contents: write` 后重新打 tag 验证 |")
    io.open(REC, "w", encoding="utf-8", newline="").write(r.rstrip() + NL + row + NL)
print("ok")
print(subprocess.run(["py", "scripts/sync_revision_index.py"], capture_output=True).stdout.decode("utf-8", "replace"))
