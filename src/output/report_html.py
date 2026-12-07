# -*- coding: utf-8 -*-
"""HTML 渲染器（与 txt/md 共用同一 `data`）—— **零外部依赖，内联 CSS**。

设计 token 与组件来自两份外部复盘模板（华为链 / A股主线），已裁剪为：
hero + TOC + 指标卡 + 梯队链路 + 涨幅芯片 + 双列表格 + 阶段卡 + 风险框 + 页脚。
"""
from __future__ import annotations

import html
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

UP, DOWN = "up", "down"

# 版面版本：改动 CSS/结构时**必须**改这里
# 作用：/report 命中磁盘缓存时会核对 meta，版本不符则强制重建（避免手机上看到旧版式）
REPORT_VERSION = "7.57"

# 模板占位符（`{{NAME}}`）与段落锚点（用于出稿自检）
_PLACEHOLDER_RE = re.compile(r"\{\{[A-Z_]+\}\}")
_ANCHOR = {"A": "a", "B": "b", "C": "c", "CHAIN": "chain", "D": "d",
           "E": "e", "F": "f", "G": "g", "H": "h"}

_CSS = """
:root{--bg:#f4f6f9;--card:#fff;--ink:#1a2233;--sub:#5b6675;--line:#e5e9ef;
--up:#d92b2b;--up-soft:#fdecec;--down:#128a5b;--down-soft:#e8f6ef;
--accent:#1f4e79;--accent2:#2f6fb0;--gold:#b8860b;--gold-soft:#fbf4e0;--tag:#eef2f7}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--ink);line-height:1.65;font-size:14px;
font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Segoe UI",sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:26px 20px 56px}
.hero{background:linear-gradient(135deg,#12283f 0%,#1f4e79 55%,#2f6fb0 100%);color:#fff;
border-radius:16px;padding:28px 32px;box-shadow:0 10px 30px rgba(20,50,80,.18);position:relative;overflow:hidden}
.hero:after{content:"";position:absolute;right:-60px;top:-60px;width:260px;height:260px;
border-radius:50%;background:rgba(255,255,255,.06)}
.hero h1{font-size:26px;letter-spacing:.4px;margin-bottom:6px}
.hero .sub{font-size:12.5px;opacity:.85}
.hero .meta{font-size:12.5px;opacity:.92;display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}
.hero .meta span{background:rgba(255,255,255,.12);padding:4px 12px;border-radius:20px}
.hero .lead{margin-top:16px;font-size:14px;max-width:900px;opacity:.97}
.hero .lead b{color:#ffd98a}
.hero .back{position:absolute;right:18px;top:14px;z-index:2;font-size:12px;color:#fff;
background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.28);border-radius:999px;
padding:5px 12px;text-decoration:none;backdrop-filter:blur(2px)}
.hero .back:hover{background:rgba(255,255,255,.3)}
@media(max-width:560px){.hero .back{position:static;display:inline-block;margin-bottom:10px}}
.toc{display:flex;gap:8px;flex-wrap:wrap;margin-top:16px}
.toc a{font-size:12px;color:#fff;text-decoration:none;background:rgba(255,255,255,.14);
padding:5px 12px;border-radius:16px}
.toc a:hover{background:rgba(255,255,255,.28)}
section{margin-top:30px;scroll-margin-top:14px}
.tbl-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch;margin-top:8px}
.tbl-scroll table{min-width:660px}
.news{max-width:220px;white-space:normal;font-size:11.5px;color:#5b6675}
h2{font-size:19px;color:var(--accent);border-left:5px solid var(--accent2);padding-left:12px;
margin-bottom:16px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
h2 small{font-size:12px;color:var(--sub);font-weight:400;margin-left:auto}
.grid{display:grid;gap:12px}
.g4{grid-template-columns:repeat(4,1fr)}.g3{grid-template-columns:repeat(3,1fr)}
.g2{grid-template-columns:repeat(2,1fr)}
@media(max-width:900px){.g4,.g3{grid-template-columns:repeat(2,1fr)}.g2{grid-template-columns:1fr}}
@media(max-width:560px){.g4,.g3{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;
box-shadow:0 2px 10px rgba(20,40,70,.04)}
.idx{text-align:center;padding:12px 8px}
.idx .nm{font-size:12px;color:var(--sub)}
.idx .pv{font-size:19px;font-weight:700;margin:3px 0;font-variant-numeric:tabular-nums}
.stat{text-align:center}
.stat .v{font-size:22px;font-weight:800;color:var(--accent);font-variant-numeric:tabular-nums}
.stat .l{font-size:12px;color:var(--sub);margin-top:2px}
.up{color:var(--up)!important}.down{color:var(--down)!important}
.cats{display:flex;flex-wrap:wrap;gap:8px;margin-top:6px}
.cat{background:linear-gradient(135deg,#fff,#fdecec);border:1px solid #f3d0d0;border-radius:10px;
padding:9px 12px;min-width:128px}
.cat .n{font-size:12px;color:#7c4a4a}
.cat .p{font-size:18px;font-weight:800;color:var(--up);font-variant-numeric:tabular-nums}
.cat.dn{background:linear-gradient(135deg,#fff,#e8f6ef);border-color:#cfe8dd}
.cat.dn .n{color:#2f6b54}.cat.dn .p{color:var(--down)}
.chain{display:flex;align-items:stretch;gap:8px;margin:8px 0 16px;flex-wrap:wrap}
.chain .seg{flex:1;min-width:132px;background:#fbfcfe;border:1px dashed #c9d5e3;border-radius:10px;padding:11px 12px}
.chain .seg .lv{font-size:11px;font-weight:700;color:#fff;background:var(--accent2);
display:inline-block;padding:2px 9px;border-radius:12px;margin-bottom:7px}
.chain .seg.c1 .lv{background:#a51d1d}.chain .seg.c2 .lv{background:#b8690f}
.chain .seg.c3 .lv{background:#1f4e79}.chain .seg.c4 .lv{background:#128a5b}
.chain .seg .co{font-size:12.5px;color:#5b6675}
.chain .seg .co b{color:var(--up)}
.arrow{display:flex;align-items:center;color:#9fb0c4;font-size:18px;flex-shrink:0}
@media(max-width:760px){.chain{flex-direction:column}.arrow{transform:rotate(90deg);justify-content:center}}
table{width:100%;border-collapse:collapse;background:var(--card);border-radius:10px;overflow:hidden;
font-size:12.5px;box-shadow:0 2px 10px rgba(20,40,70,.04)}
th{background:#eef2f7;color:#33445c;text-align:left;padding:9px 11px;font-weight:600;white-space:nowrap}
td{padding:8px 11px;border-top:1px solid var(--line)}
tr:hover td{background:#fafbfd}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.stage{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;
box-shadow:0 3px 14px rgba(20,40,70,.05)}
.stage-hd{display:flex;align-items:center;gap:12px;border-bottom:1px solid var(--line);
padding-bottom:10px;margin-bottom:12px;flex-wrap:wrap}
.stage-no{width:30px;height:30px;border-radius:9px;background:linear-gradient(135deg,#1f4e79,#2f6fb0);
color:#fff;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:13px;flex-shrink:0}
.stage-hd .t{font-size:15px;font-weight:700}
.stage-hd .s{font-size:12px;color:var(--sub);margin-left:auto}
.driver{background:#f8fafc;border-left:3px solid var(--accent2);padding:9px 13px;
border-radius:0 8px 8px 0;font-size:12.5px;color:#33445c;margin-bottom:12px}
.pill{display:inline-block;font-size:11px;padding:2px 9px;border-radius:12px;
margin:2px 4px 2px 0;background:var(--tag);color:#44546b}
.pill.r{background:var(--up-soft);color:var(--up)}
.pill.g{background:var(--down-soft);color:var(--down)}
.pill.gold{background:var(--gold-soft);color:#8a6a1a}
.risk{font-size:12.5px;color:#8a6a1a;background:var(--gold-soft);border-radius:10px;padding:11px 14px;margin:12px 0}
.note{font-size:12px;color:var(--sub);margin-top:10px}
.foot{margin-top:30px;font-size:11.5px;color:#8894a4;line-height:1.8;border-top:1px solid var(--line);padding-top:14px}
.timebar{display:flex;align-items:center;gap:0;flex-wrap:wrap;background:var(--card);
border:1px solid var(--line);border-left:4px solid var(--gold);border-radius:12px;
padding:12px 16px;margin-top:14px;box-shadow:0 2px 10px rgba(20,40,70,.05)}
.timebar .cell{display:flex;flex-direction:column;gap:1px;padding:0 18px}
.timebar .cell:first-child{padding-left:2px}
.timebar .k{font-size:11px;color:var(--sub);letter-spacing:.5px}
.timebar .v{font-size:15.5px;font-weight:700;color:var(--ink);font-variant-numeric:tabular-nums}
.timebar .v.gold{color:#a9791a}
.timebar .sep{width:1px;height:26px;background:var(--line);flex:none}
@media(max-width:640px){.timebar .cell{padding:0 10px}.timebar .v{font-size:14px}}
.daybar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:10px;
background:var(--card);border:1px solid var(--line);border-radius:12px;padding:9px 12px;
box-shadow:0 2px 10px rgba(20,40,70,.04)}
.daybar .lab{font-size:11.5px;color:var(--sub);letter-spacing:.4px;flex:none}
.daybar .days{display:flex;gap:7px;flex-wrap:wrap}
.daybar .day{display:flex;align-items:center;gap:4px;text-decoration:none;
font-size:13px;font-weight:700;color:var(--ink);background:#f4f7fb;border:1px solid var(--line);
border-radius:999px;padding:5px 11px;font-variant-numeric:tabular-nums}
.daybar .day .w{font-size:10.5px;font-weight:500;color:var(--sub)}
.daybar .day:hover{border-color:var(--accent2);background:#eef4fb}
.daybar .day.on{background:linear-gradient(135deg,#1f4e79,#2f6fb0);color:#fff;border-color:transparent}
.daybar .day.on .w{color:rgba(255,255,255,.8)}
.daybar .day.need{border-style:dashed;color:#8a6a1a}
.daybar .day.need::after{content:"待生成";font-size:9.5px;font-weight:600;color:#a9791a;
margin-left:2px;opacity:.9}
.genmask{position:fixed;inset:0;z-index:99;background:rgba(15,32,52,.55);
display:flex;align-items:center;justify-content:center;padding:24px}
.genmask[hidden]{display:none}
.genmask .box{background:#fff;border-radius:14px;padding:20px 22px;max-width:340px;width:100%;
box-shadow:0 20px 50px -20px rgba(10,25,45,.7);text-align:center}
.genmask .sp{width:26px;height:26px;margin:0 auto 12px;border-radius:50%;
border:3px solid rgba(31,78,121,.18);border-top-color:#1f4e79;animation:spin2 .8s linear infinite}
@keyframes spin2{to{transform:rotate(360deg)}}
.genmask .t{font-size:14px;font-weight:700;color:#152034}
.genmask .s{font-size:12px;color:#5b6675;margin-top:6px;line-height:1.6}
"""


def _e(x: Any) -> str:
    return html.escape("" if x is None else str(x), quote=False)


_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _md(text: Any) -> str:
    """转义后把 Markdown 粗体 `**x**` 转成 <b>x</b>（「读法」里用到）。"""
    return _BOLD.sub(r"<b>\1</b>", _e(text))


def _cls(v: Optional[float]) -> str:
    return "" if v is None else (UP if v > 0 else (DOWN if v < 0 else ""))


def _signed(v: Optional[float], suffix: str = "%") -> str:
    if v is None:
        return "—"
    return ("%+.2f" % float(v)) + suffix


def _pills_from_a(a: Mapping[str, Any]) -> str:
    """从 A 段文本里抽几枚 hero 胶囊（涨停/炸板/封板率/最高板/成交额）。"""
    s = " ".join(str(v) for v in (a or {}).values())
    out: List[str] = []
    for pat, fmt in ((r"涨停\s*(\d+)", "涨停 %s"), (r"炸板\s*(\d+)", "炸板 %s"),
                     (r"封板率\s*([\d.]+%)", "封板率 %s"), (r"最高\s*(\d+)\s*板", "最高 %s 板")):
        m = re.search(pat, s)
        if m:
            out.append(fmt % m.group(1))
    m = re.search(r"([\d,]+)\s*亿", str((a or {}).get("成交额") or ""))
    if m:
        out.append("成交 %s 亿" % m.group(1))
    return "".join("<span>%s</span>" % _e(x) for x in out)


def _hero(data: Mapping[str, Any], toc: str) -> str:
    date = _e(data.get("date") or "")
    meta = _pills_from_a(data.get("A") if isinstance(data.get("A"), dict) else {})
    gen = str(data.get("generated_at") or "")
    if gen:
        meta += "<span>生成 %s</span>" % _e(gen)
    lead = _md(data.get("conclusion") or "")
    return ('<div class="hero">'
            '<a class="back" href="/">← 主界面</a>'
            '<h1>%s 中短线复盘</h1>'
            '<div class="sub">以当日数据为准 · 规则渲染（无大模型）</div>'
            '<div class="meta">%s</div>'
            '<div class="lead"><b>%s</b></div>%s</div>'
            % (date, meta, lead, toc))


def _daystrip(data: Mapping[str, Any]) -> str:
    """近 N 个交易日切换条（只在服务端注入了 `recent_days` 时出现）。

    链接用相对 URL + `cached=1`：有缓存秒开，没缓存才生成；同一天高亮。
    """
    days = data.get("recent_days") or []
    if not isinstance(days, (list, tuple)):
        return ""
    cur = str(data.get("date") or "")
    phase = str(data.get("phase") or "post")
    ready = set(str(d) for d in (data.get("recent_ready") or []))
    know_ready = "recent_ready" in data
    wd = "一二三四五六日"
    chips = []
    for d in days:
        d = str(d)
        if len(d) != 8 or not d.isdigit():
            continue
        label = "%s-%s" % (d[4:6], d[6:])
        try:
            import datetime as dt
            w = wd[dt.date(int(d[:4]), int(d[4:6]), int(d[6:])).weekday()]
        except Exception:  # noqa: BLE001
            w = ""
        cls = "day on" if d == cur else "day"
        hint = ""
        if d != cur and know_ready and d not in ready:
            cls += " need"
            hint = ' title="该日报告还没生成过，点开约需 30~60 秒"'
        chips.append('<a class="%s" data-d="%s" href="?phase=%s&date=%s&cached=1"%s>%s'
                     '<span class="w">%s</span></a>'
                     % (cls, d, phase, d, hint, label, w))
    if len(chips) < 2:
        return ""                                   # 不足两天不渲染（无意义）
    return ('<div class="daybar"><span class="lab">近 %d 个交易日</span>'
            '<div class="days">%s</div></div>' % (len(chips), "".join(chips)))

def _timebar(data: Mapping[str, Any]) -> str:
    """顶部时间条：数据日 / 生成于 / 当前（每秒刷新）——放显眼处，避免"找半天"。"""
    date = _e(data.get("date") or "—")
    gen = _e(data.get("generated_at") or "—")
    d = date if len(date) == 8 and date.isdigit() else date
    if len(d) == 8 and d.isdigit():
        d = "%s-%s-%s" % (d[:4], d[4:6], d[6:])
    # ⬇ 导出：手机点一下即可保存/分享（数据已内嵌，无外部依赖）
    seg = str(data.get("segment") or data.get("phase") or "close")
    dl = "?phase=%s&date=%s&download=1" % (_e(seg), _e(str(data.get("date") or "")))
    return ('<div class="timebar">'
            '<div class="cell"><span class="k">数据日</span>'
            '<span class="v">%s</span></div><div class="sep"></div>'
            '<div class="cell"><span class="k">生成于</span>'
            '<span class="v gold">%s</span></div><div class="sep"></div>'
            '<div class="cell"><span class="k">当前</span>'
            '<span class="v rnow">—</span></div>'
            '<a class="dlbtn" href="%s" download>⬇ 导出 HTML</a>'
            '</div>' % (d, gen, dl))


def _toc(keys: Sequence[str], extras: Sequence[Any] = ()) -> str:
    labels = {"A": "大盘与情绪", "B": "连板梯队", "C": "主线", "D": "资金",
              "E": "亏钱效应", "F": "持仓", "G": "观察池", "H": "消息"}
    items = [(k.lower(), "%s %s" % (k, labels.get(k, k))) for k in keys]
    items += [(a, t) for a, t in extras]
    if not items:
        return ""
    links = "".join('<a href="#%s">%s</a>' % (a, _e(t)) for a, t in items)
    return '<div class="toc">%s</div>' % links


def _sec_a(a: Any) -> str:
    if not isinstance(a, dict) or not a:
        return _empty_section("A 大盘与情绪", a)
    if not a.get("表"):
        # 盘中/盘前等使用 sec_A_intra：这里把旧字段合成「今日/昨日」表，保证与收盘定稿同一版面
        rows: List[Dict[str, Any]] = []
        for name, pct in re.findall(r"([\u4e00-\u9fa5A-Za-z0-9]+)\s*([+-]\d+(?:\.\d+)?)%",
                                    str(a.get("指数") or "")):
            rows.append({"指标": name, "今日": pct + "%", "昨日": "—"})
        m = re.search(r"([\d,]+)\s*亿", str(a.get("成交额") or ""))
        if m:
            rows.append({"指标": "沪深京成交额", "今日": m.group(1) + " 亿", "昨日": "—"})
        t = str(a.get("涨停/封板率/连板") or "")
        m1 = re.search(r"涨停\s*(\S+?)\s*｜\s*炸板\s*(\S+?)\s*｜\s*封板率\s*(\S+?)\s*｜", t)
        if m1:
            rows.append({"指标": "涨停 / 炸板（封板率）",
                         "今日": "%s / %s（%s）" % (m1.group(1), m1.group(2), m1.group(3)),
                         "昨日": "—"})
        m2 = re.search(r"连板\s*(\S+?)\s*｜\s*最高\s*(\S+?)\s*板", t)
        if m2:
            rows.append({"指标": "连板 / 最高板", "今日": "%s / %s" % (m2.group(1), m2.group(2)),
                         "昨日": "—"})
        if rows:
            a = dict(a)
            a["表"] = rows
            a.setdefault("来源", "盘中口径（涨停池子计数 + 实时成交额）；昨日列为「—」（盘中不展示昨日对比）")
    if not isinstance(a.get("表"), list) or not a["表"]:
        return _empty_section("A 大盘与情绪", "（无数据）")
    if isinstance(a.get("表"), list) and a["表"]:
        head = ('<tr><th>指标</th><th class="num">今日</th>'
                '<th class="num">昨日（上一交易日）</th></tr>')
        body = "".join('<tr><td>%s</td><td class="num">%s</td><td class="num">%s</td></tr>'
                       % (_e(r.get("指标")), _e(r.get("今日")), _e(r.get("昨日")))
                       for r in a["表"])
        parts = ['<div class="tbl-scroll"><table>%s%s</table></div>' % (head, body)]
        tsz = a.get("特色指数")
        if isinstance(tsz, list) and tsz:
            h2 = ('<tr><th>特色指数</th><th class="num">今日</th><th class="num">昨日</th></tr>')
            b2 = "".join('<tr><td>%s</td><td class="num">%s</td><td class="num">%s</td></tr>'
                         % (_e(r.get("名称")), _e(r.get("今日")), _e(r.get("昨日")))
                         for r in tsz)
            parts.append('<div class="tbl-scroll" style="margin-top:12px">'
                         '<table>%s%s</table></div>' % (h2, b2))
        if a.get("来源"):
            parts.append('<div class="note">来源：%s</div>' % _e(a.get("来源")))
        return _section("a", "A 大盘与情绪", "今日 / 昨日（上一交易日）", "".join(parts))
    cards: List[str] = []
    idx: List[str] = []
    stats: List[str] = []
    for k, v in a.items():
        text = str(v)
        if "指数" in k:
            for name, pct in re.findall(r"([\u4e00-\u9fa5A-Za-z0-9]+)\s*([+-]\d+(?:\.\d+)?)%", text):
                val = float(pct)
                idx.append('<div class="card idx"><div class="nm">%s</div>'
                           '<div class="pv %s">%s</div></div>'
                           % (_e(name), _cls(val), _signed(val)))
        elif "涨停" in k:
            m = re.search(r"涨停\s*(\d+)\s*｜\s*炸板\s*(\d+)\s*｜\s*封板率\s*([\d.]+)%", text)
            if m:
                stats.append('<div class="card stat"><div class="v">%s / %s</div>'
                             '<div class="l">涨停 / 炸板（封板率 %s%%）</div></div>'
                             % (m.group(1), m.group(2), m.group(3)))
            m2 = re.search(r"连板\s*(\d+)\s*｜\s*最高\s*(\d+)\s*板", text)
            if m2:
                stats.append('<div class="card stat"><div class="v">%s / %s</div>'
                             '<div class="l">连板家数 / 最高板</div></div>'
                             % (m2.group(1), m2.group(2)))
        elif "成交额" in k:
            m = re.search(r"([\d,]+)\s*亿", text)
            v_txt = (m.group(1) + " 亿") if m else text
            stats.append('<div class="card stat"><div class="v">%s</div>'
                         '<div class="l">%s</div></div>' % (_e(v_txt), _e(k)))
        else:
            cards.append('<div class="card"><div class="nm" style="color:#5b6675;font-size:12px">%s</div>'
                         '<div style="margin-top:4px">%s</div></div>' % (_e(k), _e(text)))
    html_parts = []
    if idx:
        html_parts.append('<div class="grid g4">%s</div>' % "".join(idx))
    if stats or cards:
        html_parts.append('<div class="grid g3" style="margin-top:12px">%s</div>'
                          % "".join(stats + cards))
    return _section("a", "A 大盘与情绪", "", "".join(html_parts))


def _empty_section(title: str, value: Any, anchor: str = "") -> str:
    txt = value if isinstance(value, str) else "（无数据）"
    a = anchor or (title[:1].lower() if title[:1] in "ABCDEFGH" else "x")
    return _section(a, title, "", '<div class="risk">%s</div>' % _e(txt))


def _sec_b(b: Any) -> str:
    if not isinstance(b, dict):
        return _empty_section("B 连板梯队与龙头", b)
    rows = [r for r in (b.get("明细(2板以上)") or []) if isinstance(r, dict)]
    groups: Dict[int, List[Dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault(int(r.get("板数") or 1), []).append(r)
    segs: List[str] = []
    for i, n in enumerate(sorted(groups, reverse=True)):
        items = groups[n]
        names = " · ".join(str(x.get("名称") or "") for x in items[:3])
        cls = " c%d" % (i + 1) if i < 4 else ""
        segs.append('<div class="seg%s"><span class="lv">%d 板</span>'
                    '<div class="co"><b>%d 家</b><br>%s</div></div>'
                    % (cls, n, len(items), _e(names)))
    chain = '<div class="chain">%s</div>' % '<div class="arrow">→</div>'.join(segs) if segs else ""
    head = ("<tr><th>板数</th><th>代码</th><th>名称</th><th>题材</th><th>首封</th>"
            "<th class=\"num\">封单(亿)</th><th class=\"num\">封成比%</th>"
            "<th class=\"num\">ratio10</th><th class=\"num\">ratio30</th><th>资讯</th></tr>")
    body = "".join(
        "<tr><td class=\"%s\">%s</td><td>%s</td><td class=\"%s\">%s</td><td>%s</td><td>%s</td>"
        "<td class=\"num\">%s</td><td class=\"num\">%s</td><td class=\"num\">%s</td>"
        "<td class=\"num\">%s</td><td class=\"news\">%s</td></tr>"
        % (UP, _e(r.get("板数")), _e(r.get("代码")), UP, _e(r.get("名称")),
           _e(r.get("题材")), _e(r.get("首封")), _e(r.get("封单(亿)")),
           _e(r.get("封成比%")), _e(r.get("ratio10")), _e(r.get("ratio30")),
           _e(r.get("资讯") or "—"))
        for r in rows[:20])
    shape = b.get("梯队形态")
    note = '<div class="note">梯队形态：%s</div>' % _e(shape) if shape else ""
    if b.get("附加口径"):
        note += '<div class="note">口径：%s</div>' % _e(b.get("附加口径"))
    small = "%d 只（2 板以上）" % len(rows) if rows else ""
    tbl = ('<div class="tbl-scroll"><table>%s%s</table></div>' % (head, body)) if rows else ""
    return _section("b", "B 连板梯队与龙头", small, chain + tbl + note)


def _pair_table(items: Sequence[Mapping[str, Any]]) -> str:
    """两列并排的「名称 + 涨幅」表，节省纵向空间。"""
    rows: List[str] = []
    half = (len(items) + 1) // 2
    left, right = items[:half], items[half:]
    head = '<tr><th>名称</th><th class="num">涨幅</th><th>名称</th><th class="num">涨幅</th></tr>'
    for i in range(half):
        a = left[i]
        b = right[i] if i < len(right) else None
        def one(x):
            if not x:
                return ["", ""]
            v = x.get("涨跌幅%")
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = None
            return [_e(x.get("名称")), '<span class="%s">%s</span>' % (_cls(v), _signed(v))]
        la, lb = one(a), one(b)
        rows.append("<tr><td>%s</td><td class=\"num\">%s</td><td>%s</td><td class=\"num\">%s</td></tr>"
                    % (la[0], la[1], lb[0], lb[1]))
    return "<table>%s%s</table>" % (head, "".join(rows))


def _section(anchor: str, title: str, small: str, body: str) -> str:
    tail = '<small>%s</small>' % _e(small) if small else ""
    return '<section id="%s"><h2>%s%s</h2>%s</section>' % (anchor, title, tail, body)


PERIODS = ("即时", "3日", "5日", "10日", "20日")


def _sec_d(d: Any) -> str:
    if not isinstance(d, dict) or not d:
        return _empty_section("D 资金面与龙虎榜", d)
    parts: List[str] = []
    if d.get("口径"):
        parts.append('<div class="note">口径：%s</div>' % _e(d.get("口径")))
    read = d.get("读法")
    if read:
        parts.append('<div class="driver"><b>读法：</b>%s</div>' % _md(read))
    no = 1
    for prefix, title in (("行业", "行业资金（净额，亿元）"), ("概念", "概念资金（净额，亿元）"),
                          ("个股", "个股资金（净额，亿元，Top/Bottom100）")):
        rows: List[str] = []
        for p in PERIODS:
            blk = d.get("%s-%s" % (prefix, p))
            if not isinstance(blk, dict):
                continue
            up = " · ".join("%s %s" % (x.get("名称"), _signed(x.get("净额(亿)"), "亿"))
                            for x in (blk.get("净流入Top") or [])[:10])
            dn = " · ".join("%s %s" % (x.get("名称"), _signed(x.get("净额(亿)"), "亿"))
                            for x in (blk.get("净流出Top") or [])[:10])
            rows.append('<tr><td>%s</td><td class="up">%s</td><td class="down">%s</td></tr>'
                        % (_e(p), _e(up), _e(dn)))
        if rows:
            parts.append('<div class="stage"%s><div class="stage-hd"><div class="stage-no">%d</div>'
                         '<div class="t">%s</div></div>'
                         '<table><tr><th>周期</th><th>净流入 Top3</th><th>净流出 Top3</th></tr>%s</table>'
                         '</div>' % (' style="margin-top:14px"' if no > 1 else "", no, title,
                                     "".join(rows)))
            no += 1
    lhb = d.get("龙虎榜")
    if isinstance(lhb, dict) and (lhb.get("净买入Top10") or lhb.get("净卖出Top10")):
        if lhb.get("口径"):
            parts.append('<div class="note">龙虎榜口径：%s</div>' % _e(lhb.get("口径")))

        def _lhb_tbl(rows, title, anchor_no):
            rows = [r for r in (rows or []) if isinstance(r, dict)]
            if not rows:
                return ""
            amt_keys = ("net_buy_amount", "net_buy", "buy_amount", "sell_amount")
            label = {"code": "代码", "name": "名称", "reason": "题材/原因",
                     "net_buy_amount": "净买额", "net_buy": "净买额",
                     "buy_amount": "买入额", "sell_amount": "卖出额"}
            want = ("code", "name", "reason", "net_buy_amount", "net_buy",
                    "buy_amount", "sell_amount")
            heads = [c for c in want if c in rows[0]] or list(rows[0].keys())[:4]

            def _cell(h, r):
                v = r.get(h)
                if h in amt_keys and v is not None:
                    try:
                        return "%+.2f 亿" % (float(v) / 1e8)
                    except (TypeError, ValueError):
                        return _e(v)
                return _e(v)

            th = "".join("<th%s>%s</th>" % (' class="num"' if h in amt_keys else "",
                                            _e(label.get(h, h))) for h in heads)
            tb = "".join("<tr>%s</tr>" % "".join(
                "<td%s>%s</td>" % (' class="num"' if h in amt_keys else "", _cell(h, r))
                for h in heads) for r in rows)
            return ('<div class="stage" style="margin-top:14px"><div class="stage-hd">'
                    '<div class="stage-no">%d</div><div class="t">%s</div></div>'
                    '<div class="tbl-scroll"><table><tr>%s</tr>%s</table></div></div>'
                    % (anchor_no, _e(title), th, tb))

        parts.append(_lhb_tbl(lhb.get("净买入Top10"), "龙虎榜 · 净买入 Top10", no))
        parts.append(_lhb_tbl(lhb.get("净卖出Top10"), "龙虎榜 · 净卖出 Top10", no + 1))
    elif isinstance(lhb, list) and lhb:
        heads = [h for h in ("code", "name", "reason", "net_buy_amount", "net_buy", "amount")
                 if h in lhb[0]][:6] or list(lhb[0].keys())[:6]
        label2 = {"code": "代码", "name": "名称", "reason": "题材/原因",
                  "net_buy_amount": "净买额", "net_buy": "净买额", "amount": "成交额"}

        def _c2(h, r):
            v = r.get(h)
            if h in ("net_buy_amount", "net_buy", "amount") and v is not None:
                try:
                    return "%+.2f 亿" % (float(v) / 1e8)
                except (TypeError, ValueError):
                    return _e(v)
            return _e(v)

        th = "".join("<th>%s</th>" % _e(label2.get(h, h)) for h in heads)
        tb = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % _c2(h, r) for h in heads)
                     for r in lhb[:20])
        parts.append('<div class="stage" style="margin-top:14px"><div class="stage-hd">'
                     '<div class="stage-no">%d</div><div class="t">龙虎榜 %s</div></div>'
                     '<div class="tbl-scroll"><table><tr>%s</tr>%s</table></div></div>'
                     % (no, _e(d.get("龙虎榜-口径") or ""), th, tb))
    elif isinstance(lhb, str):
        parts.append('<div class="note">龙虎榜：%s</div>' % _e(lhb))
    if d.get("来源"):
        parts.append('<div class="note">来源：%s</div>' % _e(d.get("来源")))
    return _section("d", "D 资金面与龙虎榜", "行业 / 概念 / 个股 / 龙虎榜 · 即时 3 5 10 20 日", "".join(parts))


def _sec_e(e: Any) -> str:
    if isinstance(e, str):
        return _empty_section("E 亏钱效应与风险排查", e)
    if not isinstance(e, dict) or not e:
        return _empty_section("E 亏钱效应与风险排查", "（无数据）")
    read = e.get("读法")
    risk = '<div class="risk">⚠ %s</div>' % _md(read) if read else ""
    rows = [r for r in (e.get("炸板明细(前10)") or []) if isinstance(r, dict)]
    head = '<tr><th>代码</th><th>名称</th><th class="num">开板次数</th></tr>'
    body = "".join('<tr><td>%s</td><td>%s</td><td class="num">%s</td></tr>'
                   % (_e(r.get("代码")), _e(r.get("名称")), _e(r.get("开板次数"))) for r in rows)
    table = "<table style=\"margin-top:12px\">%s%s</table>" % (head, body) if rows else ""
    note = ""
    if not e.get("炸板集中题材") and rows:
        note = '<div class="note">官方炸板池无「题材」字段，排序按开板次数，不按题材聚类。</div>'
    hui = [r for r in (e.get("盘中回落Top10") or []) if isinstance(r, dict)]
    extra = ""
    if hui:
        head2 = ('<tr><th>代码</th><th>名称</th><th class="num">最大涨幅%</th>'
                 '<th class="num">收盘涨幅%</th><th class="num">回落%</th></tr>')
        body2 = "".join('<tr><td>%s</td><td>%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td><td class="num down">%s</td></tr>'
                        % (_e(r.get("代码")), _e(r.get("名称")), _e(r.get("最大涨幅%")),
                           _e(r.get("收盘涨幅%")), _e(r.get("回落%"))) for r in hui)
        extra = ('<div class="stage" style="margin-top:14px"><div class="stage-hd">'
                 '<div class="stage-no">2</div><div class="t">盘中回落 Top10（最高涨幅−收盘涨幅）</div>'
                 '</div><div class="tbl-scroll"><table>%s%s</table></div></div>' % (head2, body2))
    small = "%s · %s" % (e.get("跌停") or "", e.get("炸板") or "")
    return _section("e", "E 亏钱效应与风险排查", small, risk + table + note + extra)


def _sec_c(c: Any) -> str:
    if not isinstance(c, dict) or not c:
        return _empty_section("C 主线题材与板块强度", c)
    parts: List[str] = []
    if c.get("口径"):
        parts.append('<div class="note">口径：%s</div>' % _e(c.get("口径")))
    read = c.get("读法")
    if read:
        parts.append('<div class="driver"><b>读法：</b>%s</div>' % _md(read))

    def chips_num(items, cls=""):
        return "".join('<div class="cat %s"><div class="n">%s</div><div class="p">%s 家</div></div>'
                       % (cls, _e(x.get("名称")), _e(x.get("涨停家数")))
                       for x in (items or []))

    con = c.get("概念")
    if isinstance(con, dict):
        def chips(items, cls=""):
            return "".join('<div class="cat %s"><div class="n">%s</div><div class="p">%s</div></div>'
                           % (cls, _e(x.get("名称")), _signed(x.get("涨跌幅%")))
                           for x in (items or []))
        if con.get("家数Top") is not None:
            parts.append('<div class="stage"><div class="stage-hd"><div class="stage-no">1</div>'
                         '<div class="t">概念 · 涨停家数 Top</div></div>'
                         '<div class="cats">%s</div></div>' % chips_num(con.get("家数Top")))
        else:
            up = chips(con.get("涨幅Top"))
            dn = chips(con.get("跌幅Top"), "dn")
            parts.append('<div class="stage"><div class="stage-hd"><div class="stage-no">1</div>'
                         '<div class="t">概念 Top10 / 跌幅 Top5</div></div>'
                         '<div class="cats">%s</div><div class="cats" style="margin-top:8px">%s</div>'
                         '</div>' % (up, dn))
    elif isinstance(con, str):
        parts.append('<div class="stage"><div class="stage-hd"><div class="stage-no">1</div>'
                     '<div class="t">概念</div></div><div class="risk">%s</div></div>' % _e(con))
    tables: List[str] = []
    no = 2
    for key, title in (("行业", "行业 Top10 / 跌幅 Top5"), ("特色指数", "特色指数 Top10")):
        d = c.get(key)
        if isinstance(d, dict):
            if d.get("家数Top") is not None:
                items = list(d.get("家数Top") or [])
                body = "".join('<tr><td>%s</td><td class="num">%s</td></tr>'
                               % (_e(x.get("名称")), _e(x.get("涨停家数"))) for x in items)
                tables.append('<div class="stage"><div class="stage-hd"><div class="stage-no">%d</div>'
                              '<div class="t">%s（涨停家数）</div></div>'
                              '<table><tr><th>名称</th><th class="num">涨停家数</th></tr>%s</table>'
                              '</div>' % (no, title, body))
            else:
                items = list(d.get("涨幅Top") or []) + list(d.get("跌幅Top") or [])
                tables.append('<div class="stage"><div class="stage-hd"><div class="stage-no">%d</div>'
                              '<div class="t">%s</div></div>%s</div>'
                              % (no, title, _pair_table(items)))
            no += 1
        elif isinstance(d, str):
            tables.append('<div class="stage"><div class="stage-hd"><div class="stage-no">%d</div>'
                          '<div class="t">%s</div></div><div class="risk">%s</div></div>'
                          % (no, title, _e(d)))
            no += 1
    if tables:
        parts.append('<div class="grid g2" style="margin-top:14px">%s</div>' % "".join(tables))
    return _section("c", "C 主线题材与板块强度", "行业 / 概念 / 特色指数", "".join(parts))


def _sec_f(f: Any) -> str:
    if isinstance(f, str):
        return _empty_section("F 持仓诊断", f)
    if not isinstance(f, dict) or not f:
        return _empty_section("F 持仓诊断", "（无数据）")
    rows = [r for r in (f.get("持仓") or []) if isinstance(r, dict)]
    head = ('<tr><th>代码</th><th class="num">股数</th><th class="num">成本</th>'
            '<th class="num">现价</th><th class="num">当日涨跌</th><th class="num">浮动盈亏</th>'
            '<th>覆盖</th></tr>')
    body = []
    for r in rows:
        pct = r.get("涨跌幅%")
        try:
            pct = float(pct)
        except (TypeError, ValueError):
            pct = None
        try:
            cost, last = float(r.get("成本")), float(r.get("现价"))
            pnl = (last / cost - 1) * 100 if cost else None
        except (TypeError, ValueError):
            pnl = None
        body.append('<tr><td>%s</td><td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td><td class="num %s">%s</td>'
                    '<td class="num %s">%s</td><td><span class="pill">%s</span></td></tr>'
                    % (_e(r.get("代码")), _e(r.get("股数")), _e(r.get("成本")), _e(r.get("现价")),
                       _cls(pct), _signed(pct), _cls(pnl), _signed(pnl), _e(r.get("覆盖"))))
    note = ('<div class="note">「浮动盈亏」= 现价/成本−1（成本为 FIFO 含费均价）；'
            '当日涨跌幅来自实时快照。</div>') if rows else ""
    table = "<table>%s%s</table>" % (head, "".join(body)) if rows else ""
    return _section("f", "F 持仓诊断", "来源：%s" % (f.get("来源") or "—"), table + note)


def _sec_g(g: Any) -> str:
    if isinstance(g, str):
        return _empty_section("G 明日预案与观察池", g)
    if not isinstance(g, dict) or not g:
        return _empty_section("G 明日预案与观察池", "（无数据）")
    pills = []
    for k in ("候选", "过期跳过", "换手口径", "数据截至"):
        if g.get(k) is not None:
            pills.append('<span class="pill%s">%s %s</span>'
                         % (" gold" if k == "换手口径" and g.get(k) != "free" else "",
                            _e(k), _e(g.get(k))))
    pool = g.get("观察池")
    table = ""
    if isinstance(pool, list) and pool and isinstance(pool[0], dict):
        body = "".join('<tr><td class="num">%d</td><td>%s</td><td>%s</td>'
                       '<td class="num up"><b>%s</b></td></tr>'
                       % (i + 1, _e(r.get("代码")), _e(r.get("名称")),
                          _signed(r.get("10日涨幅%")) if r.get("10日涨幅%") is not None else "—")
                       for i, r in enumerate(pool))
        table = ('<table><tr><th class="num">#</th><th>代码</th><th>名称</th>'
                 '<th class="num">10 日涨幅</th></tr>%s</table>' % body)
    caveat = ("" if str(g.get("换手口径")) == "free" else
              "⚠ 当前用「非限售流通股本」近似实际换手（分母偏大 → 换手偏低估）；"
              "补 Tushare token 后自动切真自由流通。")
    note = ('<div class="note">入选（全部满足）：热度 1~200 · 近 30 日涨停或炸板 ≥2 天 · '
            '近 30 日实际换手 ≥20% ≥2 天 · 均线完全多头 · 非 ST / 上市 ≥120 日 · 10 日涨幅 ≥20%。'
            + caveat + '</div>')
    return _section("g", "G 明日预案与观察池", "按 10 日涨幅取前 40",
                    '<div class="note" style="margin:0 0 10px">%s</div>%s%s'
                    % ("".join(pills), table, note))


def _sec_h(h: Any) -> str:
    """H 段：支持字符串占位，也支持 dict（检索/统计/分级列表）。"""
    if isinstance(h, str):
        return _empty_section("H 边际变化与消息面", h)
    if not isinstance(h, dict) or not h:
        return _empty_section("H 边际变化与消息面", "（无数据）")
    parts: List[str] = []
    for k, v in h.items():
        if isinstance(v, (list, tuple)):
            items = "".join('<li>%s</li>' % _md(x) for x in v if str(x).strip())
            if not items:
                continue
            parts.append('<div class="card" style="margin-bottom:10px"><b>%s</b>'
                         '<ul style="margin:8px 0 0;padding-left:20px;font-size:12.5px;'
                         'line-height:1.7">%s</ul></div>' % (_e(k), items))
        else:
            parts.append('<div class="driver"><b>%s：</b>%s</div>' % (_e(k), _md(v)))
    return _section("h", "H 边际变化与消息面", "规则分级", "".join(parts))


_KNOWN = {"date", "key_info", "conclusion", "generated_at", "phase",
          "segment", "segment_label", "CHAIN",
          "recent_days", "recent_ready", "A", "B", "C", "D", "E", "F", "G", "H"}


def _sec_extra(key: str, value: Any, anchor: str) -> str:
    """A~H 之外的段（周复盘的「周-情绪序列 / 周-主线」等）：按数据类型通用渲染。"""
    if isinstance(value, (list, tuple)) and value and isinstance(value[0], Mapping):
        headers = list(value[0].keys())[:8]
        head = "".join("<th>%s</th>" % _e(h) for h in headers)
        body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % _e(r.get(h)) for h in headers)
                       for r in value)
        inner = "<table><tr>%s</tr>%s</table>" % (head, body)
    elif isinstance(value, (list, tuple)):
        inner = "<ul>%s</ul>" % "".join("<li>%s</li>" % _md(x) for x in value)
    elif isinstance(value, Mapping):
        inner = "".join('<div class="driver"><b>%s：</b>%s</div>' % (_e(k), _md(v))
                        for k, v in value.items())
    else:
        inner = "<p>%s</p>" % _md(value)
    return _section(anchor, key, "", inner)


def _foot(data: Mapping[str, Any]) -> str:
    date = _e(data.get("date") or "")
    gen = _e(data.get("generated_at") or "—")
    return ('<div class="foot">'
            '<b>数据来源与口径：</b>同花顺官方 API（涨停/炸板/跌停池、涨停统计、指数快照）＋ '
            '同花顺网页（个股/概念/行业资金流：即时 / 3 / 5 / 10 / 20 日）＋ 新浪（指数与成交额）＋ '
            '东财 F10（自由流通股本，非限售口径）＋ 纸面账户（持仓）。<br>'
            '<b>结构：</b>关键信息 → 一句话结论 → A 大盘与情绪 → B 连板梯队 → C 主线 → D 资金 → '
            'E 亏钱效应 → F 持仓 → G 观察池 → H 消息面；全部由规则渲染（无大模型），'
            '数据日 <code>%s</code>。<br>'
            '<b>时间：</b>生成于 <code>%s</code> ｜ 当前 <code class="rnow">—</code>'
            '（页面会每秒自动刷新；静态文件则停在生成时刻）<br>'
            '<b>免责声明：</b>本报告仅用于研究复盘，不构成任何投资建议。'
            '</div>' % (date, gen))


_LIVE_CLOCK = """<script>
(function(){function p(n){return String(n).padStart(2,'0')}
function t(){var d=new Date(),s=d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+
p(d.getHours())+':'+p(d.getMinutes())+':'+p(d.getSeconds());
document.querySelectorAll('.rnow').forEach(function(el){el.textContent=s});}
t();setInterval(t,1000);})();
</script>"""

# 点「近 N 个交易日」时给个明确反馈：切日若要现场生成会等 30~60 秒，
# 没有遮罩用户会以为"点了没反应"（v7.46 修的就是这个体感）
_OVERLAY = """<div class="genmask" id="genmask" hidden><div class="box">
<div class="sp"></div><div class="t" id="gmTitle">正在生成报告…</div>
<div class="s" id="gmSub">首次生成约 30~60 秒，请勿关闭页面；已生成过的日期会秒开。</div>
</div></div><script>
(function(){
var TOKEN=new URLSearchParams(location.search).get('token');
document.querySelectorAll('.daybar a').forEach(function(a){
  // 切日链接是相对地址，必须把 token 带上，否则后端返回 {"error":"token 无效"}
  if(TOKEN){try{var u=new URL(a.getAttribute('href'),location.href);
    u.searchParams.set('token',TOKEN);a.setAttribute('href',u.pathname+u.search);}catch(e){}}
  a.addEventListener('click',function(){
    var m=document.getElementById('genmask');if(!m)return;
    var d=a.getAttribute('data-d')||'';var t=document.getElementById('gmTitle');
    if(t&&d.length===8)t.textContent='正在打开 '+d.slice(4,6)+'-'+d.slice(6)+' 的报告…';
    m.hidden=false;document.body.style.overflow='hidden';});
});})();
</script>"""


def _chain_cards(block: Mapping[str, Any]) -> str:
    boxes = []
    for i, L in enumerate(block.get("分层") or [], 1):
        chips = []
        for nd in (L.get("nodes") or []):
            chips.append('<div style="margin:6px 0 2px;font-size:12px;color:#8a6a1a;'
                         'font-weight:700">▶ %s</div>' % _e(nd.get("seg")))
            row = []
            for s in (nd.get("stocks") or []):
                st = s.get("status") or "—"
                pct = s.get("pct")
                if st == "涨停":
                    style = "background:#fdecec;border:1px solid #f3d0d0;color:#a51d1d"
                    badge = "涨停" + (str(s.get("boards_text") or ""))
                elif st == "炸板":
                    style = "background:#fdf3e6;border:1px solid #f0d9b8;color:#b8690f"
                    badge = "炸板"
                elif st == "跌停":
                    style = "background:#e8f6ef;border:1px solid #c8e6d8;color:#128a5b"
                    badge = "跌停"
                else:
                    style = "background:#fbfcfe;border:1px solid #e5e9ef;color:#5b6675"
                    badge = ""
                pct_txt = "—" if pct is None else ("%+.2f%%" % float(pct))
                extra = ""
                if st == "涨停":
                    extra = " · 封%.2f亿" % float(s.get("seal_yi") or 0)
                elif st == "炸板":
                    extra = " · 开板%s次" % (s.get("open_times") or "—")
                row.append('<span style="display:inline-block;%s;border-radius:8px;'
                           'padding:4px 8px;margin:3px 4px 3px 0;font-size:12px">'
                           '<b>%s</b>%s<br><span style="font-size:11px">%s%s</span></span>'
                           % (style, _e(s.get("name")),
                              (' <span style="font-size:10px;font-weight:800">%s</span>' % _e(badge))
                              if badge else "",
                              _e(pct_txt), _e(extra)))
            chips.append('<div style="display:flex;flex-wrap:wrap">%s</div>' % "".join(row))
        boxes.append('<div style="border:1px solid #e5e9ef;border-radius:12px;'
                     'padding:12px 14px;margin:10px 0;background:#fff">'
                     '<div style="display:flex;gap:10px;align-items:center;margin-bottom:6px">'
                     '<span style="width:24px;height:24px;border-radius:7px;background:#1f4e79;'
                     'color:#fff;display:inline-flex;align-items:center;justify-content:center;'
                     'font-size:12px;font-weight:800">%d</span>'
                     '<b style="font-size:14px;color:#1f4e79">%s</b>'
                     '<span style="font-size:11px;color:#8894a4;margin-left:auto">%s</span></div>'
                     '<div style="font-size:11.5px;color:#8894a4;margin-bottom:4px">%s</div>%s</div>'
                     % (i, _e(L.get("layer")), _e(L.get("desc")), _e(L.get("desc")),
                        "".join(chips)))
    return "".join(boxes)


def _sec_chain(d: Mapping[str, Any]) -> str:
    """产业链段：按当日主线筛出的链（≤2 条），每条含 5 日演进 + 层卡片 + 状态筹码。"""
    blocks = d.get("chains") or []
    head = ('<div class="driver"><b>当日主线：</b>%s　<b>链匹配：</b>%s</div>'
            % (_e(d.get("主线") or "—"), _e(d.get("匹配") or "—")))
    parts = [head]
    for b in blocks:
        evo = " ｜ ".join(_e(x) for x in (b.get("演进") or [])) or "（近 5 日无落库数据）"
        parts.append('<div style="margin-top:14px"><div style="display:flex;gap:10px;'
                     'align-items:center"><b style="font-size:15px;color:#1f4e79">%s</b>'
                     '<span style="font-size:11.5px;color:#8894a4">%s</span></div>'
                     '<div style="font-size:12px;color:#5b6675;margin-top:4px">'
                     '<b>近 5 日演进：</b>%s</div>%s</div>'
                     % (_e(b.get("名称") or b.get("key")), _e(b.get("摘要")), evo,
                        _chain_cards(b)))
    parts.append('<p style="font-size:11.5px;color:#8894a4;margin-top:8px">%s</p>'
                 % _e(d.get("口径") or ""))
    return _section("chain", "产业链（主线匹配 · 近5日演进）", "", "".join(parts))


_TPL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", "review.html")
_TPL_CACHE = {"mtime": None, "text": ""}


def _load_template() -> str:
    """读取页面模板（`templates/review.html`）；文件缺失时退回内联拼装（保证不中断）。"""
    try:
        mtime = os.path.getmtime(_TPL_PATH)
    except OSError:
        return ""
    if _TPL_CACHE["mtime"] != mtime:
        with open(_TPL_PATH, encoding="utf-8") as f:
            _TPL_CACHE.update(mtime=mtime, text=f.read())
    return _TPL_CACHE["text"]


def _validate_html(html: str, data: Mapping[str, Any], required: List[str]) -> None:
    """出稿自检：占位符残留 / 关键段落缺失，任一命中即报错（不放过半成品）。"""
    left = _PLACEHOLDER_RE.findall(html)
    if left:
        raise RuntimeError("模板占位符未替换：%s" % ", ".join(sorted(set(left))[:5]))
    missing = [k for k in required if k in data and ("id=\"%s\"" % _ANCHOR.get(k, k.lower()))
               not in html and ("<h2>%s " % k) not in html]
    if missing:
        raise RuntimeError("报告缺少段落：%s" % ", ".join(missing))


def _render_shell(data: Mapping[str, Any], sections: str, toc: str) -> str:
    tpl = _load_template()
    title = _e(data.get("date") or "")
    hero = _hero(data, toc)
    if not tpl:
        return ('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
                '<meta name="report-version" content="%s">'
                '<title>%s 中短线复盘</title><style>%s</style></head><body>'
                '<div class="wrap">%s%s%s%s%s</div>%s</body></html>'
                % (REPORT_VERSION, title, _CSS, hero, _timebar(data), _daystrip(data),
                   sections, _foot(data), _LIVE_CLOCK + _OVERLAY))
    out = tpl
    for k, v in (("{{VERSION}}", REPORT_VERSION), ("{{TITLE}}", title), ("{{HERO}}", hero),
                 ("{{TIMEBAR}}", _timebar(data)), ("{{DAYSTRIP}}", _daystrip(data)),
                 ("{{SECTIONS}}", sections), ("{{FOOT}}", _foot(data)),
                 ("{{SCRIPTS}}", _LIVE_CLOCK + _OVERLAY)):
        out = out.replace(k, v)
    return out


def render_html(data: Mapping[str, Any]) -> str:
    """把与 txt/md 相同的 `data` 渲染成单文件 HTML（模板 + 数据，无外部依赖）。"""
    builders = (("A", _sec_a), ("B", _sec_b), ("C", _sec_c), ("CHAIN", _sec_chain),
                ("D", _sec_d), ("E", _sec_e), ("F", _sec_f), ("G", _sec_g), ("H", _sec_h))
    keys = [k for k, _ in builders if k in data]
    sections = "".join(fn(data[k]) for k, fn in builders if k in data)
    extra_items: List[Any] = []
    extra_html: List[str] = []
    for i, (k, v) in enumerate(data.items()):
        if k in _KNOWN:
            continue
        a = "x%d" % i
        extra_items.append((a, k))
        extra_html.append(_sec_extra(k, v, a))
    toc = _toc(keys, extra_items)
    out = _render_shell(data, sections + "".join(extra_html), toc)
    _validate_html(out, data, [k for k, _ in builders])
    return out




