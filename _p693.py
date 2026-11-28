# -*- coding: utf-8 -*-
"""v6.93：CI 跨平台修复 → 修订记录 + 同步。"""
import io
import subprocess

REC = "docs/修订记录.md"
r = io.open(REC, encoding="utf-8", newline="").read()
NL = "\r\n" if "\r\n" in r else "\n"
if "**v6.93**" not in r:
    row = ("| **v6.93** | 2026-11-29 | **CI 出 APK 修复（跨平台）**：`scripts/build_apk.py` 原先写死 Windows 工具名"
           "（`aapt.exe` / `zipalign.exe` / `apksigner.bat`），Linux runner 必然失败；改为 "
           "`EXE = '.exe' if os.name=='nt' else ''`，签名改为直接 "
           "`java -cp lib/apksigner.jar com.android.apksigner.ApkSignerTool sign`；"
           "本地重建复测通过（12,821 字节） |")
    io.open(REC, "w", encoding="utf-8", newline="").write(r.rstrip() + NL + row + NL)
print("ok")
print(subprocess.run(["py", "scripts/sync_revision_index.py"], capture_output=True).stdout.decode("utf-8", "replace"))
