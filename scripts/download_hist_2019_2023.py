"""用 baostock 补 2019-2023 日线（前复权），写入与 BulkDownloader 相同 schema 的缓存。

为什么要它：Sina/东财 push2 在本机常被限流或挂起；baostock 专为历史行情设计，
无网页限流，且正好覆盖 2019-2023（含 2020 疫情、2022 俄乌两段危机）。

用法：
    py download_hist_2019_2023.py --limit 500
    py download_hist_2019_2023.py --codes-file data/cache/all_a_codes.txt --limit 0
    # 然后（数据到位后）：
    set MS_START=20190101 & set MS_END=20231231 & set MS_MANIFEST=data/cache/universe_manifest_2019.txt
    py run_macro_study_once.py
    py run_event_study_once.py

输出：
    data/cache/bulk_hist/{code}_20190101_20231231.pkl
    data/cache/universe_manifest_2019.txt
    data/cache/download_2019_2023_log.txt
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

try:
    import baostock as bs
except Exception as e:  # noqa: BLE001
    raise SystemExit(f"baostock 未安装：{e}\n请先 pip install baostock")

FIELDS = "date,code,open,high,low,close,preclose,volume,amount,turn,pctChg,isST"
LOG = ROOT / "data" / "cache" / "download_2019_2023_log.txt"


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)


def to_bs_code(code: str) -> str:
    c = code.strip().zfill(6)
    if c.startswith(("600", "601", "603", "605", "688", "689")):
        return f"sh.{c}"
    if c.startswith(("430", "830", "831", "832", "833", "834", "835", "836", "837", "838", "839",
                     "870", "871", "872", "873", "874", "875", "876", "877", "920")):
        return f"bj.{c}"
    return f"sz.{c}"


def rows_to_frame(rows: list) -> pd.DataFrame:
    """baostock 行 -> 标准 schema（与 cleaner.standardize_daily 一致）。"""
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=FIELDS.split(","))
    for c in ["open", "high", "low", "close", "preclose", "volume", "amount", "turn", "pctChg"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date", "close"])
    df = df[df["close"] > 0]
    if df.empty:
        return pd.DataFrame()
    out = pd.DataFrame({
        "date": df["date"],
        "open": df["open"], "high": df["high"], "low": df["low"], "close": df["close"],
        "volume": df["volume"], "amount": df["amount"],
        "pct_chg": df["pctChg"],
        "turnover": df["turn"] / 100.0,        # baostock turn 为百分比 -> 小数
    })
    if out["pct_chg"].isna().any():
        out["pct_chg"] = out["pct_chg"].fillna(out["close"].pct_change() * 100.0)
    return out.sort_values("date").reset_index(drop=True)


def fetch_one(code: str, start: str, end: str) -> pd.DataFrame:
    rs = bs.query_history_k_data_plus(
        to_bs_code(code), FIELDS, start_date=start, end_date=end,
        frequency="d", adjustflag="2",       # 2 = 前复权
    )
    if rs.error_code != "0":
        raise RuntimeError(f"{code}: {rs.error_msg}")
    rows = []
    while rs.next():
        rows.append(rs.get_row_data())
    return rows_to_frame(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes-file", default="data/cache/all_a_codes.txt")
    ap.add_argument("--cache-dir", default="data/cache/bulk_hist")
    ap.add_argument("--manifest", default="data/cache/universe_manifest_2019.txt")
    ap.add_argument("--start", default="2019-01-01")
    ap.add_argument("--end", default="2023-12-31")
    ap.add_argument("--limit", type=int, default=0, help="本次最多下载 N 只（0=全部待下载）")
    ap.add_argument("--min-rows", type=int, default=800)
    args = ap.parse_args()

    cache_dir = ROOT / args.cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{args.start.replace('-', '')}_{args.end.replace('-', '')}"
    codes = [c.strip() for c in (ROOT / args.codes_file).read_text(encoding="utf-8").splitlines() if c.strip()]

    todo = []
    for c in codes:
        p = cache_dir / f"{c.zfill(6)}_{tag}.pkl"
        if p.exists():
            continue
        todo.append(c.zfill(6))
    if args.limit and args.limit > 0:
        todo = todo[: args.limit]
    log(f"清单 {len(codes)} | 待下载 {len(todo)} | 区间 {args.start}~{args.end}")

    lg = bs.login()
    if lg.error_code != "0":
        log(f"登录失败 {lg.error_msg}")
        return 1
    ok, fail, t0 = [], 0, time.time()
    try:
        for i, code in enumerate(todo, 1):
            try:
                df = fetch_one(code, args.start, args.end)
                if df.empty or len(df) < args.min_rows:
                    fail += 1
                else:
                    df.to_pickle(cache_dir / f"{code}_{tag}.pkl")
                    ok.append(code)
            except Exception as e:  # noqa: BLE001
                fail += 1
                if fail <= 10:
                    log(f"  ! {code} {type(e).__name__}: {str(e)[:80]}")
            if i % 25 == 0 or i == len(todo):
                log(f"进度 {i}/{len(todo)} | 成功 {len(ok)} 失败 {fail} | {time.time()-t0:.0f}s")
    finally:
        bs.logout()

    man = ROOT / args.manifest
    existing = set()
    if man.exists():
        existing = {x.strip() for x in man.read_text(encoding="utf-8").splitlines() if x.strip()}
    existing |= set(ok)
    man.parent.mkdir(parents=True, exist_ok=True)
    man.write_text("\n".join(sorted(existing)), encoding="utf-8")
    log(f"完成：成功 {len(ok)} 失败 {fail} | 清单累计 {len(existing)} -> {args.manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
