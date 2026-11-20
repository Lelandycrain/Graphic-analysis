"""BaoStock 全市场日线批量下载（前复权），缓存为 pkl。

BaoStock 专为历史行情设计，无网页爬虫限流，适合一次性下载全市场日 K。
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

logger = logging.getLogger(__name__)

try:
    import baostock as bs
except Exception as e:  # noqa: BLE001
    bs = None
    logger.warning("baostock 导入失败: %s", e)

FIELDS = "date,code,open,high,low,close,preclose,volume,amount,turn,pctChg,isST"


def is_stock_code(code: str) -> bool:
    """过滤出 A 股股票（排除指数/基金/债券）。"""
    if "." not in str(code):
        return False
    ex, num = str(code).split(".")
    if ex == "sh":
        return num.startswith(("600", "601", "603", "605", "688", "689"))
    if ex == "sz":
        return num.startswith(("000", "001", "002", "003", "300", "301"))
    if ex == "bj":
        return True
    return False


class BaostockDownloader:
    def __init__(
        self,
        cache_dir: str = "data/cache/bs",
        start_date: str = "2024-01-01",
        end_date: str = "2026-11-06",
    ):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.start = start_date
        self.end = end_date
        self._logged_in = False

    def login(self) -> None:
        if bs is None:
            raise RuntimeError("baostock 未安装")
        if not self._logged_in:
            lg = bs.login()
            if lg.error_code != "0":
                raise RuntimeError(f"baostock 登录失败: {lg.error_msg}")
            self._logged_in = True

    def logout(self) -> None:
        if bs is not None and self._logged_in:
            bs.logout()
            self._logged_in = False

    def path(self, code: str) -> Path:
        return self.cache_dir / f"{str(code).replace('.', '_')}.pkl"

    def load_cached(self, code: str) -> Optional[pd.DataFrame]:
        p = self.path(code)
        if p.exists():
            try:
                return pd.read_pickle(p)
            except Exception:  # noqa: BLE001
                return None
        return None

    def download_one(self, code: str) -> Optional[pd.DataFrame]:
        cached = self.load_cached(code)
        if cached is not None:
            return cached
        self.login()
        rs = bs.query_history_k_data_plus(
            code, FIELDS, start_date=self.start, end_date=self.end,
            frequency="d", adjustflag="2",
        )
        if rs.error_code != "0":
            logger.warning("bs 下载失败 %s: %s", code, rs.error_msg)
            return None
        rows = []
        while rs.next():
            rows.append(rs.get_row_data())
        if not rows:
            return None
        df = pd.DataFrame(rows, columns=FIELDS.split(","))
        df["date"] = pd.to_datetime(df["date"])
        for c in ["open", "high", "low", "close", "preclose", "volume", "amount", "turn", "pctChg"]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        out = pd.DataFrame({
            "date": df["date"], "open": df["open"], "high": df["high"], "low": df["low"],
            "close": df["close"], "volume": df["volume"], "amount": df["amount"],
            "pct_chg": df["pctChg"], "turnover": df["turn"] / 100.0,
            "is_st": pd.to_numeric(df["isST"], errors="coerce").fillna(0).astype(int),
        })
        out = out.sort_values("date").reset_index(drop=True)
        try:
            out.to_pickle(self.path(code))
        except Exception as e:  # noqa: BLE001
            logger.warning("缓存写入失败 %s: %s", code, e)
        return out

    def get_all_stock_codes(self, day: str = "2026-11-05") -> List[str]:
        self.login()
        rs = bs.query_all_stock(day=day)
        codes = []
        while rs.error_code == "0" and rs.next():
            row = rs.get_row_data()
            if is_stock_code(row[0]):
                codes.append(row[0])
        return codes

    def download_many(
        self,
        codes: List[str],
        progress_path: Optional[str] = "data/cache/bs_progress.json",
        log_every: int = 50,
    ) -> Dict[str, pd.DataFrame]:
        result: Dict[str, pd.DataFrame] = {}
        t0 = time.time()
        try:
            for i, code in enumerate(codes, 1):
                df = self.download_one(code)
                if df is not None and not df.empty:
                    result[code] = df
                if progress_path and (i % log_every == 0 or i == len(codes)):
                    self._write_progress(progress_path, i, len(codes), len(result), t0, code)
        finally:
            self.logout()
        return result

    @staticmethod
    def _write_progress(path, done, total, ok, t0, last_code):
        try:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump({
                    "done": done, "total": total, "ok": ok,
                    "elapsed_sec": round(time.time() - t0, 1),
                    "avg_sec": round((time.time() - t0) / max(done, 1), 3),
                    "last_code": last_code,
                }, f, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass
