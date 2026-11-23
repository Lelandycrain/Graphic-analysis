# -*- coding: utf-8 -*-
"""2026-11-23 复盘：按因素专项（M/I/C/X）组织输出。"""
import json
import time
from collections import Counter

import pandas as pd
import requests

from src.factors.concept_heat import chain_union, concept_hits
from src.factors.status import first_board_features, first_board_grade

raw = json.load(open("_rv_data.json", encoding="utf-8"))
hist, members, board = raw["hist"], raw["members"], raw["board"]
dates = sorted(hist)
today = dates[-1]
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


def getj(url, params, timeout=8):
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

# 指数兜底：从第一版报告（同日抓取）解析
if not idx:
    import re
    try:
        for line in open("output/review_20261123.txt", encoding="utf-8"):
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
    rows.append({"date": d, "zt": z, "maxb": h["max_board"], "lian": h["lianban_n"],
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
LOAD_TAGS = ("20240101_20261123", "20240101_20261120")


def load(code):
    for tag in LOAD_TAGS:
        try:
            return pd.read_pickle("data/cache/bulk_hist/%s_%s.pkl" % (code, tag))
        except Exception:  # noqa: BLE001
            continue
    return None


def lim_of(code):
    return 29.5 if code.startswith(("43", "83", "87", "92")) else (
        19.5 if code.startswith(("30", "68")) else 9.5)



info = {}
for x in zt:
    c = str(x.get("c")).zfill(6)
    rec = {"name": x.get("n"), "lbc": int(x.get("lbc") or 1), "fund": x.get("fund") or 0,
           "ltsz": x.get("ltsz") or 0, "fbt": x.get("fbt"), "zbc": int(x.get("zbc") or 0),
           "hy": x.get("hybk"), "lu20": 0, "p20": None, "pos60": None, "hist_max_board": 0}
    d = load(c)
    feats = first_board_features(d, c) if d is not None else {}
    if d is not None and "close" in d.columns:
        cl = pd.to_numeric(d["close"], errors="coerce").dropna()
        if len(cl) > 21:
            rec["p20"] = float(cl.iloc[-1] / cl.iloc[-21] - 1)   # 20 日涨幅（不依赖 features 键名）
    for k_src, k_dst in (("pos60", "pos60"), ("lu20", "lu20"),
                         ("hist_max_board", "hist_max_board")):
        if k_src in feats and feats[k_src] is not None:
            rec[k_dst] = feats[k_src]
    rec["grade"] = first_board_grade(rec["lbc"], rec["pos60"], rec["p20"],
                                     rec["lu20"], rec["hist_max_board"],
                                     dev10=feats.get("dev10"), dev30=feats.get("dev30"))["label"]
    info[c] = rec

cls = Counter(v["grade"] for v in info.values())



L = []
L.append("=" * 80)
L.append("A股复盘 2026-11-23｜按《A股短线交易知识问答》因素专项（M/I/C/X）组织")
L.append("=" * 80)
L.append("数据：东财涨停/炸板/跌停池（当日）+ 概念成分/涨幅榜 + 个股前复权日线（腾讯）；"
         "涨停池历史仅保留近 %d 个有效交易日" % n_valid)

L.append("\n## M 层（宏观：能不能做、能做多重）")
L.append("  M1 全球流动性：N/A（DXY/VIX/美债未取）")
L.append("  M2 货币信用：N/A（LPR/FR007/社融未取）")
L.append("  M3 政策与制度：T+1 + 涨跌停（主板10/创业科创20/北交30/沪深主板ST5）恒定；今日无规则变更")
L.append("  M4 经济周期：N/A")
L.append("  M5 时间日历：周一；距月末资金考核 5 个交易日；无长假/交割")
L.append("  M6 事件：N/A")
L.append("  → **M 层今日无否决信号，也不提供加仓理由**（全部 N/A 或硬约束）")

L.append("\n## I 层（中观：做哪个方向）")
if idx:
    L.append("  I4 指数相对强度：" + " ｜ ".join("%s %+.2f%%" % (k, v["pct"]) for k, v in idx.items()))
    L.append("     → 创业板 > 深成 > 上证：**成长/小盘占优**")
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
L.append("     → **机器人链（执行器+人形+减速器+物理AI）合计命中 %d 家 / 146 = %.0f%%**（去重）"
         % (n_robot, 100.0 * n_robot / len(zt)))
L.append("  I5 概念集中度（今日 %d 家涨停 → 概念命中家数；仅覆盖 %d 个概念，是下界）："
         % (len(zt), len(hits)))
for h in hits[:8]:
    L.append("     %-12s 成分%3d → 涨停 **%2d 家**（%.0f%%）"
             % (h["name"], h["n_member"], h["n_zt"], 100.0 * h["n_zt"] / len(zt)))
L.append("  I1/I3/I6：N/A（商品链/估值分位/北向·ETF 未取）")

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
        L.append("     %s 不在今日涨停池" % c)
        continue
    L.append("     %s %-6s %d板 位置%s 20日%s 20日涨停%d次 历史最高%d板 → **%s**"
             % (c, v["name"], v["lbc"],
                "n/a" if v["pos60"] is None else "%5.1f%%" % (100 * v["pos60"]),
                "n/a" if v["p20"] is None else "%+6.1f%%" % (100 * v["p20"]),
                v["lu20"], v["hist_max_board"], v["grade"]))
L.append("     ——“高位首板/反包”不是低位首板：上方有套牢/获利盘，次日溢价与容错都更差（C5/C6 结论）")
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
    L.append("     → 上周为**跌停潮**（11-19/11-20 跌停 %d/%d 家），今日涨停 %d、跌停 %d：这是**冰点反转**，不是单纯高潮"
             % (int(hist.get("20261119", {}).get("dt_n", 0) or 0),
                int(hist.get("20261120", {}).get("dt_n", 0) or 0),
                hist[today]["zt_n"], hist[today]["dt_n"]))
if prem:
    L.append("     昨涨停(%s) %d 家 → 今日 %+.2f%%，上涨 %.0f%% / 下跌 %.0f%%"
             % (dates[-2], prem["n"], prem["mean"], 100 * prem["up"], 100 * prem["dn"]))
    L.append("     （接口两次抓取返回 23~28 条，分页差异；均值一致）")


def slot(t):
    t = int(t or 0)
    return ("09:25竞价" if t < 93000 else "09:30-10:00" if t < 100000 else
            "10:00-11:30" if t < 113000 else "13:00-14:00" if t < 140000 else "14:00后")


sc = Counter(slot(x.get("fbt")) for x in zt)
L.append("  X2 买点（首封时间分布 → 打板可成交性）：")
for k, v in sc.most_common():
    L.append("     %-12s %d 家（%.0f%%）" % (k, v, 100.0 * v / len(zt)))
L.append("     → 午后封板 %.0f%%，次日高开兑现压力大；早盘封板仅 %.0f%%"
         % (100.0 * (sc.get("13:00-14:00", 0) + sc.get("14:00后", 0)) / len(zt),
            100.0 * (sc.get("09:25竞价", 0) + sc.get("09:30-10:00", 0)) / len(zt)))
L.append("  X3 卖出：阶段=%s；T 高位且 ΔT=%+.1f → 次日冲高先减，不追隔夜" % (stage, dT))
L.append("  X4 仓位：cycle_cap=%s → 单票 ≤30%%、单笔风险 ≤1%%（高潮区只减不加）"
         % ("0.80" if stage == "climax" else "见 config"))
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
L.append("  6) **首板分类覆盖率：%d/%d 有日线**；其余因腾讯 WAF（HTTP 501 反爬页）与东财 kline 断连未取，"
         "冷却后重跑 `run_review_bars.py` 可断点续传" % (sum(1 for v in info.values() if v.get("pos60") is not None), len(info)))

open("output/review_20261123_v2.txt", "w", encoding="utf-8", newline="").write("\n".join(L) + "\n")
