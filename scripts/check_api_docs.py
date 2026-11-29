# -*- coding: utf-8 -*-
"""检查官方 API 文档是否有更新（本地快照 vs 在线）。

为什么保留本地快照而不是只看在线：
    1) **契约测试**（tests/test_hithink_contract.py）锁的是文档里的路径/参数名，必须有稳定基线；
    2) 断网/限流时仍能查契约；
    3) 只有"快照 + 在线"两份才**能 diff**——直接看在线是看不出"今天改了什么"的。

用法：
    py scripts/check_api_docs.py            # 只检查（有差异返回码 1）
    py scripts/check_api_docs.py --update   # 用在线覆盖本地快照（更新后请跑契约测试）
    py scripts/check_api_docs.py --offline  # 不做网络请求，只看本地快照信息
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import sys
import time
import urllib.request

BASE = "https://fuyao.aicubes.cn"
LOCAL = os.path.join("docs", "同花顺金融数据 API 文档")
FILES = ("llms.txt", "llms-full.txt")
UA = {"User-Agent": "Graphic-analysis/doc-check"}


def _get(name: str, timeout: int = 60) -> bytes | None:
    try:
        req = urllib.request.Request("%s/%s" % (BASE, name), headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception:  # noqa: BLE001
        return None


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _ends(text: str) -> dict:
    out = {}
    for m in re.finditer(r"`(GET|POST)\s+(/api/[^\s`|]+)", text):
        out[m.group(2).rstrip("`")] = m.group(1)
    for m in re.finditer(r"^\s*(GET|POST)\s+(/api/\S+)\s*$", text, re.M):
        out[m.group(2)] = m.group(1)
    return out


def main() -> int:
    args = sys.argv[1:]
    update = "--update" in args
    offline = "--offline" in args
    changed = False

    for name in FILES:
        lp = os.path.join(LOCAL, name)
        local = io.open(lp, "rb").read() if os.path.exists(lp) else b""
        if offline:
            print("%-14s 本地 %8d B  sha=%s" % (name, len(local), _sha(local)[:12]))
            continue
        online = _get(name)
        if online is None:
            print("%-14s ⚠️ 在线取不到（网络/限流），本地 %d B 保持不变" % (name, len(local)))
            continue
        same = _sha(local) == _sha(online)
        print("%-14s 本地 %8d B ｜ 在线 %8d B ｜ %s"
              % (name, len(local), len(online), "一致" if same else "**有更新**"))
        if same:
            continue
        changed = True
        if name == "llms-full.txt" and local:
            lt = local.decode("utf-8", "replace")
            ot = online.decode("utf-8", "replace")
            le, oe = _ends(lt), _ends(ot)
            new = sorted(set(oe) - set(le))
            gone = sorted(set(le) - set(oe))
            print("   接口：本地 %d ｜ 在线 %d ｜ 新增 %d ｜ 删除 %d"
                  % (len(le), len(oe), len(new), len(gone)))
            for p in new[:20]:
                print("     + %s" % p)
            for p in gone[:20]:
                print("     - %s" % p)
        if update:
            io.open(lp, "wb").write(online)
            print("   已更新 %s（%s）" % (lp, time.strftime("%Y-%m-%d %H:%M")))

    if changed and not update:
        print("\n建议：`py scripts/check_api_docs.py --update` 更新快照 → "
              "跑 `py -m pytest tests/test_hithink_contract.py` → 按差异改 src/data/hithink.py")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
