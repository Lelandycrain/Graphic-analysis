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


def main() -> int:
    check = "--check" in sys.argv[1:]
    data = as_json()
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    if check:
        if not os.path.exists(OUT):
            print("[FAIL] 缺少 web/features.json，请运行 py scripts/gen_web_features.py")
            return 1
        cur = io.open(OUT, encoding="utf-8").read()
        if cur != text:
            print("[FAIL] web/features.json 与 src/web/features.py 不一致"
                  "（改完 features.py 要重新生成并提交）")
            return 1
        print("[OK] web/features.json 与源码一致")
        return 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    io.open(OUT, "w", encoding="utf-8", newline="\n").write(text)
    n = sum(len(g["items"]) for g in data["groups"])
    print("[OK] 已写出 %s（%d 组 / %d 项 / %d 项可一键）"
          % (os.path.relpath(OUT, ROOT), len(data["groups"]), n,
             sum(1 for g in data["groups"] for i in g["items"] if i["app"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
