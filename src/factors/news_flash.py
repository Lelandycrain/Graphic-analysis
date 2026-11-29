# -*- coding: utf-8 -*-
"""官方快讯（news/flash/list）全量入库 + 与「涨停原因」做重要性交叉（v7.16）。

为什么这么用（而不是替代 run_news_red.py）：
    官方快讯**没有 color/level/重要度字段**（实测字段：id/seq/title/summary/tags/
    create_time_ms/update_time_ms/encoded_url/type/pic_url），
    无法像抓取方案那样按「红字」筛。但官方有毫秒时间戳 + 栏目 tags + 稳定契约，
    适合**全量入库**；重要性由我们自己定义 —— 用当日涨停原因里的「催化词组」去交叉。

翻页（实测）：
    seq="0" → 最新 20 条；seq=<本页末条.seq> → 更早的 20 条（0 重复）。
"""
from __future__ import annotations

import io
import json
import os
from collections import Counter
from typing import Any, Dict, Iterable, List, Sequence, Set

NEWS_DIR = os.path.join("data", "cache", "news_flash")
DEFAULT_TAGS = (21103, 21105)

# 涨停原因里常见的“无信息量”词组，交叉时剔除（可扩充）
STOPWORDS: Set[str] = {
    "国企", "国企改革", "央企", "业绩", "业绩增长", "扭亏", "预增", "回购", "增持",
    "中标", "订单", "签约", "合作", "投资", "扩产", "涨价", "提价", "新品", "研发",
    "补贴", "政策", "重组", "并购", "股权激励", "员工持股", "分红", "高送转",
    "摘帽", "变更", "更名", "复牌", "停牌", "解禁", "减持", "司法", "诉讼",
}

SPLIT = ("+", "|", "｜", "、", "，", ",", "；", ";", "／", "/", " ")


def collect(tag_ids: Sequence[int] = DEFAULT_TAGS, max_pages: int = 8,
            min_ms: int | None = None) -> List[Dict[str, Any]]:
    """翻页抓官方快讯（按 id 去重），返回按时间降序的列表。

    min_ms 给了就**只保留该时间之后**的条目，并在整页都更早时停止翻页。
    """
    from src.data import hithink as H

    out: Dict[str, Dict[str, Any]] = {}
    for tag in tag_ids:
        cursor = "0"
        for _ in range(max_pages):
            try:
                page = H.news_flash(tag, cursor)
            except Exception:  # noqa: BLE001
                break
            if not page:
                break
            for x in page:
                ts = int(x.get("create_time_ms") or 0)
                if min_ms and ts < min_ms:
                    continue                       # 逐条过滤（v7.16b：原来整页照收）
                i = str(x.get("id") or x.get("seq") or "")
                if i and i not in out:
                    x = dict(x)
                    x["_tag"] = tag
                    out[i] = x
            oldest = min(int(x.get("create_time_ms") or 0) for x in page)
            if min_ms and oldest < min_ms:
                break
            cursor = str(page[-1].get("seq") or "")
            if not cursor:
                break
    return sorted(out.values(), key=lambda x: -(x.get("create_time_ms") or 0))


def save_daily(items: Iterable[Dict[str, Any]], date: str) -> str:
    """按日入库（jsonl，按 id 去重；多次运行只追加新条目）。"""
    os.makedirs(NEWS_DIR, exist_ok=True)
    p = os.path.join(NEWS_DIR, "news_flash_%s.jsonl" % date)
    have = set()
    if os.path.exists(p):
        try:
            for ln in io.open(p, encoding="utf-8"):
                try:
                    have.add(str(json.loads(ln).get("id")))
                except Exception:  # noqa: BLE001
                    continue
        except Exception:  # noqa: BLE001
            have = set()
    n = 0
    with io.open(p, "a", encoding="utf-8") as f:
        for x in items:
            i = str(x.get("id") or x.get("seq") or "")
            if not i or i in have:
                continue
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
            have.add(i)
            n += 1
    return "%s（新增 %d，累计 %d）" % (p, n, len(have))


def split_reasons(reasons: Iterable[str], min_len: int = 2,
                  drop_stop: bool = True) -> Counter:
    """把涨停原因拆成词组并计数（`"存储设备集采+算力服务+国企"` → 3 个词）。

    分隔符统一由 `_resplit` 处理（`+ | ｜ 、 ， ； ／ / 空格`）；
    半角 `|` 先归一为 `+` 以兼容老格式。
    """
    c = Counter()
    for r in reasons or []:
        for w in _resplit(str(r).replace("|", "+")):
            w = w.strip()
            if len(w) < min_len:
                continue
            if drop_stop and w in STOPWORDS:
                continue
            c[w] += 1
    return c


def _resplit(s: str) -> List[str]:
    out, cur = [], ""
    for ch in s:
        if ch in SPLIT:
            if cur:
                out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


def match(items: Iterable[Dict[str, Any]], keywords: Counter,
          limit: int = 20) -> List[Dict[str, Any]]:
    """用催化词组交叉新闻标题/摘要；得分 = 命中词长加权（越长越具体）。"""
    rows = []
    for x in items or []:
        text = "%s %s" % (x.get("title") or "", x.get("summary") or "")
        hits, score = [], 0
        for kw, cnt in keywords.items():
            if kw and kw in text:
                hits.append("%s×%d" % (kw, cnt))
                score += len(kw) + min(cnt, 5)
        if hits:
            rows.append({
                "id": str(x.get("id")),
                "time_ms": int(x.get("create_time_ms") or 0),
                "title": (x.get("title") or "").strip(),
                "summary": (x.get("summary") or "").strip(),
                "hits": hits,
                "score": score,
                "url": x.get("encoded_url") or "",
            })
    rows.sort(key=lambda r: (-r["score"], -r["time_ms"]))
    return rows[:limit]


def load_daily(date: str) -> List[Dict[str, Any]]:
    """读当日已入库的快讯（没有返回空列表）。"""
    p = os.path.join(NEWS_DIR, "news_flash_%s.jsonl" % date)
    if not os.path.exists(p):
        return []
    out = []
    for ln in io.open(p, encoding="utf-8"):
        try:
            out.append(json.loads(ln))
        except Exception:  # noqa: BLE001
            continue
    return out


def match_by_stock(stocks: Iterable[Dict[str, Any]], items: Iterable[Dict[str, Any]],
                   max_per: int = 1, min_len: int = 4,
                   title_only: bool = True,
                   share_soft: float = 0.30,
                   max_share: float | None = None) -> Dict[str, List[Dict[str, Any]]]:
    """**按股票**交叉：每只票用自己的涨停原因词去找命中的快讯（v7.18）。

    精度控制（全部实测过，见文档「十四」）：
        min_len=4    只用 ≥4 字的催化词（**默认**）。天然排除 `机器人`/`算力` 这类 3 字泛词，
                     同时保留 `人形机器人`/`算力租赁`/`半导体设备` 等具体催化。
        title_only   只匹配标题（摘要带无关行业词，是误配主因）。
        share_soft   词的「覆盖多少只涨停」占比 > 该值 → **降权** `score × share_soft/share`（不剔除）。
                     为什么降权而非剔除：`人形机器人` 覆盖 9%、`半导体设备` 8.3%，
                     它们恰恰是**当日主线**，硬剔除会把主线新闻一起杀掉。
        max_share    给值则**严格剔除**占比超它的词（默认 None 不启用；实测 0.06 会把命中压到 2%，太狠）。
    """
    news = []
    for x in items or []:
        title = (x.get("title") or "").strip()
        text = title if title_only else "%s %s" % (title, x.get("summary") or "")
        news.append((str(x.get("id") or ""), int(x.get("create_time_ms") or 0),
                     title, text, x.get("encoded_url") or ""))
    if not news:
        return {}

    # 先算每只票的词；再用倒排（词 → 新闻下标）避免 O(股票×新闻×词) 的重复扫描
    per_words: Dict[str, Counter] = {}
    need = set()
    for s in stocks or []:
        code = str(s.get("code") or "").zfill(6)
        if not code or code == "000000":
            continue
        w = split_reasons([s.get("reason") or ""], min_len=min_len)
        if w:
            per_words[code] = w
            need |= set(w)
    if not per_words or not need:
        return {}

    # IDF：词覆盖了多少只票（占比越高越“板块级” → 降权）
    n_stock = len(per_words)
    df: Counter = Counter()
    for _w in per_words.values():
        for k in _w:
            df[k] += 1
    share = {k: df[k] / max(1, n_stock) for k in need}
    weight: Dict[str, float] = {}
    for k in need:
        if max_share is not None and share[k] > max_share:
            continue                                  # 严格模式：剔除
        weight[k] = 1.0 if share[k] <= share_soft else (share_soft / share[k])
    if not weight:
        return {}

    inv: Dict[str, List[int]] = {k: [] for k in weight}
    for i, (_id, _ts, _t, text, _u) in enumerate(news):
        for w in weight:
            if w in text:
                inv[w].append(i)

    out: Dict[str, List[Dict[str, Any]]] = {}
    for code, kws in per_words.items():
        seen, rows = set(), []
        for w in kws:
            for i in inv.get(w) or []:
                if i in seen:
                    continue
                seen.add(i)
                _id, _ts, _t, _text, _u = news[i]
                hits = [h for h in kws if h in _text and h in weight]
                if not hits:
                    continue
                rows.append({"id": _id, "time_ms": _ts, "title": _t, "url": _u,
                             "hits": ["%s×%d" % (h, kws[h]) for h in hits],
                             "score": round(sum((len(h) + min(kws[h], 5)) * weight[h]
                                                for h in hits), 3)})
        if rows:
            rows.sort(key=lambda r: (-r["score"], -r["time_ms"]))
            out[code] = rows[:max_per]
    return out


def format_lines(matched: List[Dict[str, Any]], total: int,
                 kw_total: int) -> List[str]:
    """报告用：一行汇总 + Top 命中。"""
    if not matched:
        return ["  官方快讯 %d 条 × 涨停催化词 %d 个 → **无命中**" % (total, kw_total)]
    L = ["  官方快讯 %d 条 × 涨停催化词 %d 个 → **命中 %d 条**（按词长×频次加权）"
         % (total, kw_total, len(matched))]
    for m in matched[:8]:
        L.append("     · %s｜%s" % ("、".join(m["hits"][:3]), m["title"][:52]))
    return L
