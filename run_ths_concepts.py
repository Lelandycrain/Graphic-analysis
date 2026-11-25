# -*- coding: utf-8 -*-
"""同花顺概念「全量」抓取（逐只股票反查 + 分批断点续传）。

为什么不用概念页翻页：
    概念详情页（q.10jqka.com.cn/gn/detail/code/xxxx/）**未登录最多 5 页**（page6+ 返回 0 行），
    机器人概念页面显示 1171 只、实际只能拿到约 180 只。

改用反向映射：
    逐只股票抓 F10 概念页 https://basic.10jqka.com.cn/{code}/concept.html
    解析 `<td class="gnName" clid="数字">概念名</td>` → 该股所属全部概念；
    再按概念反推成分（概念 → 代码集合），可拿到接近 App 的全量。

用法：
    py run_ths_concepts.py --limit 800        # 抓 800 只（分批可反复跑，自动续传）
    py run_ths_concepts.py --build            # 只用已有缓存反推 chain_map 成分并写入 chain_members.json
    py run_ths_concepts.py                  # 不限量（约 5400 只，30~60 分钟，可中断续跑）

产物：
    data/cache/ths_stock_concepts.json   {"updated": "...", "data": {code: [概念名, ...]}}
    data/cache/chain_members.json        members（source="ths_rev"）+ regions 保留
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional

import requests

from src.config import CONFIG

UA = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
      "Referer": "https://basic.10jqka.com.cn/"}
CACHE_DIR = os.path.join("data", "cache")
SC_PATH = os.path.join(CACHE_DIR, "ths_stock_concepts.json")
MEM_PATH = os.path.join(CACHE_DIR, "chain_members.json")
GN_RE = re.compile(r'<td class="gnName"[^>]*clid="(\d+)"[^>]*>\s*([^<]{1,20}?)\s*</td>')
REGION_RE = re.compile(r"所属地域：\s*(?:</strong>\s*<span>)?([^<\s]{2,12})")


def load_sc() -> Dict[str, Any]:
    try:
        return json.loads(open(SC_PATH, encoding="utf-8").read())
    except Exception:  # noqa: BLE001
        return {"updated": None, "data": {}}


def save_sc(sc: Dict[str, Any]) -> None:
    sc["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    os.makedirs(CACHE_DIR, exist_ok=True)
    io.open(SC_PATH, "w", encoding="utf-8").write(json.dumps(sc, ensure_ascii=False))


def universe() -> List[str]:
    """股票池：本地行业分类（全 A）+ 已有概念映射的代码。"""
    codes: List[str] = []
    try:
        ind = json.loads(open(os.path.join(CACHE_DIR, "code_industry.json"),
                              encoding="utf-8").read())
        codes = sorted(ind.keys())
    except Exception:  # noqa: BLE001
        pass
    return [str(c).zfill(6) for c in codes]


def _get(url: str, timeout: int = 8, retry: int = 2) -> Optional[str]:
    """带重试与退避的 GET（THS 并发高时会间歇 403/断连）。"""
    for k in range(retry):
        try:
            r = requests.get(url, headers=UA, timeout=timeout)
            if r.status_code == 200:
                r.encoding = "gbk"
                return r.text
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.4 * (k + 1))
    return None


def fetch_concepts(code: str, timeout: int = 8) -> Optional[List[str]]:
    """抓单只股票的概念名列表；失败返回 None（不写入缓存，下次重试）。"""
    h = _get(f"https://basic.10jqka.com.cn/{code}/concept.html", timeout)
    if h is None:
        return None
    names = [m[1].strip() for m in GN_RE.findall(h)]
    return list(dict.fromkeys(n for n in names if n))


def fetch_region(code: str, timeout: int = 8) -> Optional[str]:
    """抓单只股票的「所属地域」（company.html 服务端渲染）。"""
    h = _get(f"https://basic.10jqka.com.cn/{code}/company.html", timeout)
    if h is None:
        return None
    m = REGION_RE.search(h)
    return m.group(1).strip() if m else ""


def fetch_stock(code: str) -> Optional[Dict[str, Any]]:
    """一只股票一次拿全：概念 + 地域。任一失败返回 None（下次重试）。"""
    concepts = fetch_concepts(code)
    if concepts is None:
        return None
    region = fetch_region(code)
    if region is None:
        return None
    return {"c": concepts, "r": region}


def build_members(sc: Dict[str, Any]) -> Dict[str, Any]:
    """概念 → 成分（只保留 chain_map 里用到的标签及别名）。"""
    alias = {
        "人形机器人": "人形机器人", "机器人概念": "机器人概念", "具身智能": "人形机器人",
        "减速器": "减速器", "执行器": "机器人概念", "PCB": "PCB概念", "PCB概念": "PCB概念",
        "CPO": "共封装光学(CPO)", "IDC": "数据中心(AIDC)", "液冷": "液冷服务器",
        "先进封装": "先进封装", "存储芯片": "存储芯片", "稀土永磁": "稀土永磁",
        "磁材": "稀土永磁", "算力租赁": "算力租赁", "多模态": "多模态AI",
        "铜缆高速连接": "铜缆高速连接", "自动化设备": "自动化装备",
    }
    tags: List[str] = []
    for spec in (CONFIG.get("chain_map") or {}).values():
        for segs in (spec or {}).values():
            for seg in segs or []:
                tags.extend(seg.get("tags") or [])
    want = {alias.get(t, t) for t in set(tags)}

    inv: Dict[str, set] = {}
    for code, item in (sc.get("data") or {}).items():
        names = item.get("c") if isinstance(item, dict) else item
        for n in names or []:
            if n in want:
                inv.setdefault(n, set()).add(str(code).zfill(6))
    members = {f"THSR_{n}": {"name": n, "codes": sorted(v)} for n, v in inv.items() if v}
    return members


def build_regions(sc: Dict[str, Any]) -> Dict[str, Any]:
    """地域 → 成分（**全量**，替代概念页 5 页上限的地域抓法）。"""
    inv: Dict[str, set] = {}
    for code, item in (sc.get("data") or {}).items():
        if not isinstance(item, dict):
            continue
        r = (item.get("r") or "").strip()
        if r:
            inv.setdefault(r, set()).add(str(code).zfill(6))
    return {k: {"name": k, "codes": sorted(v)} for k, v in inv.items()}


def fetch_item(code: str, existing: Any) -> Optional[Dict[str, Any]]:
    """按已有缓存决定抓什么：无缓存→概念+地域；旧 list→补地域；dict 但缺地域→只补地域。"""
    if isinstance(existing, dict):
        if (existing.get("r") or "").strip():
            return existing
        r = fetch_region(code)          # 概念已有，只缺地域
        if r is None:
            return None
        existing["r"] = r
        return existing
    if isinstance(existing, list):          # 旧格式：只有概念
        r = fetch_region(code)
        return None if r is None else {"c": existing, "r": r}
    return fetch_stock(code)


def main(limit: int = 0, build_only: bool = False, sleep: float = 0.12,
         workers: int = 1) -> int:
    sc = load_sc()
    data = sc.setdefault("data", {})
    if build_only:
        members = build_members(sc)
        regions = build_regions(sc)
        write_members(members, regions)
        print(f"[ths_rev] build 完成：概念 {len(members)} 个｜地域 {len(regions)} 个"
              f"（已抓 {len(data)} 只股票）")
        return 0

    codes = universe()
    todo = [c for c in codes
            if not (isinstance(data.get(c), dict) and (data.get(c).get("r") or "").strip())]
    if limit:
        todo = todo[:limit]
    print(f"[ths_rev] 股票池 {len(codes)}｜已完整 {len([1 for v in data.values() if isinstance(v, dict)])}"
          f"｜本轮抓 {len(todo)}｜并发 {workers}")
    ok = fail = 0

    if workers > 1:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(fetch_item, c, data.get(c)): c for c in todo}
            for i, fu in enumerate(as_completed(futs), 1):
                c = futs[fu]
                try:
                    item = fu.result()
                except Exception:  # noqa: BLE001
                    item = None
                if item is None:
                    fail += 1
                else:
                    data[c] = item
                    ok += 1
                if i % 50 == 0:
                    save_sc(sc)
                    print(f"[ths_rev] {i}/{len(todo)} ok={ok} fail={fail} 已存 {len(data)}", flush=True)
    else:
        for i, c in enumerate(todo, 1):
            item = fetch_item(c, data.get(c))
            if item is None:
                fail += 1
            else:
                data[c] = item
                ok += 1
            if i % 20 == 0:          # 小批次落盘，避免中断丢进度
                save_sc(sc)
                print(f"[ths_rev] {i}/{len(todo)} ok={ok} fail={fail} 已存 {len(data)}", flush=True)
            time.sleep(sleep)

    save_sc(sc)
    members = build_members(sc)
    regions = build_regions(sc)
    write_members(members, regions)
    print(f"[ths_rev] 结束：本轮 ok={ok} fail={fail}；累计 {len(data)}/{len(codes)}；"
          f"反推概念 {len(members)} 个｜地域 {len(regions)} 个")
    return 0


def write_members(members: Dict[str, Any], regions: Optional[Dict[str, Any]] = None) -> None:
    old = {}
    if os.path.exists(MEM_PATH):
        try:
            old = json.loads(open(MEM_PATH, encoding="utf-8").read())
        except Exception:  # noqa: BLE001
            old = {}
    payload = {"fetched": time.strftime("%Y%m%d"), "source": "ths_rev",
               "members": members or (old.get("members") or {}),
               "unresolved": old.get("unresolved") or [],
               "regions": (regions if regions else (old.get("regions") or {}))}
    io.open(MEM_PATH, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    lim = 0
    if "--limit" in sys.argv:
        i = sys.argv.index("--limit")
        if i + 1 < len(sys.argv):
            lim = int(sys.argv[i + 1])
    wk = 1
    if "--workers" in sys.argv:
        i = sys.argv.index("--workers")
        if i + 1 < len(sys.argv):
            wk = max(1, int(sys.argv[i + 1]))
    sys.exit(main(limit=lim, build_only="--build" in sys.argv, workers=wk))
