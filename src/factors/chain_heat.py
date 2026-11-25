"""产业链传导定位（I5 补充）：当日涨停池 × 概念成分 → 环节强度。

[回答什么问题]
    科技风口来了，资金是在「下游点火」还是已经走到「上游瓶颈」？
    —— 用**当日真实数据**算每个环节的强度，而不是靠研报叙事。

[为什么只做归因、不做信号]
    I1 专项已实测：产业链景气（价格/库存四象限）对未来收益**无解释力**
    （IC +0.031、tight vs glut t=-0.37）。所以本模块输出的是**定位描述**，
    不进打分、不进仓位。

[输入]
    theme      链名（config/chain_map.yaml 的 key，如 "机器人"）
    zt_rows    涨停池行（至少含 code；可选 name/lbc）
    members    概念成分 {key 或 name: {"name":..., "codes":[...]}}
    chain      可显式传入链结构（缺省从 config 读）
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from src.config import CONFIG

logger = logging.getLogger(__name__)

ROLE_CN = {"downstream": "下游", "midstream": "中游", "upstream": "上游",
           "supporting": "配套"}
ROLE_ORDER = ("downstream", "midstream", "upstream", "supporting")


def load_chain_map(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """读产业链图谱（config.chain_map；缺省返回空）。"""
    cfg = config or CONFIG
    return dict((cfg.get("chain_map") or {}))


def list_themes(config: Optional[Mapping[str, Any]] = None) -> List[str]:
    return list(load_chain_map(config).keys())


CACHE = os.path.join("data", "cache", "chain_members.json")


def load_cached_members(path: str = CACHE) -> Dict[str, Any]:
    """读 run_chain_fetch.py 抓的概念成分缓存（不存在则返回空）。

    返回 {**members, "_meta": {"fetched":..., "unresolved":[...]}}，
    调用方可直接把它合并进日报的 members。
    """
    try:
        payload = json.loads(open(path, encoding="utf-8").read())
    except Exception:  # noqa: BLE001
        return {}
    out = dict(payload.get("members") or {})
    out["_meta"] = {"fetched": payload.get("fetched"),
                    "unresolved": payload.get("unresolved") or []}
    return out


def merge_members(members: Mapping[str, Any],
                  cached: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """把概念成分（日报抓的）× 链成分缓存合并；同名以缓存为准（缓存按标签抓得更全）。"""
    out: Dict[str, Any] = dict(cached or {})
    out.pop("_meta", None)
    for k, v in (members or {}).items():
        out.setdefault(k, v)
    if cached and cached.get("_meta"):
        out["_meta"] = cached["_meta"]
    return out


def _norm(code: Any) -> str:
    return str(code).strip().zfill(6)


def _members_of(members: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """统一两种 members 形态为 {key|name: {key, name, codes}}。"""
    out: Dict[str, Dict[str, Any]] = {}
    for key, val in (members or {}).items():
        if isinstance(val, Mapping):
            name = str(val.get("name") or key)
            codes = {_norm(c) for c in (val.get("codes") or [])}
        else:
            name = str(key)
            codes = {_norm(c) for c in (val or [])}
        item = {"key": key, "name": name, "codes": codes}
        out[key] = item
        out.setdefault(name, item)
    return out


def _match_tags(tags: Sequence[str],
                index: Mapping[str, Dict[str, Any]]) -> Dict[str, Any]:
    """按 key 精确 → name 精确 → name 包含（≥3 字）匹配，返回 codes/matched/missing。"""
    codes: set = set()
    matched: List[str] = []
    missing: List[str] = []
    names = list({v["name"] for v in index.values()})
    for t in tags or []:
        m = index.get(t)
        if m:
            codes |= m["codes"]
            matched.append(t)
            continue
        hit = [n for n in names if n == t] or [n for n in names if len(t) >= 3 and t in n]
        if hit:
            for n in hit:
                codes |= index[n]["codes"]
            matched.append(f"{t}→{hit[0]}" + ("*" if len(hit) > 1 else ""))
        else:
            missing.append(t)
    return {"codes": codes, "matched": matched, "missing": missing}


def _is_upstream(role: str) -> bool:
    return role == "upstream"


def chain_strength(theme: str,
                   zt_rows: Iterable[Mapping[str, Any]],
                   members: Mapping[str, Any],
                   chain: Optional[Mapping[str, Any]] = None,
                   config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """算一条链各环节的当日强度（涨停家数 / 占成分比 / 占链比 / 最高板 / 代表股）。"""
    cmap = dict(chain) if chain is not None else load_chain_map(config)
    if theme not in cmap:
        return {"theme": theme, "error": f"chain_map 无此主题（可选：{list(cmap)[:6]}）"}
    spec = cmap[theme] or {}
    index = _members_of(members)

    zt_map: Dict[str, Dict[str, Any]] = {}
    for r in zt_rows or []:
        c = _norm(r.get("code") or r.get("代码") or "")
        if not c or c == "000000":
            continue
        zt_map[c] = {"code": c, "name": r.get("name") or r.get("名称") or "",
                     "lbc": int(r.get("lbc") or r.get("连板数") or 1)}

    rows: List[Dict[str, Any]] = []
    theme_codes: set = set()
    for role in ROLE_ORDER:
        for seg in (spec.get(role) or []):
            tags = list(seg.get("tags") or [])
            m = _match_tags(tags, index)
            seg_codes = m["codes"]
            theme_codes |= seg_codes
            hit = sorted(((zt_map[c]["lbc"], c, zt_map[c]["name"])
                          for c in (set(zt_map) & seg_codes)), reverse=True)
            rows.append({
                "role": role, "role_cn": ROLE_CN.get(role, role),
                "segment": seg.get("name") or "/".join(tags[:2]),
                "tags": tags, "matched": m["matched"], "missing_tags": m["missing"],
                "n_member": len(seg_codes), "n_zt": len(hit),
                "ratio_of_member": (len(hit) / len(seg_codes)) if seg_codes else None,
                "max_board": (hit[0][0] if hit else 0),
                "bottleneck": bool(len(hit) >= 2 and _is_upstream(role)),
                "reps": [f"{c} {n}({b}板)" if b > 1 else f"{c} {n}" for b, c, n in hit[:3]],
                "codes": sorted(c for _, c, _ in hit),
            })

    n_theme_zt = len(set(zt_map) & theme_codes)
    for r in rows:
        r["share_of_chain"] = (r["n_zt"] / n_theme_zt) if n_theme_zt else None

    started = [r for r in rows if r["n_zt"] > 0]
    idle = [r for r in rows if r["n_zt"] == 0]
    by_n = sorted(rows, key=lambda r: (-r["n_zt"], -(r["ratio_of_member"] or 0)))
    by_ratio = sorted(started, key=lambda r: -(r["ratio_of_member"] or 0))
    position = "none"
    if started:
        second = started[1]["n_zt"] if len(started) > 1 else 1
        position = by_n[0]["role"] if by_n[0]["n_zt"] >= 2 * max(1, second) else "mixed"
    return {
        "theme": theme,
        "n_chain_zt": n_theme_zt,
        "n_member_union": len(theme_codes),
        "ratio_of_zt": (n_theme_zt / len(zt_map)) if zt_map else None,
        "rows": rows,
        "ignition": by_n[0]["segment"] if started else None,
        "strongest_ratio": by_ratio[0]["segment"] if by_ratio else None,
        "bottleneck": [r["segment"] for r in rows if r["bottleneck"]],
        "idle": [f"{r['role_cn']}·{r['segment']}" for r in idle],
        "position": position,
        "missing_tags": sorted({t for r in rows for t in r["missing_tags"]}),
    }


def format_chain_line(res: Mapping[str, Any], top: int = 6) -> str:
    """日报一行：产业链环节强度。"""
    if not res or res.get("error"):
        return "I5 产业链: " + (res.get("error") if res else "无数据")
    head = (f"I5 产业链[{res.get('theme')}]: 链内涨停 {res.get('n_chain_zt')} 家"
            f"（占全场 {(res.get('ratio_of_zt') or 0):.0%}）｜位置 "
            f"{ROLE_CN.get(res.get('position'), res.get('position'))}")
    parts = []
    for r in res["rows"][:top]:
        if r["n_zt"] == 0:
            continue
        parts.append(f"{r['role_cn']}·{r['segment']} {r['n_zt']}"
                     + (f"({r['ratio_of_member']:.0%})" if r["ratio_of_member"] else ""))
    tail = " ｜ ".join(parts) if parts else "全链无涨停（未启动）"
    extra = []
    if res.get("bottleneck"):
        extra.append("上游有量: " + "、".join(res["bottleneck"]))
    if res.get("idle"):
        extra.append("未启动: " + "、".join(res["idle"][:3]))
    return head + "｜" + tail + ("｜" + "｜".join(extra) if extra else "")


def pick_active_theme(zt_rows: Iterable[Mapping[str, Any]],
                      members: Mapping[str, Any],
                      config: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    """按「链内涨停数」选出当日最活跃的主题（日报自动选题用）。"""
    best, best_n = None, -1
    for t in list_themes(config):
        r = chain_strength(t, zt_rows, members, config=config)
        n = int(r.get("n_chain_zt") or 0)
        if n > best_n:
            best, best_n = t, n
    return best if best_n > 0 else None
