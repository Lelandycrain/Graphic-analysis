"""抓取 chain_map 中所有概念标签的成分股，缓存到 data/cache/chain_members.json。

用法：py run_chain_fetch.py
产物：{"fetched": "YYYYMMDD", "members": {BK: {"name":..., "codes":[...]}, ...},
       "unresolved": [标签, ...]}

说明：
  · 先取一次东财概念板块列表（名称→BK 代码），再把 chain_map 里的 tags 映射成 BK 代码；
  · 每个概念抓一次成分（东财 clist），失败跳过并记入 unresolved；
  · `chain_heat.load_cached_members()` 会读这个文件并在日报里合并使用；
  · 概念成分是"人为主题包"（见《概念辨析》），一个票可能属于多个概念，
    因此不同环节的命中数**不可直接相加**（chain_heat 已按环节去重，跨环节仍可能重叠）。
"""
from __future__ import annotations

import io
import json
import os
import time
from typing import Any, Dict, List

import requests

from src.config import CONFIG

OUT = os.path.join("data", "cache", "chain_members.json")
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
CLIST = "https://push2.eastmoney.com/api/qt/clist/get"

# 已核实的 BK 代码（来自 _rv_data.json 的 members，避免依赖板块列表分页）
KNOWN_BK: Dict[str, str] = {
    "机器人执行器": "BK1145", "执行器": "BK1145", "人形机器人": "BK1184",
    "减速器": "BK1100", "物理AI": "BK1793", "AI视频": "BK1761",
    "噪声防治": "BK1082", "最近多板": "BK1638", "题材股": "BK1717",
    "昨日连板": "BK0816", "昨日首板": "BK1630",
}


def _get(params: Dict[str, Any], timeout: int = 8) -> Dict[str, Any]:
    r = requests.get(CLIST, params=params, headers=UA, timeout=timeout)
    return r.json() or {}


def concept_boards() -> Dict[str, str]:
    """东财概念板块：{名称: BK 代码}（clist 单页上限 100，需翻页）。"""
    out: Dict[str, str] = {}
    pn = 1
    total = None
    while True:
        js = _get({"pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                   "fid": "f3", "fs": "m:90+t:3", "fields": "f12,f14"})
        data = (js.get("data") or {})
        diff = data.get("diff") or []
        if total is None:
            total = int(data.get("total") or 0)
        for x in diff:
            if x.get("f12"):
                out[str(x.get("f14"))] = str(x.get("f12"))
        if not diff or (total and len(out) >= total) or pn > 20:
            break
        pn += 1
        time.sleep(0.15)
    return out


def members_of(bk: str) -> List[str]:
    """概念成分（同样翻页，避免只拿前 100 只）。"""
    codes: List[str] = []
    pn = 1
    total = None
    while True:
        js = _get({"pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                   "fid": "f3", "fs": f"b:{bk}", "fields": "f12"})
        data = (js.get("data") or {})
        diff = data.get("diff") or []
        if total is None:
            total = int(data.get("total") or 0)
        for x in diff:
            if x.get("f12"):
                codes.append(str(x.get("f12")).zfill(6))
        if not diff or (total and len(codes) >= total) or pn > 10:
            break
        pn += 1
        time.sleep(0.12)
    return codes


def chain_tags() -> List[str]:
    tags: List[str] = []
    for spec in (CONFIG.get("chain_map") or {}).values():
        for segs in (spec or {}).values():
            for seg in segs or []:
                tags.extend(seg.get("tags") or [])
    return sorted(set(tags))


def main() -> None:
    tags = chain_tags()
    print(f"[chain] chain_map 标签 {len(tags)} 个")
    try:
        boards = concept_boards()
    except Exception as e:  # noqa: BLE001
        print(f"[chain] 板块列表抓取失败（{type(e).__name__}）→ 仅用 KNOWN_BK 种子")
        boards = {}
    print(f"[chain] 可用板块名 {len(boards)} 个 + 种子 {len(KNOWN_BK)} 个")
    members: Dict[str, Any] = {}
    unresolved: List[str] = []
    for t in tags:
        bk = KNOWN_BK.get(t) or boards.get(t)
        if not bk:
            # 名称包含兜底（东财常带后缀）
            cand = [b for n, b in boards.items() if len(t) >= 3 and t in n]
            bk = cand[0] if cand else None
        if not bk:
            unresolved.append(t)
            continue
        try:
            codes = members_of(bk)
        except Exception as e:  # noqa: BLE001
            print(f"[chain] {t}({bk}) 失败: {type(e).__name__}")
            unresolved.append(t)
            continue
        if codes:
            members[bk] = {"name": t, "codes": codes}
            print(f"[chain] {t} -> {bk} 成分 {len(codes)}")
        time.sleep(0.2)
    if not members and os.path.exists(OUT):
        print("[chain] 全部失败 → **保留旧缓存不覆盖**（网络/反爬？稍后重试）")
        return 2
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    payload = {"fetched": time.strftime("%Y%m%d"), "members": members,
               "unresolved": unresolved}
    io.open(OUT, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False))
    print(f"[chain] 完成：{len(members)} 个概念，未解析 {len(unresolved)} 个 → {OUT}")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
