# -*- coding: utf-8 -*-
"""复盘用的「题材命名族」与「概念→行业落点」聚合。

解决两个复盘痛点：
    ① 只有 chain_map 里配过的链才有上下游，**没配过的热点（华为概念、化工…）就消失了**
    ② 「羊字辈 / 金字辈」这类**名称梗炒作**没有结构化输出

设计原则
--------
* **纯函数**，不取数（输入都是当日涨停股的行 dict），便于测试；
* 名称族只做**可解释的字面聚合**（末尾同字 / 涨停理由里自述的「X字辈」），
  不猜测语义；
* 概念落点只输出**事实分布**（该概念涨停股落在哪些 THS 三级行业），
  不强行贴上下游标签——是否产业链驱动由「一级行业集中度」判定并给出阈值。
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

MEME_RE = re.compile(r"[“\"「'（(]?\s*([\u4e00-\u9fa5A-Za-z0-9])\s*[”\"」'）)]?\s*(字辈|字头|系)")

# 「字辈」只认市场真在炒的字：生肖 12 + 常见题材字（避免"股份/科技/集团/电子"这种公司后缀噪声）
MEME_CHARS = set("鼠牛虎兔龙蛇马羊猴鸡狗猪金木水火土") | set("华中国科新大东西南北")

# 谐音字辈：A 股"X字辈"多按**同音/近音**归族（羊字辈＝羊/阳/洋/襄/扬；金字辈＝金/今/津/锦/进/晋）
HOMOPHONE = {
    "羊": "羊阳洋襄扬",
    "金": "金今津锦进晋",
}


def name_families(rows: Sequence[Dict], min_n: int = 3,
                  meme_chars: Optional[set] = None,
                  homophone: bool = True) -> List[Tuple[str, List[str]]]:
    """名称族：① 涨停理由里自述的「X字辈」② 名称末尾**题材字** ③ **谐音字辈**。

    rows 需含 `name`，可选 `reason`。返回 [(标签, ['名称(代码)', ...]), ...]，按家数降序。
    尾字只认 `MEME_CHARS`（生肖 + 常见题材字），避免"股份/科技/集团/电子"这种公司后缀噪声；
    谐音字辈用于「羊字辈＝羊/阳/洋/襄/扬」「金字辈＝金/今/津/锦/进/晋」这类市场俗称。
    """
    chars = MEME_CHARS if meme_chars is None else set(meme_chars)
    fam: Dict[str, List[str]] = {}
    for r in rows:
        nm = str(r.get("name") or "").strip()
        if not nm:
            continue
        tag = "%s(%s)" % (nm, r.get("code") or "")
        # ① 理由自述（支持 "羊"字辈 / 「羊」字辈 / 羊字辈 三种写法）
        rs = str(r.get("reason") or "")
        m = MEME_RE.search(rs)
        if m:
            fam.setdefault(m.group(1) + m.group(2), []).append(tag)
        # ② 名称末尾题材字（白名单内）
        if len(nm) >= 2 and nm[-1] in chars:
            fam.setdefault("尾字·" + nm[-1], []).append(tag)
    # ③ 谐音字辈（名称中**包含**同音字即可，不要求结尾）
    if homophone:
        for canon, group in HOMOPHONE.items():
            hits = ["%s(%s)" % (str(r.get("name") or "").strip(), r.get("code") or "")
                    for r in rows
                    if any(c in str(r.get("name") or "") for c in group)]
            if len(set(hits)) >= min_n:
                fam.setdefault(canon + "字辈(谐音)", []).extend(hits)
    out = [(k, sorted(set(v))) for k, v in fam.items() if len(set(v)) >= min_n]
    out.sort(key=lambda kv: (-len(kv[1]), kv[0]))
    return out


def concept_landing(rows: Sequence[Dict], concept_of: Dict[str, List[str]],
                    min_n: int = 5, top: int = 3) -> List[Dict]:
    """对「涨停家数 ≥ min_n」的概念，给出行业落点与代表股（数据驱动，不预设链）。

    参数
    ----
    rows       : 涨停股行（含 code/name/h1/h3）
    concept_of : {code: [概念名, ...]}（THS 反查缓存）
    返回       : [{concept, n, ratio_h1, driver, h1_top, h3_top, reps}, ...]
    """
    info = {str(r.get("code")): r for r in rows}
    hits: Dict[str, List[str]] = {}
    for c in info:
        for n in concept_of.get(c) or []:
            hits.setdefault(n, []).append(c)
    out: List[Dict] = []
    for n, codes in hits.items():
        if len(codes) < min_n:
            continue
        h1 = Counter(info[c].get("h1") or "未分类" for c in codes)
        h3 = Counter(info[c].get("h3") or "未分类" for c in codes)
        total = len(codes)
        top2 = h1.most_common(2)
        cover = sum(v for _, v in top2) / total if total else 0
        out.append({
            "concept": n, "n": total,
            "h1_top": top2,
            "h3_top": h3.most_common(4),
            "h1_cover": cover,
            # 一级行业集中度 ≥60% 视为「产业链/行业驱动」，否则是「跨行业标签」
            "driver": "产业链驱动" if cover >= 0.60 else "跨行业标签",
            "reps": ["%s %s" % (info[c].get("name"), c) for c in codes[:5]],
        })
    out.sort(key=lambda d: (-d["n"], d["concept"]))
    return out


def format_landing(d: Dict, indent: str = "     ") -> List[str]:
    """把一条 concept_landing 结果格式化成 2~3 行文本。"""
    h1 = "、".join("%s %d" % (k, v) for k, v in d["h1_top"])
    h3 = "、".join("%s %d" % (k, v) for k, v in d["h3_top"])
    return [
        "%s【%s】涨停 %d 家｜%s（一级行业集中度 %.0f%%）" % (indent, d["concept"], d["n"],
                                                    d["driver"], 100 * d["h1_cover"]),
        "%s   一级：%s" % (indent, h1 or "-"),
        "%s   三级：%s" % (indent, h3 or "-"),
        "%s   代表：%s" % (indent, "、".join(d["reps"]) or "-"),
    ]
