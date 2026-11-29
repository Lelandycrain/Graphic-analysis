# -*- coding: utf-8 -*-
"""v6.97：修 classes.dex 入口路径（安装失败真正原因）→ 修订记录/同步。"""
import io
import subprocess

REC = "docs/修订记录.md"
r = io.open(REC, encoding="utf-8", newline="").read()
NL = "\r\n" if "\r\n" in r else "\n"
if "**v6.97**" not in r:
    row = ("| **v6.97** | 2026-11-29 | **定位 APK「软件包似乎无效」真正原因**：`aapt add <apk> <绝对路径>` 会把 "
           "`D:/VS Code workspace/.../classes.dex` **原样写进入口名**，导致 APK 根目录**没有 classes.dex** → "
           "安装器报「软件包无效 / 安装文件错误(-2)」（v6.95 补 uses-sdk 只解决了一半）；"
           "改用 Python `zipfile` 以 `arcname=\"classes.dex\"` 追加；校验：zip 列表含根级 `classes.dex`（6,020B）、"
           "`apksigner verify -v` v1/v2 均 true、`aapt badging` → sdk 21 / targetSdk 28，APK 12,765 字节 |")
    io.open(REC, "w", encoding="utf-8", newline="").write(r.rstrip() + NL + row + NL)
print("ok")
print(subprocess.run(["py", "scripts/sync_revision_index.py"], capture_output=True).stdout.decode("utf-8", "replace"))
