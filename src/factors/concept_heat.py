"""I2/I5 概念热度：涨停股在概念里的集中度（判断"主线是谁"，替代行业口径）。

[为什么需要]
    2026-11-23 复盘暴露一个口径错误：按**行业**（`hybk`，东财 90 个行业）看是
    "51 个行业、汽车零部件 23 家" → 像"发散"；按**概念**看却是
    "人形机器人 46 家（成分 100 只 → 46% 涨停）、机器人链去重 53/146 = 36%"
    → 高度集中。**行业是客观分类，概念才是炒作的载体**，判断主线必须用概念。

[两个函数]
    concept_hits(zt_codes, members)  → 每个概念的命中数/占比（降序）
    chain_union(zt_codes, members, keys, name) → 多个概念的**去重并集**（如"机器人链"）

[members 形态（两种都支持）]
    {key: {"name": str, "codes": [6 位代码, ...]}}      # 东财 clist 抓下来的形态
    {name: [codes, ...]}                                 # 简写
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)


def _norm(code: Any) -> str:
    return str(code).strip().zfill(6)


def _unpack(key: str, val: Any) -> Dict[str, Any]:
    if isinstance(val, Mapping):
        return {"key": key, "name": str(val.get("name") or key),
                "codes": {_norm(c) for c in (val.get("codes") or [])}}
    return {"key": key, "name": str(key), "codes": {_norm(c) for c in (val or [])}}


def concept_hits(zt_codes: Iterable[Any],
                 members: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """每个概念命中多少只涨停股。返回按命中数降序的列表。

    每项：key / name / n_member / n_zt / ratio_of_zt / ratio_of_member / hit
    """
    zt = {_norm(c) for c in (zt_codes or [])}
    n_zt = len(zt)
    rows: List[Dict[str, Any]] = []
    for key, val in (members or {}).items():
        m = _unpack(key, val)
        hit = sorted(zt & m["codes"])
        if not hit:
            continue
        rows.append({
            "key": m["key"], "name": m["name"],
            "n_member": len(m["codes"]), "n_zt": len(hit),
            "ratio_of_zt": (len(hit) / n_zt) if n_zt else None,
            "ratio_of_member": (len(hit) / len(m["codes"])) if m["codes"] else None,
            "hit": hit,
        })
    rows.sort(key=lambda r: (-r["n_zt"], -(r["ratio_of_member"] or 0)))
    return rows


def chain_union(zt_codes: Iterable[Any],
                members: Mapping[str, Any],
                keys: Optional[Sequence[str]] = None,
                name: str = "链") -> Dict[str, Any]:
    """多个概念的**去重并集**命中（如 机器人链 = 执行器+人形+减速器+物理AI）。

    返回：name / n_zt / ratio_of_zt / n_member / ratio_of_member / hit
    """
    zt = {_norm(c) for c in (zt_codes or [])}
    member_all = set()
    for key in (keys or list((members or {}).keys())):
        if key not in (members or {}):
            continue
        m = _unpack(key, members[key])
        member_all |= m["codes"]
    hit = sorted(zt & member_all)
    return {"name": name, "n_zt": len(hit),
            "ratio_of_zt": (len(hit) / len(zt)) if zt else None,
            "n_member": len(member_all),
            "ratio_of_member": (len(hit) / len(member_all)) if member_all else None,
            "hit": hit}


def format_concept_line(rows: Sequence[Mapping[str, Any]], top: int = 5) -> str:
    """日报一行：概念集中度 Top N。"""
    if not rows:
        return "I2/I5: 概念数据缺失"
    parts = []
    for r in list(rows)[:top]:
        pct = r.get("ratio_of_zt")
        parts.append(f"{r.get('name')} {r.get('n_zt')}家"
                     + ("" if pct is None else f"({pct:.0%})"))
    return "I2/I5: " + " ｜ ".join(parts)
