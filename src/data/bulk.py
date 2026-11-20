"""批量下载日 K 线并缓存（新浪源，多线程并发，增量缓存）。

回测需要真实日 K 数据：先用本模块把股票池数据拉全并落到 data/cache，
之后回测/重跑都直接读缓存。
"""
from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

from src.data.cleaner import standardize_daily
from src.utils import normalize_code, to_sina_symbol

logger = logging.getLogger(__name__)

try:
    import akshare as ak
except Exception as e:  # noqa: BLE001
    ak = None
    logger.warning("akshare 导入失败: %s", e)


class BulkDownloader:
    """并发下载日线，按 (code, start, end) 缓存为 pickle。"""

    def __init__(
        self,
        cache_dir: str = "data/cache/bulk",
        start_date: str = "20240101",
        end_date: str = "",
        max_workers: int = 6,
        adjust: str = "qfq",
    ):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.start_date = start_date
        self.end_date = end_date or pd.Timestamp.today().strftime("%Y%m%d")
        self.max_workers = max_workers
        self.adjust = adjust

    def cache_path(self, code: str) -> Path:
        code = normalize_code(code)
        return self.cache_dir / f"{code}_{self.start_date}_{self.end_date}.pkl"

    def _candidate_paths(self, code: str) -> list[Path]:
        """缓存文件名的容错顺序：精确 -> 无日期后缀 -> 任意日期后缀（新到旧）。

        历史缓存里有大量 `{code}.pkl`（早期脚本未带日期），若只认精确名会全部漏读。
        """
        code = normalize_code(code)
        cands = [self.cache_path(code), self.cache_dir / f"{code}.pkl"]
        try:
            dated = sorted(self.cache_dir.glob(f"{code}_*.pkl"), reverse=True)
            cands.extend(dated)
        except OSError:
            pass
        return cands

    def load_cached(self, code: str) -> Optional[pd.DataFrame]:
        """读取缓存，并**按请求区间裁剪**（不同批次缓存区间不一致，不裁剪会静默串期）。"""
        for p in self._candidate_paths(code):
            if not p.exists():
                continue
            try:
                df = pd.read_pickle(p)
            except Exception:  # noqa: BLE001
                continue
            if df is None or df.empty or "date" not in df.columns:
                continue
            d = df.copy()
            d["date"] = pd.to_datetime(d["date"], errors="coerce")
            d = d.dropna(subset=["date"])
            lo = pd.to_datetime(self.start_date, errors="coerce") if self.start_date else None
            hi = pd.to_datetime(self.end_date, errors="coerce") if self.end_date else None
            if lo is not None:
                d = d[d["date"] >= lo]
            if hi is not None:
                d = d[d["date"] <= hi]
            if d.empty:
                continue          # 该缓存与请求区间无交集 -> 试下一个文件
            return d.sort_values("date").reset_index(drop=True)
        return None

    def _fetch_one(self, code: str) -> Optional[pd.DataFrame]:
        code = normalize_code(code)
        cached = self.load_cached(code)
        if cached is not None:
            return cached
        if ak is None:
            return None
        try:
            raw = ak.stock_zh_a_daily(
                symbol=to_sina_symbol(code),
                start_date=self.start_date,
                end_date=self.end_date,
                adjust=self.adjust,
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("下载失败 %s: %s", code, e)
            return None
        df = standardize_daily(raw)
        if df is not None and not df.empty:
            try:
                df.to_pickle(self.cache_path(code))
            except Exception as e:  # noqa: BLE001
                logger.warning("缓存写入失败 %s: %s", code, e)
        return df

    def download_many(
        self,
        codes: List[str],
        progress_path: Optional[str] = "data/cache/bulk_progress.json",
        log_every: int = 10,
    ) -> Dict[str, pd.DataFrame]:
        """并发下载，返回 {code: df}。已完成缓存的会跳过。"""
        codes = [normalize_code(c) for c in codes]
        result: Dict[str, pd.DataFrame] = {}
        done = 0
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=self.max_workers) as ex:
            futures = {ex.submit(self._fetch_one, c): c for c in codes}
            for fut in as_completed(futures):
                code = futures[fut]
                try:
                    df = fut.result()
                except Exception as e:  # noqa: BLE001
                    logger.warning("任务异常 %s: %s", code, e)
                    df = None
                if df is not None and not df.empty:
                    result[code] = df
                done += 1
                if progress_path and (done % log_every == 0 or done == len(codes)):
                    self._write_progress(progress_path, done, len(codes), len(result), t0, code)
        return result

    @staticmethod
    def _write_progress(path: str, done: int, total: int, ok: int, t0: float, last_code: str) -> None:
        try:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump({
                    "done": done, "total": total, "ok": ok,
                    "elapsed_sec": round(time.time() - t0, 1),
                    "last_code": last_code,
                }, f, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass


def get_index_universe(index_code: str = "000852") -> pd.DataFrame:
    """获取指数成分股（中证1000 默认），返回带 code/name/exchange 的表。"""
    if ak is None:
        return pd.DataFrame()
    try:
        cons = ak.index_stock_cons_csindex(symbol=index_code)
    except Exception as e:  # noqa: BLE001
        logger.warning("获取成分股失败 %s: %s", index_code, e)
        return pd.DataFrame()
    if cons is None or cons.empty:
        return pd.DataFrame()
    code_col = next((c for c in cons.columns if "成分券代码" in str(c)), None)
    if code_col is None:
        code_col = next((c for c in cons.columns if "代码" in str(c)), None)
    name_col = next((c for c in cons.columns if "成分券名称" in str(c)), None)
    if name_col is None:
        name_col = next((c for c in cons.columns if "名称" in str(c)), None)
    ex_col = next((c for c in cons.columns if "交易所" in str(c)), None)
    out = pd.DataFrame()
    if code_col:
        out["code"] = cons[code_col].astype(str).str.zfill(6)
    if name_col:
        out["name"] = cons[name_col].astype(str)
    if ex_col:
        out["exchange"] = cons[ex_col].astype(str)
    return out
