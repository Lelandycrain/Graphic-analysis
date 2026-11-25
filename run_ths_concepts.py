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


def fetch_concepts(code: str, timeout: int = 8) -> Optional[List[str]]:
    """抓单只股票的概念名列表；失败返回 None（不写入缓存，下次重试）。"""
    try:
        r = requests.get(f"https://basic.10jqka.com.cn/{code}/concept.html",
                         headers=UA, timeout=timeout)
        if r.status_code != 200:
            return None
        r.encoding = "gbk"
        names = [m[1].strip() for m in GN_RE.findall(r.text)]
        return list(dict.fromkeys(n for n in names if n))
    except Exception:  # noqa: BLE001
        return None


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
    for code, names in (sc.get("data") or {}).items():
        for n in names or []:
            if n in want:
                inv.setdefault(n, set()).add(str(code).zfill(6))
    members = {f"THSR_{n}": {"name": n, "codes": sorted(v)} for n, v in inv.items() if v}
    return members


def main(limit: int = 0, build_only: bool = False, sleep: float = 0.12,
         workers: int = 1) -> int:
    sc = load_sc()
    data = sc.setdefault("data", {})
    if build_only:
        members = build_members(sc)
        write_members(members)
        print(f"[ths_rev] build 完成：{len(members)} 个概念（已抓 {len(data)} 只股票）")
        return 0

    codes = universe()
    todo = [c for c in codes if c not in data]
    if limit:
        todo = todo[:limit]
    print(f"[ths_rev] 股票池 {len(codes)}｜已缓存 {len(data)}｜本轮抓 {len(todo)}｜并发 {workers}")
    ok = fail = 0

    if workers > 1:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(fetch_concepts, c): c for c in todo}
            for i, fu in enumerate(as_completed(futs), 1):
                c = futs[fu]
                try:
                    names = fu.result()
                except Exception:  # noqa: BLE001
                    names = None
                if names is None:
                    fail += 1
                else:
                    data[c] = names
                    ok += 1
                if i % 50 == 0:
                    save_sc(sc)
                    print(f"[ths_rev] {i}/{len(todo)} ok={ok} fail={fail} 已存 {len(data)}", flush=True)
    else:
        for i, c in enumerate(todo, 1):
            names = fetch_concepts(c)
            if names is None:
                fail += 1
            else:
                data[c] = names
                ok += 1
            if i % 20 == 0:          # 小批次落盘，避免中断丢进度
                save_sc(sc)
                print(f"[ths_rev] {i}/{len(todo)} ok={ok} fail={fail} 已存 {len(data)}", flush=True)
            time.sleep(sleep)

    save_sc(sc)
    members = build_members(sc)
    write_members(members)
    print(f"[ths_rev] 结束：本轮 ok={ok} fail={fail}；累计 {len(data)}/{len(codes)}；"
          f"反推概念 {len(members)} 个")
    return 0


def write_members(members: Dict[str, Any]) -> None:
    old = {}
    if os.path.exists(MEM_PATH):
        try:
            old = json.loads(open(MEM_PATH, encoding="utf-8").read())
        except Exception:  # noqa: BLE001
            old = {}
    payload = {"fetched": time.strftime("%Y%m%d"), "source": "ths_rev",
               "members": members or (old.get("members") or {}),
               "unresolved": old.get("unresolved") or [],
               "regions": old.get("regions") or {}}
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
