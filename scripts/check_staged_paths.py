# -*- coding: utf-8 -*-
"""提交前检查：拦截「临时文件 / 运行态文件」进入版本库。

为什么需要（背景）
------------------
`.gitignore` 只阻止**提交**，不阻止**产生**。历史上根目录曾堆积 332 个 `_*.txt/.out/.err`
（都是命令输出重定向的残渣），final 清理后才干净。本检查是**第二道防线**：

    * 第一个钩子：写临时文件时不要写进仓库（→ `%TEMP%`）；
    * 第二个钩子：真的写进来了，提交时拦下。

用法
----
    py scripts/check_staged_paths.py            # 检查暂存区（pre-commit 用）
    py scripts/check_staged_paths.py --all      # 检查全部已跟踪文件（CI 用）
    py scripts/check_staged_paths.py a.txt b.py # 检查指定路径（测试用）

退出码：0 = 通过；1 = 有不该提交的文件。
"""
from __future__ import annotations

import re
import subprocess
import sys

# 路径规则（POSIX 风格，区分大小写）
DENY = [
    (r"(^|/)__pycache__/", "Python 缓存目录"),
    (r"\.py[cod]$", "Python 编译产物"),
    (r"(^|/)\.pytest_cache/", "pytest 缓存"),
    (r"^data/cache/", "数据缓存（体积大，不入库）"),
    (r"^data/(?!macro/)", "data/ 下只允许 data/macro/（静态数据表）；日志/临时请放 output/ 或 %TEMP%"),
    (r"^output/", "运行产物（每日重建，不入库）"),
    (r"^dist/", "构建产物（APK 等，不入库）"),
    (r"^\.tools/", "本地工具链（JDK/SDK，不入库）"),
    (r"^android/build/", "安卓构建产物（不入库）"),
    (r"^cloudflared\.exe$", "隧道二进制（约 50MB）"),
    (r"(^|/)\.hithink_(finance_)?key$", "API Key（绝不入库）"),
    (r"^\.hithink_key$", "API Key（绝不入库）"),
]

# 允许的下划线文件名（Python 包标记）
ALLOW_UNDERSCORE = {"__init__.py", "__main__.py", "_client.py"}  # _client.py：包私有基础模块（非临时文件）


def check(paths) -> list:
    """返回 [(path, 原因)]，空列表表示全部通过。纯函数，便于单测。"""
    bad = []
    for p in paths or []:
        path = str(p).replace("\\", "/")
        why = None
        for pat, msg in DENY:
            if re.search(pat, path):
                why = msg
                break
        if why is None:
            base = path.rsplit("/", 1)[-1]
            if base.startswith("_") and base not in ALLOW_UNDERSCORE:
                why = "以 _ 开头的临时文件/脚本（应写到 %TEMP%）"
            elif base.startswith("tmp_"):
                why = "临时文件（tmp_ 前缀）"
        if why:
            bad.append((path, why))
    return bad


def _git(args) -> list:
    try:
        out = subprocess.run(["git"] + args, capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    if out.returncode != 0:
        return []
    return [x for x in out.stdout.splitlines() if x.strip()]


def main() -> int:
    args = [a for a in sys.argv[1:]]
    if "--all" in args:
        paths, scope = _git(["ls-files"]), "全部已跟踪文件"
    elif args:
        paths, scope = args, "指定路径"
    else:
        paths = _git(["diff", "--cached", "--name-only", "--diff-filter=ACMR"])
        scope = "暂存区"

    bad = check(paths)
    if not bad:
        print("[OK] %s 中没有临时/运行态文件（检查 %d 个）" % (scope, len(paths)))
        return 0

    print("[FAIL] %s 中发现 %d 个不该提交的文件：" % (scope, len(bad)))
    for p, why in bad:
        print("   %-62s %s" % (p, why))
    print("\n处理方式：")
    print("  git restore --staged <文件>    # 取消暂存，文件仍留在磁盘")
    print("  git rm --cached <文件>         # 已跟踪的从索引移除")
    print("说明：临时输出请写到 %TEMP%（如 $env:TEMP\\ga\\x.txt），不要写进仓库。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
