# -*- coding: utf-8 -*-
"""统一命令入口：`py run.py <名> [参数...]`

为什么需要这个调度器
--------------------
`run_*.py` / `download_*.py` 等已全部收进 `scripts/`，但它们存在三个隐含依赖：
    1. **cwd 必须是仓库根**（脚本里到处是 `output/`、`data/cache/`、`config/config.yaml` 相对路径）；
    2. `sys.path` 必须能 import `src.*`；
    3. 脚本之间互相 `import`（如 `run_review_ths → run_name_meme_check`），需要 `scripts/` 也在 `sys.path`。

这里集中处理这三件事，**被移动的脚本一行都不用改**。

用法
----
    py run.py --list                    # 列出全部命令
    py run.py review_auto 20261127      # == 原 py run_review_auto.py 20261127
    py run.py run_review_auto 20261127  # 带前缀也认
    py run.py pullback_study 300
    py run.py download_hist_2024_2026 300
"""
from __future__ import annotations

import difflib
import os
import runpy
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(ROOT, "scripts")
LEGACY = os.path.join(SCRIPTS, "legacy")


def _all_commands() -> list:
    names = set()
    for d in (SCRIPTS, LEGACY):
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            if f.endswith(".py") and not f.startswith("_"):
                n = f[:-3]
                names.add(n[4:] if n.startswith("run_") else n)
    return sorted(names)


def resolve(name: str):
    """按 名字 → scripts/ → scripts/legacy/ 解析，允许省略 run_ 前缀。"""
    base = name if name.endswith(".py") else name + ".py"
    cands = [base]
    if not name.endswith(".py") and not name.startswith("run_"):
        cands.append("run_" + base)
    for c in cands:
        for d in (SCRIPTS, LEGACY):
            p = os.path.join(d, c)
            if os.path.isfile(p):
                return p
    return None


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "--list"):
        cmds = _all_commands()
        print(__doc__.strip().split("\n\n")[0])
        print("\n可用命令（%d 个）：" % len(cmds))
        line = "  "
        for i, c in enumerate(cmds):
            line += c.ljust(26)
            if (i + 1) % 3 == 0:
                print(line.rstrip())
                line = "  "
        if line.strip():
            print(line.rstrip())
        print("\n提示：py run.py <名> [参数...]；py run.py <名> -h 看该命令自己的帮助。")
        return 0 if args and args[0] in ("-h", "--help", "--list") else 2

    name, rest = args[0], args[1:]
    path = resolve(name)
    if path is None:
        print("[错误] 找不到命令：%s" % name)
        near = difflib.get_close_matches(name.lstrip("run_"), _all_commands(), n=5, cutoff=0.4)
        if near:
            print("  是不是：%s" % "、".join("py run.py " + x for x in near))
        print("  查看全部：py run.py --list")
        return 2

    # 三个隐含依赖，集中在这里满足
    os.chdir(ROOT)
    for p in (SCRIPTS, ROOT):
        if p not in sys.path:
            sys.path.insert(0, p)
    sys.argv = [path] + rest
    runpy.run_path(path, run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
