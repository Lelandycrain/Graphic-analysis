# -*- coding: utf-8 -*-
"""复盘模板的「读法」规则（**纯规则，无大模型**）。

三条：C 主线级别 / D 资金跨周期一致性 / E 亏钱效应强度。
输入就是 `review_build` 里 C/D/E 段的输出结构；返回一句可复算的中文结论。
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Optional


def _num(s: Any) -> Optional[float]:
    m = re.search(r"-?\d+(?:\.\d+)?", str(s or ""))
    return float(m.group(0)) if m else None


def _pct(x: Any) -> Optional[float]:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _same_prefix(names: List[str], width: int = 2, min_count: int = 3):
    """找「同族前缀」：前 width 个字相同的名称出现 ≥min_count 次。"""
    c = Counter(n[:width] for n in names if len(n) >= width)
    for k, v in c.most_common():
        if v >= min_count:
            return k, v
    return None, 0


def comment_mainline(c: Any) -> str:
    """C 段：Top10 概念里是否有同族聚集 → 主线级别 / 结构性 / 无主线。"""
    if not isinstance(c, dict):
        return ""
    top = [str(x.get("名称") or "") for x in ((c.get("概念") or {}).get("涨幅Top") or [])]
    if not top:
        return ""
    pcts = [_pct(x.get("涨跌幅%")) for x in ((c.get("概念") or {}).get("涨幅Top") or [])]
    avg3 = [p for p in pcts[:3] if p is not None]
    pfx, n = _same_prefix(top)
    if pfx and n >= 3:
        lead = "%s %+.2f%%" % (top[0], (pcts[0] or 0)) if pcts else top[0]
        return "**%s系 %d 个概念同时进入涨幅前 10**（首位 %s）——同族全栈共振，按**主线级别**对待。" \
               % (pfx, n, lead)
    if avg3 and sum(avg3) / len(avg3) >= 4.0:
        n_dir = len({t[:2] for t in top if len(t) >= 2})
        return "概念前 3 平均 %+.2f%%，但前 10 覆盖 %d 个方向、无同族聚集——按**结构性行情**对待。" \
               % (sum(avg3) / len(avg3), n_dir)
    return "概念涨幅前 10 无同族聚集、平均涨幅有限——**暂无明确主线**。"


def _tops(d: Dict[str, Any], prefix: str, period: str) -> List[str]:
    blk = d.get("%s-%s" % (prefix, period)) if isinstance(d, dict) else None
    if not isinstance(blk, dict):
        return []
    return [str(x.get("名称") or "") for x in (blk.get("净流入Top") or [])]


def _outs(d: Dict[str, Any], prefix: str, period: str) -> List[str]:
    blk = d.get("%s-%s" % (prefix, period)) if isinstance(d, dict) else None
    if not isinstance(blk, dict):
        return []
    return [str(x.get("名称") or "") for x in (blk.get("净流出Top") or [])]


def comment_funds(d: Any) -> str:
    """D 段：3 日与 20 日行业资金是否同向 → 持续性；5 日是否回吐。"""
    if not isinstance(d, dict):
        return ""
    t3 = (_tops(d, "行业", "3日") or [None])[0]
    t20 = (_tops(d, "行业", "20日") or [None])[0]
    if not t3 or not t20:
        return ""
    if t3 == t20:
        s = "3 日与 20 日行业资金同向指向 **%s**，方向具备持续性" % t3
        if t3 in _outs(d, "行业", "5日"):
            s += "；但 5 日维度 **%s 为净流出**，说明中途有过降杠杆，需次日竞价确认是否回补。" % t3
        else:
            s += "。"
        return s
    return "行业资金跨周期不一致（3 日 %s / 20 日 %s）——**缺乏持续流入方向**，不宜按单一主线重仓。" % (t3, t20)


def comment_loss(e: Any) -> str:
    """E 段：跌停/炸板家数 → 退潮 / 分歧 / 可控。"""
    if not isinstance(e, dict):
        return ""
    dn, zb = _num(e.get("跌停")), _num(e.get("炸板"))
    if dn is None or zb is None:
        return ""
    if dn >= 30:
        return "跌停 %d 家，**退潮加速**——降仓/空仓，不接力。" % dn
    if zb >= 40:
        return "炸板 %d 只、跌停 %d 只，**分歧加剧**——只做低位，不追高。" % (zb, dn)
    if dn <= 3 and zb >= 20:
        s = "跌停仅 %d 只、炸板 %d 只，**亏钱效应不重**；炸板属主线内部分歧，而非全面退潮。" % (dn, zb)
    else:
        s = "跌停 %d 只、炸板 %d 只，风险可控。" % (dn, zb)
    if e.get("炸板集中题材"):
        s += "（集中：%s）" % e["炸板集中题材"]
    return s
