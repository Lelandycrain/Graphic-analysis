"""抓取 chain_map 中所有概念标签的成分股，缓存到 data/cache/chain_members.json。

用法：
    py run_chain_fetch.py                # auto：东财 → 同花顺 → 新浪（依次降级）
    py run_chain_fetch.py --source em    # 只用东财（概念最准）
    py run_chain_fetch.py --source ths   # 只用同花顺（概念 361/行业 140，最接近交易 App 口径）
    py run_chain_fetch.py --source sina  # 只用新浪（172 个概念，覆盖窄，仅兜底）

产物：{"fetched": "YYYYMMDD", "source": "em|ths|sina",
       "members": {BK/THS节点: {"name":..., "codes":[...]}, ...},
       "unresolved": [标签, ...]}

说明：
  · 东财走 clist（fs=m:90+t:3 概念列表 → b:BK 成分），单页上限 100，需翻页；
  · 同花顺走 q.10jqka.com.cn：列表页（gn/thshy/dy）+ 详情页 `/detail/code/{c}/page/{p}/`
    （服务端渲染、每页 20 行、**不需要 v cookie**）；命名与东财不同，靠 `THS_ALIAS` 别名对齐；
  · 新浪走 newFLJK.php?param=class + Market_Center.getHQNodeData（GBK），仅最后兜底；
  · 全部失败且已有缓存 → **不覆盖**，返回码 2；
  · 覆盖率由 `chain_heat.tag_coverage()` 判断（≥50% 用概念口径，否则行业兜底）。
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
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


# ---------------- 同花顺（THS）：最接近交易 App 口径 ----------------
THS_UA = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
          "Referer": "https://q.10jqka.com.cn/"}
THS_LISTS = {"concept": ("https://q.10jqka.com.cn/gn/", "gn"),
             "industry": ("https://q.10jqka.com.cn/thshy/", "thshy"),
             "region": ("https://q.10jqka.com.cn/dy/", "dy")}
THS_DETAIL = {"gn": "https://q.10jqka.com.cn/gn/detail/code/{c}/page/{p}/",
              "thshy": "https://q.10jqka.com.cn/thshy/detail/code/{c}/page/{p}/",
              "dy": "https://q.10jqka.com.cn/dy/detail/code/{c}/page/{p}/"}
KIND2SEG = {"concept": "gn", "industry": "thshy", "region": "dy"}
# THS 概念命名与东财不同 → 别名（只放明确等价的）
THS_ALIAS = {"具身智能": "人形机器人", "磁材": "稀土永磁", "PCB": "PCB概念",
             "CPO": "共封装光学(CPO)", "IDC": "数据中心(AIDC)", "液冷": "液冷服务器",
             "多模态": "多模态AI", "力传感器": "传感器", "六维力": "传感器",
             "无框力矩电机": "电机Ⅲ", "空心杯电机": "电机Ⅲ",
             # 以下为 2026-11 实测 THS 概念库命名对齐（均已在 ths_stock_concepts 中核实存在）
             "光模块": "共封装光学(CPO)", "光通信": "共封装光学(CPO)",
             "服务器": "数据中心(AIDC)", "交换机": "数据中心(AIDC)",
             "HBM": "先进封装", "CoWoS": "先进封装",
             "CCL": "PCB概念", "覆铜板": "PCB概念", "电子布": "PCB概念",
             "变压器": "电网设备", "数据中心电源": "其他电源设备Ⅲ",
             "备用电源": "其他电源设备Ⅲ", "特种钢": "特钢概念",
             "大模型": "AIGC概念", "具身智能模型": "人形机器人",
             "工业机器人": "机器人概念"}


def parse_ths_list(html: str, seg: str) -> Dict[str, str]:
    """THS 列表页 → {名称: 代码}（纯函数，便于测试）。"""
    pairs = re.findall(rf'/{seg}/detail/code/(\d+)/?"[^>]*>([^<]{{1,20}})<', html or "")
    return {n: c for c, n in pairs}


def parse_ths_members(html: str) -> List[str]:
    """THS 详情页 → 成分代码列表（去处重；页面每行有代码格与名称格）。"""
    raw = re.findall(r'http://stockpage\.10jqka\.com\.cn/(\d{6})/', html or "")
    seen, out = set(), []
    for c in raw:
        c = c.zfill(6)
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def ths_get(u: str) -> str:
    r = requests.get(u, headers=THS_UA, timeout=8)
    r.encoding = "gbk"
    return r.text


def ths_boards() -> Dict[str, Dict[str, str]]:
    """三类板块：{kind: {名称: 代码}}。"""
    return {k: parse_ths_list(ths_get(u), seg) for k, (u, seg) in THS_LISTS.items()}


def ths_members(kind: str, code: str, max_page: int = 5) -> List[str]:
    """抓 THS 板块成分（详情页服务端翻页）。

    ⚠️ 未登录时详情页**最多 5 页**（实测 page6+ 返回 0 行），且每页行数不固定（10 或 20），
    因此成分可能不全（概念 ≤100 只、地域 ≤100 只）→ 比例类指标是**下界**。
    终止条件用"本页没有新增代码"，而不是"少于 20 行"（否则 10 行/页的板块会被截断）。
    """
    tpl = THS_DETAIL[KIND2SEG.get(kind, kind)]
    seen: set = set()
    out: List[str] = []
    for p in range(1, max_page + 1):
        try:
            rows = parse_ths_members(ths_get(tpl.format(c=code, p=p)))
        except Exception:  # noqa: BLE001
            break
        new = [c for c in rows if c not in seen]
        if not new:
            break
        seen.update(new)
        out.extend(new)
        time.sleep(0.12)
    return out


def fetch_hithink(tags: List[str]) -> tuple:
    """官方 API：概念目录 → 逐板块成分（**全量，无 5 页截断**）。

    返回 (members, unresolved, resolved)；与 fetch_ths 同构，可直接替换。
    """
    from src.data import hithink as H

    if not H.enabled():
        print("[chain] 官方 API 未配置 Key → 跳过")
        return {}, list(tags), {}
    cat = H.index_catalog("cn_concept")
    allb = {x.get("name"): x.get("thscode") for x in cat if x.get("name")}
    print(f"[chain] 官方概念目录 {len(allb)} 个")
    members: Dict[str, Any] = {}
    unresolved: List[str] = []
    resolved: Dict[str, str] = {}
    for t in tags:
        name = THS_ALIAS.get(t, t)
        code = allb.get(name)
        if not code:
            cand = [n for n in allb if len(name) >= 2 and (name in n or n in name)]
            if cand:
                name, code = cand[0], allb[cand[0]]
        if not code:
            unresolved.append(t)
            continue
        try:
            item = H.index_constituents(code)
        except Exception as e:  # noqa: BLE001
            print(f"[chain] 官方 {t}({code}) 失败: {type(e).__name__}")
            unresolved.append(t)
            continue
        codes = [str(x.get("ticker") or "").zfill(6) for x in item if x.get("ticker")]
        codes = [c for c in codes if c and c != "000000"]
        if codes:
            members["HITHINK" + str(code).split(".")[0]] = {"name": name, "codes": codes}
            resolved[t] = name
            print(f"[chain] 官方 {t} -> {name}({code}) 成分 {len(codes)}")
        else:
            unresolved.append(t)
        time.sleep(0.05)
    return members, unresolved, resolved


def fetch_ths(tags: List[str]) -> tuple:
    """返回 (members, unresolved, resolved)。"""
    boards = ths_boards()
    allb: Dict[str, tuple] = {}
    for kind, mp in boards.items():
        for n, c in mp.items():
            allb.setdefault(n, (kind, c))
    print(f"[chain] THS 概念 {len(boards.get('concept', {}))}｜行业 "
          f"{len(boards.get('industry', {}))}｜地域 {len(boards.get('region', {}))}")
    members: Dict[str, Any] = {}
    unresolved: List[str] = []
    resolved: Dict[str, str] = {}
    for t in tags:
        name = THS_ALIAS.get(t, t)
        hit = allb.get(name)
        if not hit:
            cand = [n for n in allb if len(name) >= 2 and (name in n or n in name)]
            hit = allb.get(cand[0]) if cand else None
            if cand:
                name = cand[0]
        if not hit:
            unresolved.append(t)
            continue
        kind, code = hit
        try:
            codes = ths_members(kind, code)
        except Exception as e:  # noqa: BLE001
            print(f"[chain] THS {t}({code}) 失败: {type(e).__name__}")
            unresolved.append(t)
            continue
        if codes:
            members[f"THS{code}"] = {"name": name, "codes": codes}
            resolved[t] = name
            print(f"[chain] THS {t} -> {name}({code}) 成分 {len(codes)}")
        else:
            unresolved.append(t)
        time.sleep(0.15)
    return members, unresolved, resolved
SINA_UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
SINA_CLASS = "https://vip.stock.finance.sina.com.cn/q/view/newFLJK.php?param=class"
SINA_NODE = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.getHQNodeData?page={p}&num=100&sort=symbol&asc=1&node={node}")
# 新浪概念命名与东财不同 → 别名表（只放确定等价的；未列出的一律记 unresolved）
SINA_ALIAS = {"人形机器人": "机器人概念", "具身智能": "机器人概念",
              "机器人概念": "机器人概念"}


def sina_text(url: str) -> str:
    r = requests.get(url, headers=SINA_UA, timeout=10)
    r.encoding = "gbk"
    return r.text


def parse_sina_class(txt: str) -> Dict[str, str]:
    """解析 'var S_Finance_bankuai_class = {...};' → {名称: 节点}（纯函数，便于测试）。"""
    m = re.search(r"=\s*(\{.*\})", txt or "", re.S)
    if not m:
        return {}
    try:
        d = json.loads(m.group(1).rstrip(";"))
    except Exception:  # noqa: BLE001
        return {}
    out: Dict[str, str] = {}
    for node, v in d.items():
        parts = str(v).split(",")
        if len(parts) >= 2:
            out[parts[1]] = node
    return out


def sina_concepts() -> Dict[str, str]:
    """新浪概念：{概念名: 节点名}（如 {机器人概念: gn_zjqrgn}）。"""
    return parse_sina_class(sina_text(SINA_CLASS))


def sina_members(node: str, max_page: int = 8) -> List[str]:
    codes: List[str] = []
    for p in range(1, max_page + 1):
        txt = sina_text(SINA_NODE.format(p=p, node=node))
        try:
            rows = json.loads(txt or "[]")
        except Exception:  # noqa: BLE001
            break
        if not rows:
            break
        codes += [str(x.get("code")).zfill(6) for x in rows if x.get("code")]
        if len(rows) < 100:
            break
    return codes


def fetch_sina(tags: List[str]) -> tuple:
    """返回 (members, unresolved, resolved_map)。"""
    boards = sina_concepts()
    print(f"[chain] 新浪概念 {len(boards)} 个")
    members: Dict[str, Any] = {}
    unresolved: List[str] = []
    resolved: Dict[str, str] = {}
    for t in tags:
        name = SINA_ALIAS.get(t, t)
        node = boards.get(name)
        if not node:
            cand = [n for n in boards if len(name) >= 3 and name in n]
            node = boards.get(cand[0]) if cand else None
            name = cand[0] if cand else name
        if not node:
            unresolved.append(t)
            continue
        try:
            codes = sina_members(node)
        except Exception as e:  # noqa: BLE001
            print(f"[chain] sina {t}({node}) 失败: {type(e).__name__}")
            unresolved.append(t)
            continue
        if codes:
            members[node] = {"name": name, "codes": codes}
            resolved[t] = name
            print(f"[chain] sina {t} -> {name}({node}) 成分 {len(codes)}")
        else:
            unresolved.append(t)
        time.sleep(0.2)
    return members, unresolved, resolved


def fetch_regions() -> Dict[str, Any]:
    """抓 THS 全部地域板块成分（66 个）→ {name: {"name":..., "codes":[...]}}。"""
    boards = parse_ths_list(ths_get(THS_LISTS["region"][0]), THS_LISTS["region"][1])
    print(f"[chain] THS 地域 {len(boards)} 个，开始抓成分")
    out: Dict[str, Any] = {}
    for name, code in boards.items():
        try:
            codes = ths_members("region", code)
        except Exception:  # noqa: BLE001
            continue
        if codes:
            out[name] = {"name": name, "codes": codes}
    print(f"[chain] 地域成分完成：{len(out)} 个板块")
    return out


def main(source: str = "auto", with_regions: bool = False) -> int:
    tags = chain_tags()
    print(f"[chain] chain_map 标签 {len(tags)} 个｜source={source}｜regions={with_regions}")
    members: Dict[str, Any] = {}
    unresolved: List[str] = []
    used = ""

    # ⓿ 官方 API 最优先（概念 390，成分**全量无截断**；需 Key）
    if source in ("auto", "hithink"):
        print("[chain] 首选官方 API（概念目录 + 全量成分）")
        try:
            members, unresolved, _ = fetch_hithink(tags)
            if members:
                used = "hithink"
        except Exception as e:  # noqa: BLE001
            print(f"[chain] 官方 API 失败：{type(e).__name__}")

    # ① 同花顺网页（概念 361 / 行业 140，最接近交易 App；无需 cookie）
    if source in ("auto", "ths") and not members:
        print("[chain] 切同花顺网页（概念 361/行业 140）")
        try:
            members, unresolved, _ = fetch_ths(tags)
            if members:
                used = "ths"
        except Exception as e:  # noqa: BLE001
            print(f"[chain] THS 失败：{type(e).__name__}")

    # ② 东财（概念最全 375，但本机常被拦）
    if (source in ("auto", "em")) and not members:
        print("[chain] 切东财（概念列表 → 成分）")
        try:
            boards = concept_boards()
        except Exception as e:  # noqa: BLE001
            print(f"[chain] 东财板块列表失败（{type(e).__name__}）")
            boards = {}
        if boards:
            used = "em"
            for t in tags:
                bk = KNOWN_BK.get(t) or boards.get(t)
                if not bk:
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
                else:
                    unresolved.append(t)
                time.sleep(0.2)

    # ③ 新浪（仅最后兜底）
    if (source in ("auto", "sina")) and not members:
        print("[chain] 切新浪备选源（概念覆盖窄，仅兜底）")
        try:
            members, unresolved, _ = fetch_sina(tags)
            used = "sina" if members else ""
        except Exception as e:  # noqa: BLE001
            print(f"[chain] 新浪失败：{type(e).__name__}")
            members, unresolved, used = {}, tags, ""

    regions: Dict[str, Any] = {}
    if with_regions:
        try:
            regions = fetch_regions()
        except Exception as e:  # noqa: BLE001
            print(f"[chain] 地域抓取失败：{type(e).__name__}")

    if not members and not regions and os.path.exists(OUT):
        print("[chain] 全部失败 → **保留旧缓存不覆盖**（网络/反爬？稍后重试）")
        return 2
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    old = {}
    if os.path.exists(OUT):
        try:
            old = json.loads(open(OUT, encoding="utf-8").read())
        except Exception:  # noqa: BLE001
            old = {}
    payload = {"fetched": time.strftime("%Y%m%d"), "source": used or "none",
               "members": members or (old.get("members") or {}),
               "unresolved": unresolved or (old.get("unresolved") or []),
               "regions": regions or (old.get("regions") or {})}
    io.open(OUT, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False))
    print(f"[chain] 完成：source={used or 'none'}，概念 {len(payload['members'])} 个，"
          f"地域 {len(payload['regions'])} 个，未解析 {len(payload['unresolved'])} 个 → {OUT}")
    return 0


if __name__ == "__main__":
    src = "auto"
    if "--source" in sys.argv:
        i = sys.argv.index("--source")
        if i + 1 < len(sys.argv):
            src = sys.argv[i + 1]
    reg = "--with-regions" in sys.argv
    sys.exit(main(src, with_regions=reg))
