# -*- coding: utf-8 -*-
"""判定「X字辈」是否成立：涨停池命中率 vs 全 A 基准率 + 二项检验。

用法：
    py run_name_meme_check.py 20261126 金     # 判定单字
    py run_name_meme_check.py 20261126 --scan # 自动扫描所有字，按 z 排序（推荐）

为什么必须算基准率：
    「名字带金」本身就是常见字（全 A 2.9%），涨停里出现几个不代表「金字辈」成立。
    只有 观测率 ≫ 基准率 且 z ≥ 2.33（1% 显著）才能说"成立"。
全 A 名称会缓存到 `data/cache/all_a_names.json`（复盘也复用它）。
"""
from __future__ import annotations

import io
import json
import math
import os
import sys
from collections import Counter

import requests

DATE = sys.argv[1] if len(sys.argv) > 1 else ""
ARG = sys.argv[2] if len(sys.argv) > 2 else "--scan"
UA = {"User-Agent": "Mozilla/5.0",
      "Referer": "https://vip.stock.finance.sina.com.cn/mkt/"}
SINA = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
        "Market_Center.getHQNodeData?page=%d&num=100&sort=symbol&asc=1&node=hs_a"
        "&symbol=&_s_r_a=page")
THS = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
       "Referer": "https://data.10jqka.com.cn/"}
F = ("199112,10,9001,330323,330324,330325,9002,330329,133971,133970,"
     "1968584,3475914,9004,9005")
NAMES_CACHE = os.path.join("data", "cache", "all_a_names.json")


def all_a_names(force: bool = False):
    """优先库 t_sec_info；空则缓存 all_a_names.json；再空则新浪抓取。"""
    if not force:
        try:
            from src.data import compat as _compat
            d = _compat.all_a_names_list()
            if len(d) > 3000:
                return [(x[0], x[1]) for x in d]
        except Exception:  # noqa: BLE001
            pass
    if not force and os.path.exists(NAMES_CACHE):
        try:
            d = json.load(io.open(NAMES_CACHE, encoding="utf-8"))
            if len(d) > 3000:
                return [(x[0], x[1]) for x in d]
        except Exception:  # noqa: BLE001
            pass
    out, page = [], 1
    while page <= 80:
        try:
            r = requests.get(SINA % page, headers=UA, timeout=12)
            arr = json.loads(r.text) if r.text.strip().startswith("[") else []
        except Exception:  # noqa: BLE001
            break
        if not arr:
            break
        for x in arr:
            out.append((str(x.get("code")).zfill(6), x.get("name") or ""))
        page += 1
    if len(out) > 3000:
        os.makedirs(os.path.dirname(NAMES_CACHE), exist_ok=True)
        io.open(NAMES_CACHE, "w", encoding="utf-8").write(
            json.dumps(out, ensure_ascii=False))
    return out


def zt_names(date):
    out = []
    for pg in (1, 2, 3):
        u = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=%d&limit=100"
             "&field=%s&filter=HS,GEM2STAR&order_field=330324&order_type=0&date=%s"
             % (pg, F, date))
        d = (requests.get(u, headers=THS, timeout=12).json() or {}).get("data") or {}
        info = d.get("info") or []
        out += [(str(x.get("code")).zfill(6), x.get("name") or "") for x in info]
        if len(out) >= int((d.get("page") or {}).get("total") or 0) or not info:
            break
    return out


def stat_char(ch: str, uni: list, zt: list):
    """单字检验：返回 (基准率, 观测率, z, 涨停命中数, 期望数)。"""
    base = sum(1 for _, n in uni if ch in n)
    hit = sum(1 for _, n in zt if ch in n)
    p0 = base / len(uni) if uni else 0.0
    p1 = hit / len(zt) if zt else 0.0
    se = math.sqrt(p0 * (1 - p0) / len(zt)) if (0 < p0 < 1 and zt) else 0.0
    return p0, p1, ((p1 - p0) / se if se else 0.0), hit, p0 * len(zt)


def scan(uni: list, zt: list, top: int = 10):
    """扫描所有字（基准出现 ≥30 只），按 z 降序。"""
    cnt = Counter()
    for _, n in uni:
        for ch in set(n):
            if "\u4e00" <= ch <= "\u9fa5":
                cnt[ch] += 1
    rows = []
    for ch, base in cnt.items():
        if base < 30:
            continue
        p0, p1, z, hit, exp = stat_char(ch, uni, zt)
        if hit >= 2:
            rows.append((z, ch, base, hit, p0, p1, exp))
    rows.sort(key=lambda x: -x[0])
    return rows[:top]


def main():
    uni = all_a_names()
    zt = zt_names(DATE) if DATE else []
    L = ["=== 名称字辈检验（%s）===" % (DATE or "-")]
    L.append("全 A 名称 %d 只｜涨停 %d 只" % (len(uni), len(zt)))
    if not uni or not zt:
        L.append("取数失败，无法判定")
        io.open("output/name_meme_check.txt", "w", encoding="utf-8").write("\n".join(L))
        print("done")
        return

    if ARG and ARG != "--scan":
        for ch in ARG:
            p0, p1, z, hit, exp = stat_char(ch, uni, zt)
            L += ["", "── 「%s」 ──" % ch,
                  "全 A 含「%s」：%.2f%%（基准率）｜涨停含「%s」：%.2f%%（%.0f/%d）"
                  % (ch, 100 * p0, ch, 100 * p1, hit, len(zt)),
                  "超额 %+.2f pct｜z = %.2f｜期望 %.2f 只" % (100 * (p1 - p0), z, exp),
                  "判定：%s" % ("**成立**（1%% 显著）" if z >= 2.33 else
                                "弱成立（5% 显著）" if z >= 1.64 else
                                "方向为正但不显著" if z >= 1.0 else "**不成立**")]
        L += ["", "涨停池命中："]
        for c, n in zt:
            if any(ch in n for ch in ARG):
                L.append("   %s %s" % (c, n))
    else:
        L += ["", "── 自动扫描（基准出现 ≥30 只、涨停命中 ≥2 只，按 z 降序）──",
              "%-4s %6s %6s %8s %8s %7s" % ("字", "全A", "涨停", "基准%", "观测%", "z")]
        for z, ch, base, hit, p0, p1, exp in scan(uni, zt):
            flag = "✅" if z >= 2.33 else ("○" if z >= 1.64 else "")
            L.append("%-4s %6d %6d %7.2f%% %7.2f%% %7.2f %s"
                     % (ch, base, hit, 100 * p0, 100 * p1, z, flag))
        L.append("")
        L.append("判据：z ≥ 2.33 → 成立（1% 显著）；1.64~2.33 → 弱成立；<1.0 → 不成立")
        L.append("注：单字扫描是**多重比较**，10 个候选里出现 1 个 z>2.33 属正常，需连续多日复现才算稳定字辈。")
    io.open("output/name_meme_check.txt", "w", encoding="utf-8").write("\n".join(L))
    print("done")


if __name__ == "__main__":
    main()
