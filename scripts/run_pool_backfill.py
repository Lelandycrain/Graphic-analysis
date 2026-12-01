"""回补近 N 个交易日的涨停/跌停/炸板池，并计算情绪温度 T / ΔT（官方同花顺 API）。

数据源：同花顺金融数据 REST API（fuyao.aicubes.cn）
    GET /api/a-share/calendar/trading-days            交易日序列
    GET /api/a-share/special-data/limit-up-pool       涨停池（连板数、封单额、涨停原因）
    GET /api/a-share/special-data/limit-down-pool     跌停池（含换手率）
    GET /api/a-share/special-data/limit-break-pool    炸板池（含换手率、开板次数）
    GET /api/a-share/prices/historical-batch          批量日线（10 只/次，算昨涨停溢价）

产物：
    data/cache/limit_pool/{YYYYMMDD}.json       每日原始池（断点续传）
    data/cache/sentiment_history.csv            每日聚合指标 + T / ΔT / 阶段

用法：
    py scripts/backfill_limit_pools.py --days 80
    py scripts/backfill_limit_pools.py --days 80 --rebuild
    py scripts/backfill_limit_pools.py --days 80 --no-premium
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

BASE = "https://fuyao.aicubes.cn"
POOL_DIR = os.path.join(ROOT, "data", "cache", "limit_pool")
OUT_CSV = os.path.join(ROOT, "data", "cache", "sentiment_history.csv")
TZ = dt.timezone(dt.timedelta(hours=8))


def load_key() -> str:
    """按 SKILL.md 的优先级取 API Key（不回显）。"""
    v = os.environ.get("HITHINK_FINANCE_API_KEY") or ""
    if v.strip():
        return v.strip()
    cand = os.path.join(os.environ.get("APPDATA") or "", "hithink-finance", "credentials.env")
    if os.path.exists(cand):
        with open(cand, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if line.startswith("HITHINK_FINANCE_API_KEY="):
                    return line.split("=", 1)[1].strip()
    for alt in ("FUYAO_TOKEN", "API_KEY"):
        if (os.environ.get(alt) or "").strip():
            return os.environ[alt].strip()
    raise SystemExit("未找到 API Key：请设置 HITHINK_FINANCE_API_KEY 或 "
                     "%APPDATA%\\hithink-finance\\credentials.env")


KEY = ""


def _key() -> str:
    """惰性取 Key（便于测试与 CI 在无 Key 环境下导入模块）。"""
    global KEY
    if not KEY:
        KEY = load_key()
    return KEY


def api(path: str, retries: int = 2, **params):
    """GET 调用；返回 (code, data)，网络错误有界重试。"""
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    url = "%s%s%s" % (BASE, path, ("?" + q) if q else "")
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"X-api-key": _key()})
            with urllib.request.urlopen(req, timeout=30) as r:
                js = json.loads(r.read().decode("utf-8", "replace"))
            return int(js.get("code", -1)), js.get("data")
        except Exception as e:  # noqa: BLE001
            last = e
            if i < retries:
                time.sleep(1.5 * (i + 1))
    raise RuntimeError("%s 请求失败：%s" % (path, last))


def to_ms(datestr: str) -> int:
    return int(dt.datetime.strptime(datestr, "%Y%m%d").replace(tzinfo=TZ).timestamp() * 1000)


def trading_days(n: int):
    code, data = api("/api/a-share/calendar/trading-days")
    if code != 0 or not data:
        raise SystemExit("交易日历取数失败 code=%s" % code)
    days = sorted({it["date"] for it in (data.get("item") or []) if it.get("date")})
    if not days:
        raise SystemExit("交易日历为空")
    return days[-n:]


POOLS = (("zt", "limit-up-pool"), ("dt", "limit-down-pool"), ("zb", "limit-break-pool"))


def fetch_pool(path: str, date: str):
    """取单日单池全量（size 上限 200，翻页到 total）。"""
    items, page, total = [], 1, 0
    while True:
        code, data = api("/api/a-share/special-data/" + path,
                         date_ms=to_ms(date), page=page, size=200,
                         sort_field="last_price", sort_dir="desc")
        if code != 0 or not data:
            return {"error": "code=%s" % code, "item": [], "total": 0}
        pg = data.get("pagination") or {}
        total = int(pg.get("total") or 0)
        chunk = data.get("item") or []
        items.extend(chunk)
        if not chunk or len(items) >= total or page >= int(pg.get("pages") or 1):
            break
        page += 1
    return {"total": total if total else len(items), "item": items}


def fetch_day(date: str, force: bool = False):
    os.makedirs(POOL_DIR, exist_ok=True)
    fp = os.path.join(POOL_DIR, "%s.json" % date)
    if os.path.exists(fp) and not force:
        with open(fp, encoding="utf-8") as fh:
            return json.load(fh)
    rec = {"date": date}
    for kind, path in POOLS:
        rec[kind] = fetch_pool(path, date)
    with open(fp, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False)
    return rec


def board_cnt(it) -> int:
    """连板数：优先 continue_day_cnt；退化为 continue_day_text 末位数字。"""
    try:
        return max(1, int(it.get("continue_day_cnt")))
    except Exception:  # noqa: BLE001
        pass
    txt = str(it.get("continue_day_text") or "")
    digits = [t for t in "".join(ch if ch.isdigit() else " " for ch in txt).split() if t]
    try:
        return max(1, int(digits[-1]))
    except Exception:  # noqa: BLE001
        return 1


def daily_row(rec) -> dict:
    zt = (rec.get("zt") or {}).get("item") or []
    dt_ = (rec.get("dt") or {}).get("item") or []
    zb = (rec.get("zb") or {}).get("item") or []
    zt_n, dt_n, zb_n = len(zt), len(dt_), len(zb)
    touch = zt_n + zb_n
    # 数据完整性：涨停有数据但炸板、跌停同时为 0，通常是「当日未收盘/上游未就绪」，
    # 此时炸板率不能按 0 处理（0 = 最好的分位，会把 T 抬高），应记为缺失。
    zb_missing = zt_n > 0 and zb_n == 0 and dt_n == 0
    return {
        "date": rec["date"],
        "zt_count": zt_n,
        "dt_count": dt_n,
        "zhaban_count": zb_n,
        "zhaban_rate": None if zb_missing else (round(zb_n / touch, 6) if touch else None),
        "max_board": max((board_cnt(x) for x in zt), default=0),
        "lianban_count": sum(1 for x in zt if board_cnt(x) >= 2),
        "limit_up_down_ratio": round(zt_n / max(dt_n, 1), 4),
        "zt_codes": ",".join(str(x.get("ticker") or "") for x in zt),
        "zb_open_times_sum": sum(int(x.get("open_times") or 0) for x in zb),
        "incomplete": zb_missing,
    }


def _thscode(code6: str) -> str:
    if code6.startswith("6"):
        return code6 + ".SH"
    if code6[:1] in ("4", "8", "9"):
        return code6 + ".BJ"
    return code6 + ".SZ"


def attach_premium(rows, days, enable=True, codes_from=None):
    """昨涨停今日溢价 = 前一日涨停股在当日的平均涨跌幅（不复权收盘比）。

    数据：prices/historical-batch（10 只/次）。返回 (rows, 说明)。

    codes_from：只取该日（含）之后的前一日涨停名单去取价——增量模式下把
    网络量压到"新增几天"的量级，而不是每次重取全窗口。

    已有 prev_zt_premium 的行（来自历史 CSV）不会被覆盖。
    """
    for r in rows:
        r.setdefault("prev_zt_premium", None)
        r.setdefault("prev_zt_lianban_rate", None)
    if not enable or len(days) < 2:
        return rows, "skipped"

    daily_codes = {r["date"]: [c for c in str(r["zt_codes"]).split(",") if c] for r in rows}
    union = set()
    for i in range(1, len(days)):
        if codes_from and days[i - 1] < codes_from:
            continue
        union.update(daily_codes.get(days[i - 1], []))
    if not union:
        return rows, "no_codes"

    ms_start = to_ms(days[0])
    ms_end = to_ms(days[-1]) + 24 * 3600 * 1000 - 1

    closes: dict[str, dict[str, float]] = {}
    codes = sorted(union)
    tried = ok = 0
    for i in range(0, len(codes), 10):
        chunk = codes[i:i + 10]
        tried += 1
        try:
            code, data = api("/api/a-share/prices/historical-batch",
                             thscodes=",".join(_thscode(c) for c in chunk),
                             interval="1d", start=ms_start, end=ms_end, adjust="none")
        except Exception:  # noqa: BLE001
            continue
        if code != 0 or not data:
            continue
        ok += 1
        for grp in data.get("item") or []:
            code6 = str(grp.get("thscode") or "").split(".")[0]
            bars = {}
            for b in grp.get("item") or []:
                dm, cp = b.get("date_ms"), b.get("close_price")
                if dm is None or cp is None:
                    continue
                ds = dt.datetime.fromtimestamp(int(dm) / 1000, TZ).strftime("%Y%m%d")
                bars[ds] = float(cp)
            if bars:
                closes[code6] = bars

    idx = {r["date"]: r for r in rows}
    filled = 0
    for i in range(1, len(days)):
        d0, d1 = days[i - 1], days[i]
        if idx[d1].get("prev_zt_premium") is not None:
            continue                      # 历史行已有，不重算
        vals, again = [], 0
        for c in daily_codes.get(d0, []):
            bars = closes.get(c) or {}
            c0, c1 = bars.get(d0), bars.get(d1)
            if c0 and c1 and c0 > 0:
                chg = c1 / c0 - 1.0
                vals.append(chg)
                if chg >= 0.095:
                    again += 1
        if vals:
            idx[d1]["prev_zt_premium"] = round(sum(vals) / len(vals), 6)
            idx[d1]["prev_zt_lianban_rate"] = round(again / len(vals), 6)
            filled += 1
    return rows, "batches=%d/%d codes=%d filled=%d" % (ok, tried, len(closes), filled)


BASE_COLS = ("date", "zt_count", "dt_count", "zhaban_count", "zhaban_rate", "max_board",
             "lianban_count", "limit_up_down_ratio", "zt_codes", "zb_open_times_sum",
             "prev_zt_premium", "prev_zt_lianban_rate", "incomplete")


def load_existing() -> list:
    """读已有 CSV 的基础指标列，用于增量合并（保留 60 日窗口的历史）。"""
    if not os.path.exists(OUT_CSV):
        return []
    import pandas as pd

    try:
        df = pd.read_csv(OUT_CSV, dtype={"date": str, "zt_codes": str})
    except Exception:  # noqa: BLE001
        return []
    out = []
    for _, r in df.iterrows():
        rec = {}
        for c in BASE_COLS:
            if c not in df.columns:
                rec[c] = None
                continue
            v = r.get(c)
            if isinstance(v, float) and v != v:      # NaN
                v = None
            rec[c] = v
        rec["date"] = str(rec["date"])
        out.append(rec)
    return out


def add_temperature(rows):
    """调用项目既有口径 attach_temperature（window 60 / min_periods 20 / ΔT 3 日）。"""
    import pandas as pd

    from src.factors.sentiment import attach_temperature, classify_cycle_temperature

    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
    df = df.sort_values("date").reset_index(drop=True)
    for col in ("prev_zt_premium", "zhaban_rate", "zt_count", "max_board",
                "limit_up_down_ratio"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    out = attach_temperature(df)
    stages = []
    for _, r in out.iterrows():
        stages.append(classify_cycle_temperature({
            "temperature": r.get("temperature"),
            "temperature_delta": r.get("temperature_delta"),
            "prev_zt_premium": r.get("prev_zt_premium"),
            "zhaban_rate": r.get("zhaban_rate"),
            "zt_count": r.get("zt_count"),
            "max_board": r.get("max_board"),
            "limit_up_down_ratio": r.get("limit_up_down_ratio"),
        }))
    out["stage"] = stages
    out["date"] = out["date"].dt.strftime("%Y%m%d")
    return out


def main():
    ap = argparse.ArgumentParser(description="回补涨停/跌停/炸板池并计算情绪温度")
    ap.add_argument("--days", type=int, default=80, help="回补交易日数（窗口 60 + 缓冲）")
    ap.add_argument("--rebuild", action="store_true", help="只用本地缓存重算")
    ap.add_argument("--no-premium", action="store_true", help="跳过日线取数（不填溢价）")
    ap.add_argument("--force", action="store_true", help="重抓已有日期的池子")
    ap.add_argument("--include-today", action="store_true",
                    help="把当日（未收盘）也纳入温度计算，默认剔除")
    ap.add_argument("--no-merge", action="store_true",
                    help="忽略已有 CSV，只保留本次窗口（默认增量合并，保留 60 日历史）")
    args = ap.parse_args()

    days = trading_days(args.days)
    now = dt.datetime.now(TZ)
    today = now.strftime("%Y%m%d")
    closed = (now.hour, now.minute) >= (15, 5)
    if days and days[-1] == today and not (closed and args.include_today):
        print("当日 %s 未收盘（%s），其池子数据不完整 -> 不纳入温度计算"
              % (today, now.strftime("%H:%M")))
        days = days[:-1]
    print("交易日 %d 个：%s ~ %s" % (len(days), days[0], days[-1]))

    records = []
    if args.rebuild:
        for d in days:
            fp = os.path.join(POOL_DIR, "%s.json" % d)
            if not os.path.exists(fp):
                print("  [skip] 缺缓存 %s" % d)
                continue
            with open(fp, encoding="utf-8") as fh:
                records.append(json.load(fh))
    else:
        for i, d in enumerate(days, 1):
            try:
                records.append(fetch_day(d, force=args.force))
            except Exception as e:  # noqa: BLE001
                print("  [err] %s %s" % (d, e))
                continue
            if i % 10 == 0 or i == len(days):
                r = records[-1]
                print("  %d/%d %s zt/dt/zb=%s" % (
                    i, len(days), d,
                    [r.get(k, {}).get("total", 0) for k, _ in POOLS]))

    if not records:
        raise SystemExit("没有可用数据")

    new_dates = {r["date"] for r in records}
    rows = [daily_row(r) for r in records]
    # 增量合并：保留窗口之前的历史行，否则 60 日分位会因样本不足而变 NaN
    base = [] if args.no_merge else [r for r in load_existing() if r["date"] not in new_dates]
    if base:
        print("合并历史 %d 行（%s ~ %s）" % (len(base), base[0]["date"], base[-1]["date"]))
    merged = sorted(base + rows, key=lambda r: r["date"])
    all_days = [r["date"] for r in merged]
    # 只从「新增窗口的前一交易日」开始取价（历史行的溢价已在 CSV 里，不必重取）
    first_new = min(new_dates)
    i0 = all_days.index(first_new)
    codes_from = all_days[max(0, i0 - 1)]
    rows, msg = attach_premium(merged, all_days, enable=not args.no_premium,
                               codes_from=codes_from)
    print("溢价计算：%s（取价起点 %s）" % (msg, codes_from))

    out = add_temperature(rows)
    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    out.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    last = out.iloc[-1]
    prem = last.get("prev_zt_premium")
    print("\n写入 %s（%d 行，本次新增/刷新 %d 日）"
          % (OUT_CSV, len(out), len(new_dates)))
    print("最新 %s：涨停 %s｜跌停 %s｜炸板率 %.2f%%｜最高 %s 板｜连板 %s｜溢价 %s"
          % (last["date"], last["zt_count"], last["dt_count"],
             100 * float(last["zhaban_rate"] or 0), last["max_board"],
             last["lianban_count"],
             "n/a" if prem is None or prem != prem else "%.2f%%" % (100 * float(prem))))
    print("T=%s  ΔT=%s  阶段=%s" % (last["temperature"], last["temperature_delta"],
                                   last["stage"]))


if __name__ == "__main__":
    main()
