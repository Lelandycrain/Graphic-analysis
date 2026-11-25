# -*- coding: utf-8 -*-
"""【历史版本·已被取代】复盘报告：按因素专项（M/I/C/X）组织输出。

⚠️ 日常请用 `run_review_ths.py`（同花顺口径 + 26 因素 + 资金面/新闻面/主线支线）。
   本脚本保留仅用于与旧结论对比；见 docs/复盘脚本说明.md。

用法：py run_review_report.py [YYYYMMDD]      # 默认 20261123
依赖：_rv_data.json / _rv_aux.json（先跑 run_review_fetch.py、run_review_bars.py）
产物：output/review_<date>_v2.txt（只写当日文件，不覆盖历史）
"""
import glob
import json
import os
import sys
import time
from collections import Counter

import pandas as pd
import requests

from src.factors.concept_heat import chain_union, concept_hits
from src.factors.status import first_board_features, first_board_grade
from src.strategy.emotion_cycle import (
    advice as cycle_advice,
    allowed_modes,
    cycle_cap,
    label as cycle_label,
)

DATE = None                             # 由数据最后一天决定（见下）；可用 argv 覆盖
DATE_CN = ""
WEEKDAY_CN = ""

raw = json.load(open("_rv_data.json", encoding="utf-8"))
hist, members, board = raw["hist"], raw["members"], raw["board"]
dates = sorted(hist)
today = dates[-1]                       # **以实际数据最后一天为准**（避免标题与数据错位）
DATE = sys.argv[1] if len(sys.argv) > 1 else today
if DATE != today:
    print(f"[report] 注意：参数日期 {DATE} 与数据最后一天 {today} 不一致，以数据为准")
    DATE = today
DATE_CN = "%s-%s-%s" % (DATE[:4], DATE[4:6], DATE[6:])
WEEKDAY_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")[
    pd.Timestamp(DATE).weekday()]
zt = hist[today]["zt_pool"]
try:
    aux = json.load(open("_rv_aux.json", encoding="utf-8"))
except Exception:  # noqa: BLE001
    aux = {}
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}


def pctile(series, value, invert=False):
    s = [x for x in series if x is not None]
    if not s:
        return 50.0
    p = 100.0 * sum(1 for x in s if x <= value) / len(s)
    return 100.0 - p if invert else p


def getj(url, params, timeout=4):
    try:
        return requests.get(url, params=params, headers=UA, timeout=timeout).json()
    except Exception:  # noqa: BLE001
        return None


# 指数
idx = {}
for name, secid in (("上证指数", "1.000001"), ("深证成指", "0.399001"), ("创业板指", "0.399006")):
    d = ((getj("https://push2.eastmoney.com/api/qt/stock/get",
               {"secid": secid, "fields": "f43,f170"}) or {}).get("data") or {})
    if d.get("f43"):
        idx[name] = {"close": d["f43"] / 100.0, "pct": (d.get("f170") or 0) / 100.0}
    time.sleep(0.15)

# 指数兜底 1：ulist.np 批量报价（stock/get 的 f43 常被限流）
if not idx:
    js = getj("https://push2.eastmoney.com/api/qt/ulist.np/get",
              {"fltt": "2", "fields": "f2,f3,f12,f14",
               "secids": "1.000001,0.399001,0.399006"})
    for r in (((js or {}).get("data") or {}).get("diff") or []):
        if isinstance(r.get("f2"), (int, float)):
            idx[str(r.get("f14"))] = {"close": float(r["f2"]),
                                      "pct": float(r.get("f3") or 0)}

# 指数兜底 2：从简版报告（同日抓取）解析
if not idx:
    import re
    try:
        for line in open("output/review_%s.txt" % DATE, encoding="utf-8"):
            m = re.search(r"(上证指数|深证成指|创业板指)\s+收\s+([\d.]+)\s+涨跌\s+([+-][\d.]+)%", line)
            if m:
                idx[m.group(1)] = {"close": float(m.group(2)), "pct": float(m.group(3))}
    except Exception:  # noqa: BLE001
        pass

# 昨涨停今日表现
prev_pool = hist[dates[-2]]["zt_pool"] if len(dates) >= 2 else []
prem = None
if prev_pool:
    codes = [str(x.get("c")).zfill(6) for x in prev_pool]
    secids = ",".join(("1." if c.startswith("6") else "0.") + c for c in codes)
    rows = ((getj("https://push2.eastmoney.com/api/qt/ulist.np/get",
                  {"fltt": "2", "fields": "f3,f12", "secids": secids}) or {}).get("data") or {}).get("diff") or []
    ps = [float(r["f3"]) for r in rows if isinstance(r.get("f3"), (int, float))]
    if ps:
        prem = {"n": len(ps), "mean": sum(ps) / len(ps),
                "up": sum(1 for x in ps if x > 0) / len(ps),
                "dn": sum(1 for x in ps if x < 0) / len(ps)}

# T30（4 项代理 · 30 日分位）
rows = []
for d in dates:
    h = hist[d]
    z, zb, dt = h["zt_n"], h["zb_n"], h["dt_n"]
    rows.append({"date": d, "zt": z, "dt": dt, "maxb": h["max_board"], "lian": h["lianban_n"],
                 "zbr": zb / max(1, z + zb), "ratio": z / max(1, dt)})
df = pd.DataFrame(rows)
df_all = df.copy()
df = df[df["zt"] > 0].reset_index(drop=True)     # 只用"有数据"的交易日算分位（空日不参与）
w = {"zt": 25, "maxb": 20, "zbr": 15, "ratio": 10}
tot = sum(w.values())
df["T30"] = [(w["zt"] * pctile(df["zt"], r.zt) + w["maxb"] * pctile(df["maxb"], r.maxb)
              + w["zbr"] * pctile(df["zbr"], r.zbr, True)
              + w["ratio"] * pctile(df["ratio"], r.ratio)) / tot for r in df.itertuples()]
T = float(df["T30"].iloc[-1])
dT = T - float(df["T30"].iloc[-4]) if len(df) >= 4 else 0.0
zbr = float(df["zbr"].iloc[-1])

prem_pct = None if not prem else prem["mean"] / 100.0
if T < 45 and dT <= -10 and prem_pct is not None and prem_pct < 0:
    stage = "retreat"
elif T < 20 and dT <= 0:
    stage = "ice"
elif T >= 80 and zbr < 0.20:
    stage = "climax"
elif 45 <= T < 70 and dT > 0 and zbr < 0.30:
    stage = "fermentation"
elif 55 <= T < 80 and dT < 0:
    stage = "divergence"
elif 20 <= T < 45 and dT > 0:
    stage = "repair"
else:
    stage = "climax" if T >= 80 else ("fermentation" if dT > 0 else "divergence")

# 概念集中度（用正式模块，避免复盘逻辑与代码漂移）
zt_codes = {str(x.get("c")).zfill(6) for x in zt}
hits = concept_hits(zt_codes, members)
ROBOT = ("BK1145", "BK1184", "BK1100", "BK1793")
n_robot = chain_union(zt_codes, members, ROBOT, name="机器人链")["n_zt"]
ROBOT = ("BK1145", "BK1184", "BK1100", "BK1793")
robot_codes = set()
for k in ROBOT:
    robot_codes |= set((members.get(k) or {}).get("codes") or [])
n_robot = len(zt_codes & robot_codes)

# 概念涨幅榜兜底（两次不同编码；失败则留空）
if not board:
    for fs in ("m:90 t:3", "m:90+t:3"):
        js = getj("https://push2.eastmoney.com/api/qt/clist/get",
                  {"pn": "1", "pz": "15", "po": "1", "np": "1", "fltt": "2", "invt": "2",
                   "fid": "f3", "fs": fs, "fields": "f3,f12,f14,f104,f105"})
        board = [{"code": r.get("f12"), "name": r.get("f14"), "pct": r.get("f3"),
                  "up": r.get("f104"), "down": r.get("f105")}
                 for r in (((js or {}).get("data") or {}).get("diff") or [])]
        if board:
            break
        time.sleep(0.5)

n_valid = int((df["zt"] > 0).sum())
LOAD_TAGS = ("20240101_%s" % DATE, "20240101_20261123", "20240101_20261120")


def load(code):
    for tag in LOAD_TAGS:
        try:
            return pd.read_pickle("data/cache/bulk_hist/%s_%s.pkl" % (code, tag))
        except Exception:  # noqa: BLE001
            continue
    return None


info = {}
IDX_CACHE = {}
for _p in glob.glob("data/cache/index_dev/*.csv"):
    _code = os.path.basename(_p).split(".")[0]
    try:
        IDX_CACHE[_code] = pd.read_csv(_p, parse_dates=["date"])
    except Exception:  # noqa: BLE001
        continue
from src.factors.risk_filter import (  # noqa: E402
    abnormal_3d_threshold,
    abnormal_counts,
    compute_window_deviation,
    severe_thresholds,
)

from src.utils import get_benchmark_index, get_board, get_limit_pct  # noqa: E402,E501


def _dev_of(code: str, d: pd.DataFrame, px=None, pct=None):
    """严格口径：只认该股的板块基准指数；**缺失即 None，绝不用其它指数替代**。"""
    bcode = get_benchmark_index(code)
    idx_df = IDX_CACHE.get(bcode) if bcode else None
    if d is None or idx_df is None:
        return None, bcode
    dd = d.copy()
    last = pd.to_datetime(dd["date"], errors="coerce").max()
    if str(last)[:10] < DATE_CN and isinstance(px, (int, float)) and px and px > 0:
        dd = pd.concat([dd, pd.DataFrame([{
            "date": pd.Timestamp(DATE_CN), "open": None, "high": None, "low": None,
            "close": float(px), "volume": None, "amount": None, "turnover": None,
            "pct_chg": float(pct) if isinstance(pct, (int, float)) else None}])],
            ignore_index=True)
    # ① 数据完整性前置校验：个股日线必须覆盖到分析日，否则不计算
    _last = pd.to_datetime(dd["date"], errors="coerce").max()
    if _last is not None and str(_last.date()) < DATE_CN and not (
            isinstance(px, (int, float)) and px and px > 0):
        return {"code": code, "bench": bcode, "incomplete": True,
                "dev10": None, "dev30": None, "dev_ratio": None,
                "abn_up_10d": None, "abn_severe": False, "block_open": False,
                "bar_last": _last}, bcode
    r10 = compute_window_deviation(dd, idx_df, 10)
    r30 = compute_window_deviation(dd, idx_df, 30)
    if r10 is None or r30 is None:
        return None, bcode
    # 无涨跌幅限制（原文 5.4.5）：窗口内出现过超板块限制的涨跌幅 → 不纳入
    try:
        _lim = float(get_limit_pct(code))
        _pct = pd.to_numeric(dd.get("pct_chg"), errors="coerce").dropna().tail(30)
        if len(_pct) and float(_pct.abs().max()) / 100.0 > _lim + 0.005:
            return {"code": code, "bench": bcode, "excluded": True,
                    "dev10": None, "dev30": None, "dev_ratio": None,
                    "abn_up_10d": None, "abn_severe": False, "block_open": False,
                    "bar_last": pd.to_datetime(dd["date"], errors="coerce").max()}, bcode
    except Exception:  # noqa: BLE001
        pass
    th = severe_thresholds(get_board(code))
    ratio = max(r10["deviation"] / th["up_10d"], r30["deviation"] / th["up_30d"])
    abn = abnormal_counts(dd, idx_df, threshold=abnormal_3d_threshold(code),
                          board=get_board(code))
    return {"code": code, "bench": bcode, "dev10": r10["deviation"],
            "dev30": r30["deviation"], "dev_ratio": ratio,
            "abn_up_10d": None if abn is None else abn["up_count"],
            "abn_severe": bool(abn and abn["severe_up"]),
            "block_open": bool(abn and abn["severe_up"]) or ratio >= 1.0}, bcode

for x in zt:
    c = str(x.get("c")).zfill(6)
    rec = {"name": x.get("n"), "lbc": int(x.get("lbc") or 1), "fund": x.get("fund") or 0,
           "ltsz": x.get("ltsz") or 0, "fbt": x.get("fbt"), "zbc": int(x.get("zbc") or 0),
           "hy": x.get("hybk"), "lu20": 0, "p20": None, "pos60": None, "hist_max_board": 0,
           "dev10": None, "dev30": None, "dev_ratio": None, "dev_level": None, "block_open": False}
    d = load(c)
    rec["bar_last"] = (None if d is None or "date" not in d.columns
                       else pd.to_datetime(d["date"], errors="coerce").max())
    _bcode = get_benchmark_index(c)          # 严格：只用该股板块基准
    idx_df = IDX_CACHE.get(_bcode) if _bcode else None
    rec["bench"] = _bcode
    feats = first_board_features(d, c, index_df=idx_df) if d is not None else {}
    if d is not None and "close" in d.columns:
        cl = pd.to_numeric(d["close"], errors="coerce").dropna()
        if len(cl) > 21:
            rec["p20"] = float(cl.iloc[-1] / cl.iloc[-21] - 1)   # 20 日涨幅（不依赖 features 键名）
    for k_src, k_dst in (("pos60", "pos60"), ("lu20", "lu20"),
                         ("hist_max_board", "hist_max_board"),
                         ("dev10", "dev10"), ("dev30", "dev30"),
                         ("abn_up_10d", "abn_up_10d"), ("abn_severe", "abn_severe")):
        if k_src in feats and feats[k_src] is not None:
            rec[k_dst] = feats[k_src]
    g = first_board_grade(rec["lbc"], rec["pos60"], rec["p20"],
                          rec["lu20"], rec["hist_max_board"],
                          dev10=rec["dev10"], dev30=rec["dev30"],
                          abn_up_10d=rec.get("abn_up_10d"),
                          abn_severe=bool(rec.get("abn_severe")),
                          board_key=get_board(c))
    rec.update({"grade": g["label"], "dev_ratio": g["dev_ratio"],
                "dev_level": g["dev_level"], "block_open": g["block_open"]})
    info[c] = rec

cls = Counter(v["grade"] for v in info.values())



L = []
L.append("=" * 80)
L.append("A股复盘 %s（%s）｜按《A股短线交易知识问答》因素专项（M/I/C/X）组织"
         % (DATE_CN, WEEKDAY_CN))
L.append("=" * 80)
L.append("数据：东财涨停/炸板/跌停池（当日）+ 概念成分/涨幅榜 + 个股前复权日线（腾讯）；"
         "涨停池历史仅保留近 %d 个有效交易日" % n_valid)

L.append("\n## M 层（宏观：能不能做、能做多重）")
L.append("  M1 全球流动性：N/A（DXY/VIX/美债未取）")
L.append("  M2 货币信用：N/A（LPR/FR007/社融未取）")
L.append("  M3 政策与制度：T+1 + 涨跌停（主板10/创业科创20/北交30/沪深主板ST5）恒定；今日无规则变更")
L.append("  M4 经济周期：N/A")
L.append("  M5 时间日历：%s；距月末资金考核 %d 个交易日；无长假/交割"
         % (WEEKDAY_CN, len(pd.bdate_range(pd.Timestamp(DATE) + pd.Timedelta(days=1),
                                          pd.Timestamp(DATE).to_period("M").end_time.normalize()))))
L.append("  M6 事件：N/A")
L.append("  → **M 层今日无否决信号，也不提供加仓理由**（全部 N/A 或硬约束）")

L.append("\n## I 层（中观：做哪个方向）")
if idx:
    L.append("  I4 指数相对强度：" + " ｜ ".join("%s %+.2f%%" % (k, v["pct"]) for k, v in idx.items()))
    rank_idx = sorted(idx.items(), key=lambda kv: -kv[1]["pct"])
    L.append("     → 强弱：%s → **%s**"
             % (" > ".join(k for k, _ in rank_idx),
                "成长/小盘占优" if rank_idx[0][0] == "创业板指" else
                "大盘/权重占优" if rank_idx[0][0] == "上证指数" else "深市占优（中盘）"))
if board:
    L.append("  I2 概念强度榜（Top8，剔除“昨日xx”类回溯概念）：")
    shown = 0
    for b in board:
        nm = str(b.get("name") or "")
        if nm.startswith("昨日") or shown >= 8:
            continue
        L.append("     %-12s %+5.2f%%  涨/跌 %s/%s" % (nm, b.get("pct") or 0, b.get("up"), b.get("down")))
        shown += 1
else:
    L.append("  I2 概念涨幅榜：N/A（clist 接口限流）；改用**“涨停/成分”比例**作强度代理：")
    for k in ("BK1184", "BK1145", "BK1100", "BK1793", "BK1761"):
        m = members.get(k) or {}
        if not m.get("n"):
            continue
        hit = len(zt_codes & set(m["codes"]))
        L.append("     %-10s 涨停 %2d / 成分 %3d = **%.0f%%**"
                 % (m["name"], hit, m["n"], 100.0 * hit / m["n"]))
L.append("     → **机器人链（执行器+人形+减速器+物理AI）合计命中 %d 家 / %d = %.0f%%**（去重）"
         % (n_robot, len(zt), 100.0 * n_robot / len(zt)))
L.append("  I5 概念集中度（今日 %d 家涨停 → 概念命中家数；仅覆盖 %d 个概念，是下界）："
         % (len(zt), len(hits)))
for h in hits[:8]:
    L.append("     %-12s 成分%3d → 涨停 **%2d 家**（%.0f%%）"
             % (h["name"], h["n_member"], h["n_zt"], 100.0 * h["n_zt"] / len(zt)))
L.append("  I1/I3/I6：N/A（商品链/估值分位/北向·ETF 未取）")

# ---- 产业链传导（chain_heat）：当日资金在「下游/中游/上游/配套」哪一段 ----
try:
    from src.factors.chain_heat import (
        board_heat,
        chain_strength,
        format_board_line,
        format_chain_line,
        format_wind_line,
        list_themes,
        load_cached_members,
        load_cached_regions,
        load_industry_members,
        merge_members,
        tag_coverage,
        wind_summary,
    )

    _zt_rows = [{"code": x.get("c"), "name": x.get("n"), "lbc": x.get("lbc")} for x in zt]
    _zb_rows = [{"code": x.get("c"), "name": x.get("n")}
                for x in (hist[today].get("zb_pool") or [])]
    _themes = list_themes()
    _cached = load_cached_members()
    _ind = load_industry_members()
    _members_all = merge_members(members, _cached, industry=_ind)
    if _themes and _zt_rows:
        _cache_tag = ("链成分缓存 %s/%s（%d 个概念）"
                      % ((_cached.get("_meta") or {}).get("fetched"),
                         (_cached.get("_meta") or {}).get("source") or "?",
                         len([k for k in _cached if not k.startswith("_")]))
                      if _cached else "未抓链成分缓存（跑 `py run_chain_fetch.py`）")
        # 口径：逐环节自动（概念优先，缺失退行业），并统计各来源环节数
        _tf = "auto"
        _rank = []
        for _t in _themes:
            _r = chain_strength(_t, _zt_rows, _members_all, zb_rows=_zb_rows, tag_field=_tf)
            _rank.append((_r.get("n_chain_zt") or 0, _t, _r))
        _rank.sort(reverse=True, key=lambda x: x[0])
        _seg = _rank[0][2] if _rank else {}
        _mode = ("混合口径（概念环节 %d / 行业兜底 %d / 无数据 %d）"
                 % (_seg.get("n_concept_seg", 0), _seg.get("n_ind_seg", 0),
                    _seg.get("n_none_seg", 0))) if _seg else "无数据"
        L.append("  I5 产业链传导（chain_map %d 条链；%s；%s；输入=涨停 %d + 炸板 %d）："
                 % (len(_themes), _cache_tag, _mode, len(_zt_rows), len(_zb_rows)))
        try:
            L.append("     " + format_wind_line(
                wind_summary(_zt_rows, _members_all, zb_rows=_zb_rows, tag_field=_tf)))
        except Exception:  # noqa: BLE001
            pass
        for _n, _t, _r in _rank[:2]:
            L.append("     " + format_chain_line(_r))
            for _row in _r["rows"]:
                if _row["n_zt"] == 0 and _row.get("n_zb", 0) == 0:
                    continue
                L.append("       · [%s]%s·%s：涨停 %d/%d（%s）最高 %d 板｜炸板 %d（炸板率 %s）｜%s%s"
                         % ("概念" if _row.get("source") == "concept" else "行业",
                            _row["role_cn"], _row["segment"], _row["n_zt"],
                            _row["n_member"],
                            "n/a" if _row["ratio_of_member"] is None
                            else "%.0f%%" % (100 * _row["ratio_of_member"]),
                            _row["max_board"], _row.get("n_zb", 0),
                            "n/a" if _row.get("zb_rate") is None
                            else "%.0f%%" % (100 * _row["zb_rate"]),
                            "、".join(_row["reps"]) or "-",
                            ("｜炸:" + "、".join(_row.get("zb_reps") or []))
                            if _row.get("zb_reps") else ""))
        _miss = sorted({t for _, _, _r in _rank for t in _r.get("missing_tags") or []})
        if _miss:
            L.append("       ⚠️ chain_map 中未匹配到的概念标签（需按东财实际名称校正）：%s"
                     % "、".join(_miss[:8]))
        L.append("     → 位置读数只做**归因**（I1 已证产业景气对未来收益无解释力），不进打分")
        # ---- 地域板块（题材炒作常按地域走）----
        _regions = load_cached_regions()
        if _regions:
            L.append("  " + format_board_line(
                board_heat(_regions, _zt_rows, _zb_rows, top=6), "I5 地域板块（涨停/炸板家数）"))
        else:
            L.append("  I5 地域板块：N/A（先跑 `py run_chain_fetch.py --with-regions` 抓一次）")

        # ---- 行业分布（同花顺三级，v6.35）----
        try:
            _ind_map = json.load(open("data/cache/ths_industry_map.json", encoding="utf-8"))
            _inds = _ind_map.get("industries") or {}
            _ind_members = {}
            for _h1, _v1 in _inds.items():
                for _h2, _v2 in _v1.items():
                    for _h3, _codes in _v2.items():
                        _ind_members[_h3] = {"name": _h3, "codes": _codes}
            if _ind_members:
                L.append("  " + format_board_line(
                    board_heat(_ind_members, _zt_rows, _zb_rows, top=6, min_member=3),
                    "I5 行业分布（同花顺三级，涨停/炸板家数）"))
        except Exception:  # noqa: BLE001
            pass
except Exception as _e:  # noqa: BLE001
    L.append("  I5 产业链传导：N/A（%s）" % type(_e).__name__)

L.append("\n## C 层（标的：做哪一只）")
L.append("  C5 位置分布（今日涨停股 60 日位置）：")
bins = {"<20%": 0, "20-50%": 0, "50-80%": 0, ">=80%": 0}
for v in info.values():
    p = v["pos60"]
    if p is None:
        continue
    bins["<20%" if p < 0.2 else "20-50%" if p < 0.5 else "50-80%" if p < 0.8 else ">=80%"] += 1
for k, v in bins.items():
    L.append("     %-8s %d 家" % (k, v))
L.append("  C6 地位 / 首板重分类（连板≥2 归“连板”；首板再看位置/20日涨幅/20日涨停/历史最高板）：")
L.append("     分类：" + " ｜ ".join("%s %d" % (k, v) for k, v in cls.most_common()))
for c in ("000530", "002242", "002685", "002148"):
    v = info.get(c)
    if not v:
        L.append("     %s 不在今日涨停池（若为近期强势股，见下方“偏离红线”监控）" % c)
        continue
    dev = ""
    if v.get("dev_ratio") is not None:
        dev = "｜dev10 %s / dev30 %s（红线 %.1f%%）" % (
            "n/a" if v.get("dev10") is None else "%+.2f%%" % (100 * v["dev10"]),
            "n/a" if v.get("dev30") is None else "%+.2f%%" % (100 * v["dev30"]),
            100 * v["dev_ratio"])
    L.append("     %s %-6s %d板 位置%s 20日%s 20日涨停%d次 历史最高%d板%s → **%s**"
             % (c, v["name"], v["lbc"],
                "n/a" if v["pos60"] is None else "%5.1f%%" % (100 * v["pos60"]),
                "n/a" if v["p20"] is None else "%+6.1f%%" % (100 * v["p20"]),
                v["lu20"], v["hist_max_board"], dev, v["grade"]))
L.append("     ——“高位首板/反包”不是低位首板：上方有套牢/获利盘，次日溢价与容错都更差（C5/C6 结论）")

_prev_names = {}
for _dk in sorted(hist.keys())[-6:]:
    for _x in ((hist[_dk] or {}).get("zt_pool") or []):
        _prev_names[str(_x.get("c")).zfill(6)] = _x.get("n")
_watch_codes = sorted(set(_prev_names) - set(info))
_snap = {}
if _watch_codes:
    for _i in range(0, len(_watch_codes), 90):
        _chunk = _watch_codes[_i:_i + 90]
        _secids = ",".join(("1." if c.startswith("6") else "0.") + c for c in _chunk)
        _js = getj("https://push2.eastmoney.com/api/qt/ulist.np/get",
                   {"fltt": "2", "fields": "f2,f3,f12", "secids": _secids}, timeout=6)
        for _r in (((_js or {}).get("data") or {}).get("diff") or []):
            _snap[str(_r.get("f12")).zfill(6)] = (_r.get("f2"), _r.get("f3"))
_watch = []
for c in _watch_codes:
    d = load(c)
    if d is None:
        continue
    _px, _pct = _snap.get(c, (None, None))
    _v, _b = _dev_of(c, d, _px, _pct)
    if _v:
        _last = pd.to_datetime(d["date"], errors="coerce").max()
        _watch.append(dict(_v, name=_prev_names.get(c) or c, pct=_pct, in_zt=False,
                           bar_last=_last))
_all_dev = [(c, v, True) for c, v in info.items() if v.get("dev_ratio") is not None]
_all_dev += [(v["code"], v, False) for v in _watch]
if _all_dev:
    hot = sum(1 for _, v, _z in _all_dev if v.get("dev_ratio") is not None and v["dev_ratio"] >= 0.80)
    red = sum(1 for _, v, _z in _all_dev
              if (v.get("dev_ratio") or 0) >= 1.0 or (v.get("block_open") and not v.get("abn_severe")))
    abn_n = sum(1 for _, v, _z in _all_dev if v.get("abn_severe"))
    excl_n = sum(1 for _, v, _z in _all_dev if v.get("excluded"))
    inc_n = sum(1 for _, v, _z in _all_dev if v.get("incomplete"))
    L.append("  **偏离红线（10/30 日·区间涨跌幅相减·含复利；严格基准，缺失即 N/A）**：")
    L.append("     可算 %d 只（今日涨停 %d + 近期涨停但今日未涨停 %d；另 **%d 只因无涨跌幅限制不纳入**、"
             "**%d 只日线未到 %s 不计算**）→ "
             "≥80%% 的 **%d 只**（禁隔夜）、"
             "≥100%% 的 **%d 只**（X7 禁开仓）、**达官方次数（主板 4 次 / 创业板·科创板 3 次）的 %d 只**"
             "（严重异动·重点监控）"
             % (len(_all_dev) - excl_n - inc_n,
                sum(1 for _, v, z in _all_dev if z and not v.get("excluded") and not v.get("incomplete")),
                sum(1 for _, v, z in _all_dev if (not z) and not v.get("excluded") and not v.get("incomplete")),
                excl_n, inc_n, DATE_CN, hot, red, abn_n))
    _top = sorted(_all_dev, key=lambda kv: (-int(bool(kv[1].get("abn_severe"))),
                                            -(kv[1].get("dev_ratio") or 0)))[:5]
    _stale = [(_c, _v) for _c, _v, _z in _all_dev
              if getattr(_v.get("bar_last"), "date", None) is not None
              and str(_v["bar_last"].date()) < DATE_CN]
    if _stale:
        _names = "、".join("%s(%s)" % (_c, _v["bar_last"].date()) for _c, _v in _stale[:10])
        L.append("     ⚠️ 日线未到 %s（这些票的偏离值是前一交易日口径，不是当日）：共 **%d 只**；"
                 % (DATE_CN, len(_stale)) + _names +
                 ("…等" if len(_stale) > 10 else ""))
    for c, v, z in _top:
        if v.get("dev_ratio") is None:
            continue
        abn = v.get("abn_up_10d")
        abn_s = ("｜10日内 %d 次同向异动★严重异动/重点监控" % abn) if v.get("abn_severe") else (
            "｜10日内 %d 次同向异动" % abn if abn is not None else "")
        L.append("     %s %-6s %s dev10 %s / dev30 %s（红线 %0.1f%%）%s"
                 % (c, v.get("name") or "",
                    "涨停  " if z else "未涨停",
                    "n/a" if v.get("dev10") is None else "%+.2f%%" % (100 * v["dev10"]),
                    "n/a" if v.get("dev30") is None else "%+.2f%%" % (100 * v["dev30"]),
                    100 * v["dev_ratio"], abn_s))
else:
    L.append("  **偏离红线**：N/A（缺板块基准指数历史 → 先跑 `py run_review_index.py`；不做指数替代）")
L.append("  C1~C4：N/A（财务/治理/估值未取）")

L.append("\n## X 层（执行：何时、多重、能否成交）")
L.append("  X1 情绪：**T=%.1f（%d 日分位·4 项代理）**，ΔT=%+.1f → 阶段 **%s**" % (T, n_valid, dT, stage))
L.append("     读数：涨停 %d｜炸板 %d（率 %.1f%%）｜跌停 %d｜最高 %d 板｜连板 %d 家"
         % (hist[today]["zt_n"], hist[today]["zb_n"], 100 * zbr, hist[today]["dt_n"],
            hist[today]["max_board"], hist[today]["lianban_n"]))
if len(df) >= 2:
    prev5 = df.iloc[:-1].tail(5)
    L.append("     **前 5 日均值：涨停 %.0f / 跌停 %.0f / 最高 %.1f 板 → 今日 %d / %d / %d**"
             % (prev5["zt"].mean(), prev5["dt"].mean(), prev5["maxb"].mean(),
                hist[today]["zt_n"], hist[today]["dt_n"], hist[today]["max_board"]))
    L.append("     → 今日涨停 %d 家（前 5 日均值 %.0f，%s）｜跌停 %d 家（前 5 日均值 %.0f）"
             "｜最高 %d 板（前 5 日均值 %.1f）"
             % (hist[today]["zt_n"], prev5["zt"].mean(),
                "放量升温" if hist[today]["zt_n"] > prev5["zt"].mean() + 0.5 else
                "缩量降温" if hist[today]["zt_n"] < prev5["zt"].mean() - 0.5 else "量能持平",
                hist[today]["dt_n"], prev5["dt"].mean(),
                hist[today]["max_board"], prev5["maxb"].mean()))
    hot = prev5.loc[prev5["dt"].idxmax()]
    L.append("     → 前 5 日跌停最重的一天是 %s（%d 家），今日跌停 %d 家；"
             "涨停 %d 家 vs 前 5 日均值 %.0f → 情绪%s"
             % (hot["date"], int(hot["dt"]), hist[today]["dt_n"], hist[today]["zt_n"],
                prev5["zt"].mean(),
                "较上周抬升" if hist[today]["zt_n"] > prev5["zt"].mean() + 0.5 else
                "较上周回落" if hist[today]["zt_n"] < prev5["zt"].mean() - 0.5 else "与前 5 日持平"))
if prem:
    L.append("     昨涨停(%s) %d 家 → 今日 %+.2f%%，上涨 %.0f%% / 下跌 %.0f%%"
             % (dates[-2], prem["n"], prem["mean"], 100 * prem["up"], 100 * prem["dn"]))
    L.append("     （接口分页偶有差异：明细条数可能少于池内家数，均值按返回样本计）")

# 晋级率（口径：不用 zttj.days>=2，它含“3天2板”等非连续口径会虚高）
lian_n = int(hist[today]["lianban_n"])
if prev_pool:
    L.append("     晋级率（昨涨停 %d 家 → 今连板 %d 家）= %.0f%%"
             % (len(prev_pool), lian_n, 100.0 * lian_n / len(prev_pool)))
    if prem and prem["n"] < len(prev_pool):
        L.append("     （溢价样本 %d 家：%d 只未返回报价，未计入均值）"
                 % (prem["n"], len(prev_pool) - prem["n"]))
if zbr >= 0.40:
    L.append("     ⚠️ 炸板率 %.1f%% ≥40%%：**分歧特征**（封板不稳、次日兑现压力大）；"
             "该读数不参与阶段标签，只作执行提示" % (100 * zbr))


def slot(t):
    t = int(t or 0)
    return ("09:25竞价" if t < 93000 else "09:30-10:00" if t < 100000 else
            "10:00-11:30" if t < 113000 else "13:00-14:00" if t < 140000 else "14:00后")


sc = Counter(slot(x.get("fbt")) for x in zt)
L.append("  X2 买点（首封时间分布 → 打板可成交性）：")
for k, v in sc.most_common():
    L.append("     %-12s %d 家（%.0f%%）" % (k, v, 100.0 * v / len(zt)))
L.append("     → 早盘封板（含竞价）%.0f%%：接力资金集中在开盘 30 分钟；午后封板 %.0f%%：尾盘偷袭，次日兑现压力更大"
         % (100.0 * (sc.get("09:25竞价", 0) + sc.get("09:30-10:00", 0)) / len(zt),
            100.0 * (sc.get("13:00-14:00", 0) + sc.get("14:00后", 0)) / len(zt)))
cap = cycle_cap(stage)
L.append("  X3 卖出：阶段=%s（%s）；T=%.1f、ΔT=%+.1f → %s"
         % (stage, cycle_label(stage), T, dT,
            "次日冲高先减、不追隔夜" if (T >= 70 or dT >= 10)
            else "按 3 日/止损 3% 执行，不主动加仓"))
L.append("  X4 仓位：cycle_cap=%.2f → 单票 ≤30%%、单笔风险 ≤1%%；允许模式：%s"
         % (cap, "、".join(k for k, v in allowed_modes(stage).items() if v) or "无（空仓）"))
L.append("     策略提示：%s" % cycle_advice(stage))
L.append("  X5 成本：N/A（未计当日换手/滑点）")
L.append("  X6 可成交：竞价一字 %d 家（%.0f%%）；封单/流通中位数 %.2f%%"
         % (sc.get("09:25竞价", 0), 100.0 * sc.get("09:25竞价", 0) / len(zt),
            float(pd.Series([100.0 * (x.get("fund") or 0) / max(1.0, x.get("ltsz") or 1)
                             for x in zt]).median())))
L.append("  X7 排雷：连板≥3 **%d 家**（禁隔夜档）｜位置≥80%% 的涨停股 **%d 家**"
         % (sum(1 for v in info.values() if v["lbc"] >= 3), bins[">=80%"]))

L.append("\n## X0 研究过程（口径缺陷，必须声明）")
L.append("  1) **T 是 %d 日分位、4 项代理**（缺“昨涨停溢价/大面率”两项权重），与代码 60 日 6 项口径**不可直接比较**" % n_valid)
L.append("  2) 概念只覆盖 %d 个（东财概念共 375），集中度是**下界**" % len(members))
L.append("  3) 人气榜接口被封、北向停披、财务/估值未取 → C1~C4、I1/I3/I6、X5 全部 N/A")
L.append("  4) 个股日线为腾讯前复权，今日行**无量能**（仅收盘/涨跌幅）→ 量比、换手不可算")
L.append("  5) 跌停明细返回 0 条，跌停家数取接口 tc=%d" % hist[today]["dt_n"])
L.append("  6) **首板/位置口径的日线截至 %s**（覆盖 %d/%d）；其余因腾讯 WAF（HTTP 501 反爬页）与东财 kline 断连未取，"
         "冷却后重跑 `run_review_bars.py` 可断点续传"
         % (str(max([v["bar_last"] for v in info.values() if v.get("bar_last") is not None],
                    default="n/a"))[:10],
            sum(1 for v in info.values() if v.get("bar_last") is not None), len(info)))

open("output/review_%s_v2.txt" % DATE, "w", encoding="utf-8", newline="").write("\n".join(L) + "\n")
print("[report] 已写入 output/review_%s_v2.txt" % DATE)
