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
                    "source": payload.get("source"),
                    "unresolved": payload.get("unresolved") or []}
    return out


def merge_members(members: Mapping[str, Any],
                  cached: Optional[Mapping[str, Any]] = None,
                  industry: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """合并三层成员：本地行业（最粗，兜底）< 日报概念 < 链成分缓存（最细，优先）。

    同名 key 以更细的来源为准（缓存 > 日报概念 > 行业）。
    """
    out: Dict[str, Any] = dict(industry or {})
    for k, v in (members or {}).items():
        out.setdefault(k, v)
    for k, v in (cached or {}).items():
        if k.startswith("_"):
            continue
        out[k] = v
    if cached and cached.get("_meta"):
        out["_meta"] = cached["_meta"]
    return out


INDUSTRY_CACHE = os.path.join("data", "cache", "code_industry.json")


def load_industry_members(path: str = INDUSTRY_CACHE) -> Dict[str, Any]:
    """本地行业分类兜底：{行业名: {"name": 行业名, "codes": [...]}}。

    `data/cache/code_industry.json` 形态：{code: [细分行业, 行业, 大类]}。
    作用：**东财概念接口被拦时**，仍能用行业粒度做环节匹配（如 "机器人"、"自动化设备"）；
    行业是互斥分类（见《概念辨析》），比概念粗，匹配不到时按缺失标签如实列出。
    """
    try:
        raw = json.loads(open(path, encoding="utf-8").read())
    except Exception:  # noqa: BLE001
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for code, arr in (raw or {}).items():
        c = _norm(code)
        for name in (arr or []):
            if not name:
                continue
            out.setdefault(str(name), {"name": str(name), "codes": set()})["codes"].add(c)
    return {k: {"name": v["name"], "codes": sorted(v["codes"])} for k, v in out.items()}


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
                   config: Optional[Mapping[str, Any]] = None,
                   zb_rows: Optional[Iterable[Mapping[str, Any]]] = None,
                   tag_field: str = "tags") -> Dict[str, Any]:
    """算一条链各环节的当日强度（涨停 + 炸板）。

    `zb_rows`：炸板池行（同样需 code，可选 name）。
    `tag_field`：
      · "tags"     只用概念标签（最准，但概念不可得时该环节为空）
      · "ind_tags" 只用行业兜底
      · "auto"（推荐）**逐环节**：先用概念标签，匹配不到再用该环节的 ind_tags，
                    每行标注 `source` = concept / industry / none
    """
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

    zb_map: Dict[str, Dict[str, Any]] = {}
    for r in (zb_rows or []):
        c = _norm(r.get("code") or r.get("代码") or "")
        if not c or c == "000000":
            continue
        zb_map[c] = {"code": c, "name": r.get("name") or r.get("名称") or ""}

    rows: List[Dict[str, Any]] = []
    theme_codes: set = set()
    for role in ROLE_ORDER:
        for seg in (spec.get(role) or []):
            if tag_field == "auto":
                tags = list(seg.get("tags") or [])
                src = "concept"
            else:
                tags = list(seg.get(tag_field) or ([] if tag_field != "tags" else seg.get("tags")) or [])
                src = "concept" if tag_field == "tags" else "industry"
            m = _match_tags(tags, index)
            if tag_field == "auto" and not m["codes"]:
                ind = list(seg.get("ind_tags") or [])
                if ind:
                    m = _match_tags(ind, index)
                    src = "industry" if m["codes"] else "none"
                else:
                    src = "none"
            seg_codes = m["codes"]
            theme_codes |= seg_codes
            hit = sorted(((zt_map[c]["lbc"], c, zt_map[c]["name"])
                          for c in (set(zt_map) & seg_codes)), reverse=True)
            zb_hit = sorted((c, zb_map[c]["name"]) for c in (set(zb_map) & seg_codes))
            n_zt, n_zb = len(hit), len(zb_hit)
            rows.append({
                "role": role, "role_cn": ROLE_CN.get(role, role),
                "segment": seg.get("name") or "/".join(tags[:2]),
                "tags": tags, "matched": m["matched"], "missing_tags": m["missing"],
                "source": src if seg_codes else "none",
                "n_member": len(seg_codes), "n_zt": n_zt, "n_zb": n_zb,
                "ratio_of_member": (n_zt / len(seg_codes)) if seg_codes else None,
                "zb_rate": (n_zb / (n_zt + n_zb)) if (n_zt + n_zb) else None,
                "max_board": (hit[0][0] if hit else 0),
                "bottleneck": bool(n_zt >= 2 and _is_upstream(role)),
                "reps": [f"{c} {n}({b}板)" if b > 1 else f"{c} {n}" for b, c, n in hit[:3]],
                "zb_reps": [f"{c} {n}" for c, n in zb_hit[:3]],
                "codes": sorted(c for _, c, _ in hit),
            })

    n_theme_zt = len(set(zt_map) & theme_codes)
    n_theme_zb = len(set(zb_map) & theme_codes)
    for r in rows:
        r["share_of_chain"] = (r["n_zt"] / n_theme_zt) if n_theme_zt else None

    started = [r for r in rows if r["n_zt"] > 0]
    idle = [r for r in rows if (r["n_zt"] + r["n_zb"]) == 0]
    by_n = sorted(rows, key=lambda r: (-r["n_zt"], -(r["ratio_of_member"] or 0)))
    by_ratio = sorted(started, key=lambda r: -(r["ratio_of_member"] or 0))
    position = "none"
    if started:
        second = started[1]["n_zt"] if len(started) > 1 else 1
        position = by_n[0]["role"] if by_n[0]["n_zt"] >= 2 * max(1, second) else "mixed"
    return {
        "theme": theme,
        "n_chain_zt": n_theme_zt,
        "n_chain_zb": n_theme_zb,
        "zb_rate": (n_theme_zb / (n_theme_zt + n_theme_zb)) if (n_theme_zt + n_theme_zb) else None,
        "n_member_union": len(theme_codes),
        "ratio_of_zt": (n_theme_zt / len(zt_map)) if zt_map else None,
        "rows": rows,
        "ignition": by_n[0]["segment"] if started else None,
        "strongest_ratio": by_ratio[0]["segment"] if by_ratio else None,
        "bottleneck": [r["segment"] for r in rows if r["bottleneck"]],
        "idle": [f"{r['role_cn']}·{r['segment']}" for r in idle],
        "position": position,
        "missing_tags": sorted({t for r in rows for t in r["missing_tags"]}),
        "n_concept_seg": sum(1 for r in rows if r.get("source") == "concept"),
        "n_ind_seg": sum(1 for r in rows if r.get("source") == "industry"),
        "n_none_seg": sum(1 for r in rows if r.get("source") == "none"),
    }


def format_chain_line(res: Mapping[str, Any], top: int = 6) -> str:
    """日报一行：产业链环节强度（涨停 + 炸板）。"""
    if not res or res.get("error"):
        return "I5 产业链: " + (res.get("error") if res else "无数据")
    head = (f"I5 产业链[{res.get('theme')}]: 链内涨停 {res.get('n_chain_zt')} 家"
            f"（占全场 {(res.get('ratio_of_zt') or 0):.0%}）"
            f"｜炸板 {res.get('n_chain_zb')}（炸板率 {(res.get('zb_rate') or 0):.0%}）"
            f"｜位置 {ROLE_CN.get(res.get('position'), res.get('position'))}")
    parts = []
    for r in res["rows"][:top]:
        if r["n_zt"] == 0 and r.get("n_zb", 0) == 0:
            continue
        seg = f"{r['role_cn']}·{r['segment']} {r['n_zt']}"
        if r["ratio_of_member"] is not None:
            seg += f"({r['ratio_of_member']:.0%})"
        if r.get("n_zb"):
            seg += f"+炸{r['n_zb']}"
        parts.append(seg)
    tail = " ｜ ".join(parts) if parts else "全链无涨停/炸板（未启动）"
    extra = []
    if res.get("bottleneck"):
        extra.append("上游有量: " + "、".join(res["bottleneck"]))
    if res.get("idle"):
        extra.append("未启动: " + "、".join(res["idle"][:3]))
    return head + "｜" + tail + ("｜" + "｜".join(extra) if extra else "")


def board_heat(members: Mapping[str, Any],
               zt_rows: Iterable[Mapping[str, Any]],
               zb_rows: Optional[Iterable[Mapping[str, Any]]] = None,
               top: int = 5,
               min_member: int = 5) -> List[Dict[str, Any]]:
    """通用板块热度排序（地域板块、行业板块等非产业链场景）。

    按「涨停家数 → 炸板家数 → 涨停占成分比」排序，返回前 top 个板块。
    """
    zt = {_norm(r.get("code") or r.get("代码") or ""): (r.get("name") or r.get("名称") or "")
          for r in (zt_rows or [])}
    zb = {_norm(r.get("code") or r.get("代码") or ""): (r.get("name") or r.get("名称") or "")
          for r in (zb_rows or [])}
    rows: List[Dict[str, Any]] = []
    for key, val in (members or {}).items():
        if str(key).startswith("_"):
            continue
        m = _members_of({key: val})[key]
        codes = m["codes"]
        if len(codes) < min_member:
            continue
        hit = sorted(set(zt) & codes)
        zhit = sorted(set(zb) & codes)
        rows.append({"name": m["name"], "n_member": len(codes),
                     "n_zt": len(hit), "n_zb": len(zhit),
                     "ratio_of_member": (len(hit) / len(codes)) if codes else None,
                     "zb_rate": (len(zhit) / (len(hit) + len(zhit)))
                     if (len(hit) + len(zhit)) else None,
                     "reps": [f"{c} {zt[c]}" for c in hit[:3]]})
    rows.sort(key=lambda r: (-r["n_zt"], -r["n_zb"], -(r["ratio_of_member"] or 0)))
    return rows[:top]


def load_cached_regions(path: str = CACHE) -> Dict[str, Any]:
    """读 run_chain_fetch.py 缓存的**地域板块**成分（payload["regions"]）。"""
    try:
        payload = json.loads(open(path, encoding="utf-8").read())
    except Exception:  # noqa: BLE001
        return {}
    return dict(payload.get("regions") or {})


def format_board_line(rows: Sequence[Mapping[str, Any]], title: str = "I5 地域板块") -> str:
    if not rows:
        return f"{title}: N/A（先跑 `py run_chain_fetch.py --with-regions`）"
    parts = []
    for r in rows:
        if not r["n_zt"] and not r["n_zb"]:
            continue
        parts.append(f"{r['name']} 涨停 {r['n_zt']}"
                     + (f"(/{r['n_member']}={r['ratio_of_member']:.0%})" if r["ratio_of_member"] else "")
                     + (f"+炸{r['n_zb']}" if r["n_zb"] else ""))
    return f"{title}: " + (" ｜ ".join(parts) if parts else "今日无涨停/炸板")


def tag_coverage(members: Mapping[str, Any],
                 config: Optional[Mapping[str, Any]] = None,
                 tag_field: str = "tags") -> float:
    """chain_map 的标签有多少比例能在 members 里匹配到（0~1）。

    用途：决定用「概念口径」还是「行业兜底口径」。
    只有极少数概念可用（如新浪仅 172 个概念、只匹配到 1 个）时，
    概念口径会让绝大多数环节为空 —— 此时应改用行业兜底，并由报告如实标注。
    """
    cmap = load_chain_map(config)
    index = _members_of(members)
    names = list({v["name"] for v in index.values()})
    total = hit = 0
    for spec in cmap.values():
        for segs in (spec or {}).values():
            for seg in segs or []:
                for t in (seg.get(tag_field) or []):
                    total += 1
                    if t in index or any(n == t or (len(t) >= 3 and t in n) for n in names):
                        hit += 1
    return (hit / total) if total else 0.0


def wind_summary(zt_rows: Iterable[Mapping[str, Any]],
                 members: Mapping[str, Any],
                 config: Optional[Mapping[str, Any]] = None,
                 zb_rows: Optional[Iterable[Mapping[str, Any]]] = None,
                 top: int = 3,
                 tag_field: str = "tags") -> Dict[str, Any]:
    """风口分析：按「链内涨停 + 炸板」给各主题排序，输出强度与所处环节。

    返回 {"themes": [{theme, n_zt, n_zb, intensity, ratio_of_zt, zb_rate,
                      position, bottleneck, idle}], "leader": theme|None}
    intensity = n_zt + 0.5 * n_zb（炸板算半份强度：封住是强度、炸板是分歧）
    """
    out: List[Dict[str, Any]] = []
    for t in list_themes(config):
        r = chain_strength(t, zt_rows, members, config=config, zb_rows=zb_rows,
                           tag_field=tag_field)
        if r.get("error"):
            continue
        n_zt, n_zb = int(r.get("n_chain_zt") or 0), int(r.get("n_chain_zb") or 0)
        out.append({"theme": t, "n_zt": n_zt, "n_zb": n_zb,
                    "intensity": n_zt + 0.5 * n_zb,
                    "ratio_of_zt": r.get("ratio_of_zt"),
                    "zb_rate": r.get("zb_rate"),
                    "position": r.get("position"),
                    "bottleneck": r.get("bottleneck") or [],
                    "idle": r.get("idle") or []})
    out.sort(key=lambda x: -x["intensity"])
    return {"themes": out[:top], "leader": (out[0]["theme"] if out and out[0]["intensity"] > 0 else None)}


def format_wind_line(w: Mapping[str, Any]) -> str:
    """日报一行：风口（主题强度排序）。"""
    themes = w.get("themes") or []
    if not themes:
        return "I5 风口: 无（chain_map 未配置或数据缺失）"
    parts = []
    for t in themes:
        if t["intensity"] <= 0:
            continue
        parts.append(f"{t['theme']} 强度 {t['intensity']:.1f}"
                     f"（涨停 {t['n_zt']}+炸板 {t['n_zb']}，位置 "
                     f"{ROLE_CN.get(t['position'], t['position'])}）")
    if not parts:
        return "I5 风口: 今日无链内涨停/炸板"
    return "I5 风口: " + " ｜ ".join(parts)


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
