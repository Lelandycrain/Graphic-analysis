"""同花顺特色指数日线（883xxx）下载与缓存。

接口：http://d.10jqka.com.cn/v6/line/48_{code}/01/{year}.js
返回 JSONP，data 字段为 "date,open,high,low,close,volume,amount,..." 分号分隔。
注意：
- 指数是"每日再平衡累计收益"型，跨年点位不可直接比较；
- 因此只保留日涨跌幅 pct_chg（按年分组计算，避免跨年跳变）。
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Iterable, Optional

import numpy as np
import pandas as pd
import requests

logger = logging.getLogger(__name__)

BASE = "http://d.10jqka.com.cn/v6/line/48_{code}/01/{year}.js"
BASE_V2 = "http://d.10jqka.com.cn/v2/line/48_{code}/01/{year}.js"
LAST = "http://d.10jqka.com.cn/v6/line/48_{code}/01/last.js"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Referer": "http://q.10jqka.com.cn/",
    "Accept": "*/*",
}
CACHE_DIR = Path("data/cache/ths")


def _get_jsonp(url: str, timeout: int = 15) -> dict:
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    text = r.text
    a, b = text.find("("), text.rfind(")")
    if a < 0 or b <= a:
        return {}
    return json.loads(text[a + 1:b])


def _fetch_year(code: str, year: int, attempts: int = 3) -> tuple:
    """单年下载：v6 失败自动回退 v2（同格式 JSONP）。返回 (json, 来源)。"""
    for i in range(attempts):
        for tpl, tag in ((BASE, "v6"), (BASE_V2, "v2")):
            try:
                js = _get_jsonp(tpl.format(code=code, year=year))
                if js.get("data"):
                    return js, tag
            except Exception as e:  # noqa: BLE001
                logger.debug("重试 %s %s [%s] (%d): %s", code, year, tag, i + 1, e)
        time.sleep(0.6 * (i + 1))
    return {}, ""


MIN_CLOSE = 0.05          # 低于此视为"累计收益型早期点位"，比值法失真
MAX_BAD_PCT = 0.10        # |pct|>30% 的占比超过 10% → 该年不可用
MIN_YEAR_ROWS = 20
MIN_PCT_STD = 0.50       # 日涨跌幅标准差低于此（0.5pp）→ 该年不是真实"表现指数"数据


def validate_year(df: pd.DataFrame) -> tuple:
    """判断单年数据能否用于比值法算涨跌幅。返回 (ok, reason)。"""
    if df is None or df.empty:
        return False, "空"
    if len(df) < MIN_YEAR_ROWS:
        return False, f"仅 {len(df)} 行"
    close = df["close"].astype(float)
    if (close <= 0).any():
        return False, "close 出现非正值"
    if close.min() < MIN_CLOSE:
        return False, f"close 最小值 {close.min():.4f}（分母接近 0）"
    pct = close.pct_change() * 100.0
    bad = float((pct.abs() > 30).sum()) / max(len(pct) - 1, 1)
    if bad > MAX_BAD_PCT:
        return False, f"异常涨跌幅占比 {bad:.0%}"
    if float(pct.dropna().std()) < MIN_PCT_STD:
        return False, "序列近似常数"
    return True, "ok"


def _parse_records(data: str) -> list:
    rows = []
    for rec in str(data or "").split(";"):
        f = rec.split(",")
        if len(f) < 6 or not f[0].isdigit():
            continue
        rows.append((f[:7] + [""] * 7)[:7])
    return rows


def _clean_pct(df: pd.DataFrame) -> pd.DataFrame:
    """清理 pct_chg：去掉 inf/异常值（指数跨年重定基会产生 0 收盘）。"""
    if "pct_chg" in df.columns:
        df["pct_chg"] = pd.to_numeric(df["pct_chg"], errors="coerce")
        df.loc[~np.isfinite(df["pct_chg"]), "pct_chg"] = np.nan
        df.loc[df["pct_chg"].abs() > 30, "pct_chg"] = np.nan
    return df


def fetch_index_name(code: str) -> str:
    try:
        return str(_get_jsonp(LAST.format(code=code)).get("name", ""))
    except Exception as e:  # noqa: BLE001
        logger.debug("取名称失败 %s: %s", code, e)
        return ""


LAST_REPORT: dict = {}


def fetch_ths_index_daily(
    code: str,
    start_year: int = 2019,
    end_year: Optional[int] = None,
    sleep: float = 0.25,
    use_cache: bool = True,
    repair: bool = False,
) -> pd.DataFrame:
    """下载并返回 date, open, high, low, close, volume, amount, pct_chg。

    - 单年失败自动 v6 → v2 回退；
    - 逐年校验：close≤0 / 近 0 / 异常涨跌幅过多 → **该年 pct_chg 置 NaN**（不混入假数据）；
    - repair=True：忽略缓存，全部重下（用于补齐缺口）。
    """
    code = str(code).strip()
    end_year = int(end_year or pd.Timestamp.today().year)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / f"{code}_{start_year}_{end_year}.csv"
    if use_cache and not repair and cache.exists():
        df = pd.read_csv(cache, parse_dates=["date"])
        return _clean_pct(df)

    frames = []
    report = {"code": code, "years": {}, "invalid": []}
    for year in range(start_year, end_year + 1):
        js, src = _fetch_year(code, year)
        rows = _parse_records(js.get("data", "")) if js else []
        if not rows:
            report["years"][str(year)] = {"rows": 0, "source": "", "valid": False,
                                          "reason": "下载失败"}
            logger.warning("缺年 %s %s（重试后仍失败）", code, year)
            continue
        ydf = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close",
                                          "volume", "amount"])
        ydf["date"] = pd.to_datetime(ydf["date"], format="%Y%m%d", errors="coerce")
        for c in ("open", "high", "low", "close", "volume", "amount"):
            ydf[c] = pd.to_numeric(ydf[c], errors="coerce")
        ydf = ydf.dropna(subset=["date", "close"]).sort_values("date")
        ok, reason = validate_year(ydf)
        report["years"][str(year)] = {"rows": int(len(ydf)), "source": src,
                                      "valid": bool(ok), "reason": reason}
        if not ok:
            report["invalid"].append(str(year))
            ydf = ydf.assign(pct_chg=np.nan)      # 坏年份不参与
        else:
            ydf = ydf.assign(pct_chg=ydf["close"].pct_change() * 100.0)
        frames.append(ydf)
        time.sleep(sleep)

    # 兜底：last.js 覆盖最近约 140 个交易日
    try:
        last_rows = _parse_records(_get_jsonp(LAST.format(code=code)).get("data", ""))
        if last_rows:
            ldf = pd.DataFrame(last_rows, columns=["date", "open", "high", "low", "close",
                                                   "volume", "amount"])
            ldf["date"] = pd.to_datetime(ldf["date"], format="%Y%m%d", errors="coerce")
            for c in ("open", "high", "low", "close", "volume", "amount"):
                ldf[c] = pd.to_numeric(ldf[c], errors="coerce")
            ldf = ldf.dropna(subset=["date", "close"])
            # last.js 缺当日收益基准：用首行之后的比值，首行置 NaN
            ldf = ldf.sort_values("date").assign(pct_chg=ldf.sort_values("date")["close"]
                                                 .pct_change() * 100.0)
            frames.append(ldf)
    except Exception as e:  # noqa: BLE001
        logger.debug("last.js 失败 %s: %s", code, e)

    LAST_REPORT[code] = report
    if not frames:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close",
                                     "volume", "amount", "pct_chg"])
    df = pd.concat(frames, ignore_index=True)
    df = df.dropna(subset=["date", "close"]).drop_duplicates("date").sort_values("date")
    df = _clean_pct(df.reset_index(drop=True))
    df.to_csv(cache, index=False, encoding="utf-8-sig")
    return df


def build_ths_panel(
    codes: Iterable[str],
    start_year: int = 2019,
    end_year: Optional[int] = None,
    out: str = "output/ths_hist.csv",
    repair: bool = False,
    report_path: str = "output/ths_quality.json",
) -> pd.DataFrame:
    """多指数合并为面板：date + 每个 code 的 pct_chg。

    repair=True 时忽略缓存重下；同时输出逐年校验报告（哪些年份被判为不可用）。
    """
    frames = {}
    names = {}
    for code in codes:
        df = fetch_ths_index_daily(code, start_year=start_year,
                                   end_year=end_year, repair=repair)
        if df.empty:
            continue
        names[str(code)] = fetch_index_name(str(code))
        frames[str(code)] = df.set_index("date")["pct_chg"].rename(str(code))
    if not frames:
        return pd.DataFrame()
    panel = pd.concat(frames.values(), axis=1).sort_index()
    panel.index.name = "date"
    panel = panel.reset_index()
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    panel.to_csv(out, index=False, encoding="utf-8-sig")
    Path("output/ths_names.json").write_text(
        json.dumps(names, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if LAST_REPORT:
        Path(report_path).write_text(
            json.dumps(LAST_REPORT, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return panel


def coverage_summary(panel: pd.DataFrame) -> pd.DataFrame:
    """面板覆盖率 + 日收益量级（日均/标准差），用于与复刻锚点比对。"""
    if panel.empty:
        return pd.DataFrame()
    cal = panel["date"].drop_duplicates().sort_values()
    rows = []
    for c in [x for x in panel.columns if x != "date"]:
        s = panel[["date", c]].dropna()
        pct = s[c].astype(float)
        rows.append({
            "code": c,
            "valid_days": len(s),
            "first": s["date"].min().date() if len(s) else None,
            "last": s["date"].max().date() if len(s) else None,
            "missing_rate": round(1 - len(s) / max(len(cal), 1), 4),
            "mean_pct": round(float(pct.mean()), 3) if len(pct) else None,
            "std_pct": round(float(pct.std()), 3) if len(pct) else None,
        })
    return pd.DataFrame(rows).sort_values("code")


# 复刻锚点（本地日线，300 只 / 2024-2026，见 output/ths_proxy_summary.txt）
REPLICA_ANCHOR = {"883992": 0.833, "883986": 1.772, "883987": -0.531, "883988": 3.04}


def scale_check(panel: pd.DataFrame) -> pd.DataFrame:
    """量级比对：指数日均 vs 复刻日均，偏差 >3 倍标记 unreliable（只能做方向代理）。"""
    cov = coverage_summary(panel)
    if cov.empty:
        return cov
    cov["replica_mean"] = cov["code"].map(REPLICA_ANCHOR)
    cov["ratio"] = cov.apply(
        lambda r: (r["mean_pct"] / r["replica_mean"])
        if (r["replica_mean"] not in (None, 0) and r["mean_pct"] is not None) else None,
        axis=1,
    )
    cov["reliable"] = cov["ratio"].apply(
        lambda x: None if x is None else bool(0.5 <= abs(float(x)) <= 2.0))
    return cov
