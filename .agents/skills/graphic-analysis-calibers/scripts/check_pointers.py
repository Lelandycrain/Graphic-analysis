"""校验本 skill 里引用的代码/文档路径与 config 键是否真实存在。

用法（仓库根目录执行）：
    py .agents/skills/graphic-analysis-calibers/scripts/check_pointers.py

退出码：0 = 全部命中；1 = 有缺失（会逐条打印）。
只做「指针存在性」检查，不判断口径对错；不需要联网、不写任何文件。
"""
from __future__ import annotations

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
ROOT = os.path.abspath(os.path.join(SKILL, os.pardir, os.pardir, os.pardir))

PATH_RE = re.compile(r"(?:src|scripts|docs)/[A-Za-z0-9_\u4e00-\u9fff/\-]+\.(?:py|md)")
KEY_RE = re.compile(r"config:\s*([A-Za-z_][A-Za-z0-9_.]*)")


def md_files() -> list:
    out = []
    for d, _, fs in os.walk(SKILL):
        out += [os.path.join(d, f) for f in fs if f.endswith(".md")]
    return out


def load_cfg() -> dict:
    p = os.path.join(ROOT, "config", "config.yaml")
    try:
        import yaml  # 项目 requirements 已包含
    except Exception:
        print("[WARN] 未安装 pyyaml，跳过 config 键校验")
        return {}
    with open(p, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def main() -> int:
    files = md_files()
    text = "\n".join(open(p, encoding="utf-8").read() for p in files)
    print("skill 文档：%d 个" % len(files))

    paths = sorted(set(PATH_RE.findall(text)))
    def _ok(p: str) -> bool:
        rel = p.replace("/", os.sep)
        return (os.path.exists(os.path.join(ROOT, rel))
                or os.path.exists(os.path.join(SKILL, rel)))

    missing = [p for p in paths if not _ok(p)]
    print("路径引用：%d 个，缺失 %d" % (len(paths), len(missing)))
    for m in missing:
        print("  MISSING %s" % m)

    cfg = load_cfg()
    keys = sorted(set(KEY_RE.findall(text)))
    bad = []
    for k in keys:
        node, ok = cfg, True
        for part in k.rstrip(".*").split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                ok = False
                break
        if not ok:
            bad.append(k)
    print("config 键：%d 个，缺失 %d" % (len(keys), len(bad)))
    for b in bad:
        print("  MISSING-KEY %s" % b)

    if missing or bad:
        print("[FAIL] 指针校验未通过")
        return 1
    print("[OK] 所有指针均可解析")
    return 0


if __name__ == "__main__":
    sys.exit(main())
