"""数据获取：akshare 为主，tushare 龙虎榜交叉校验。

所有网络请求带本地缓存与请求间隔，避免重复下载与限流。
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd

from src.config import load_config
from src.utils import normalize_code, to_sina_symbol

logger = logging.getLogger(__name__)

try:
    import akshare as ak
except Exception as e:  # noqa: BLE001
    ak = None
    logger.warning("akshare 导入失败: %s", e)

try:
    import tushare as ts
except Exception as e:  # noqa: BLE001
    ts = None
    logger.warning("tushare 导入失败: %s", e)


def _today_str() -> str:
    return date.today().strftime("%Y%m%d")


class DataFetcher:
    """统一数据获取入口。"""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or load_config()
        self.cache_dir = Path(self.config["paths"]["cache_dir"])
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.interval = float(self.config["data"].get("request_interval", 0.5))
        self._tushare_pro = None
        self._em_banned = False  # 东财 push2 限流熔断

    # ------------------------------------------------------------------
    # 缓存与通用
    # ------------------------------------------------------------------
    def _cache_path(self, name: str) -> Path:
        safe = name.replace("/", "_").replace("\\", "_").replace(":", "_")
        return self.cache_dir / f"{safe}.pkl"

    def _load_cache(self, name: str, max_age_days: Optional[float] = None) -> Optional[pd.DataFrame]:
        p = self._cache_path(name)
        if not p.exists():
            return None
        if max_age_days is not None:
            age = (datetime.now() - datetime.fromtimestamp(p.stat().st_mtime)).total_seconds() / 86400
            if age > max_age_days:
                return None
        try:
            return pd.read_pickle(p)
        except Exception as e:  # noqa: BLE001
            logger.warning("读取缓存失败 %s: %s", p, e)
            return None

    def _save_cache(self, df: Optional[pd.DataFrame], name: str) -> None:
        if df is None or df.empty:
            return
        try:
            df.to_pickle(self._cache_path(name))
        except Exception as e:  # noqa: BLE001
            logger.warning("写入缓存失败 %s: %s", name, e)

    def _sleep(self) -> None:
        if self.interval > 0:
            time.sleep(self.interval)

    def _safe_call(self, func, *args, **kwargs) -> pd.DataFrame:
        """安全调用 akshare 函数，失败返回空表并记录。"""
        if ak is None:
            logger.error("akshare 不可用，无法调用 %s", getattr(func, "__name__", func))
            return pd.DataFrame()
        try:
            return func(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            if "Push2RateLimit" in type(e).__name__ or "push2" in str(e).lower():
                self._em_banned = True
            logger.warning("akshare 调用失败 %s: %s", getattr(func, "__name__", func), e)
            return pd.DataFrame()
        finally:
            self._sleep()

    # ------------------------------------------------------------------
    # 行情：个股
    # ------------------------------------------------------------------
    def get_stock_daily(
        self,
        symbol: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        adjust: str = "qfq",
        use_cache: bool = True,
    ) -> pd.DataFrame:
        """个股日线（前复权）。返回 akshare 原始中文列。"""
        symbol = normalize_code(symbol)
        start_date = start_date or self.config["data"]["start_date"]
        end_date = end_date or self.config["data"]["end_date"] or _today_str()
        cache_name = f"stock_daily_{symbol}_{start_date}_{end_date}_{adjust}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=1)
            if cached is not None:
                return cached
        df = pd.DataFrame()
        em_used = False
        if not self._em_banned:
            df = self._safe_call(
                ak.stock_zh_a_hist,
                symbol=symbol,
                period="daily",
                start_date=start_date,
                end_date=end_date,
                adjust=adjust,
            )
            em_used = df is not None and not df.empty
        if df is None or df.empty:
            # 新浪源兜底（东财 push2 限流时）
            df = self._safe_call(
                ak.stock_zh_a_daily,
                symbol=to_sina_symbol(symbol),
                start_date=start_date,
                end_date=end_date,
                adjust=adjust,
            )
            em_used = False
        if em_used and df is not None and "成交量" in df.columns:
            # 东财成交量单位是"手"，统一为"股"（1手=100股），与新浪口径一致
            df["成交量"] = pd.to_numeric(df["成交量"], errors="coerce") * 100
        self._save_cache(df, cache_name)
        return df

    # ------------------------------------------------------------------
    # 行情：指数 / 快照
    # ------------------------------------------------------------------
    def get_index_daily(
        self,
        index_code: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        use_cache: bool = True,
    ) -> pd.DataFrame:
        """指数日线。index_code 支持 'sh000002' / '000002' 形式。"""
        code6 = index_code[-6:]
        low = index_code.lower()
        if low.startswith(("sh", "sz", "bj")):
            prefix = low[:2]
        elif code6.startswith("399"):
            prefix = "sz"
        elif code6.startswith(("899", "43")):
            prefix = "bj"
        else:
            prefix = "sh"
        full_code = f"{prefix}{code6}"
        start_date = start_date or self.config["data"]["start_date"]
        end_date = end_date or self.config["data"]["end_date"] or _today_str()
        cache_name = f"index_daily_{full_code}_{start_date}_{end_date}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=1)
            if cached is not None:
                return cached

        df = pd.DataFrame()
        if not self._em_banned:
            df = self._safe_call(ak.stock_zh_index_daily_em, symbol=full_code)
        if df is None or df.empty:
            # 新浪源兜底（东财 push2 限流时）
            df = self._safe_call(ak.stock_zh_index_daily, symbol=full_code)
        if df is None or df.empty:
            df = self._safe_call(
                ak.index_zh_a_hist,
                symbol=code6,
                period="daily",
                start_date=start_date,
                end_date=end_date,
            )
        if df is not None and not df.empty:
            date_col = "date" if "date" in df.columns else ("日期" if "日期" in df.columns else None)
            if date_col:
                df = df.copy()
                df[date_col] = pd.to_datetime(df[date_col])
                df = df[(df[date_col] >= pd.to_datetime(start_date)) & (df[date_col] <= pd.to_datetime(end_date))]
            self._save_cache(df, cache_name)
        return df

    def get_spot_snapshot(self, use_cache: bool = False) -> pd.DataFrame:
        """全 A 股实时快照（盘中用）。"""
        df = self._safe_call(ak.stock_zh_a_spot_em)
        if use_cache:
            self._save_cache(df, f"spot_{_today_str()}")
        return df

    # ------------------------------------------------------------------
    # 涨停 / 跌停 / 炸板 池
    # ------------------------------------------------------------------
    def get_limit_up_pool(self, date_str: str, use_cache: bool = True) -> pd.DataFrame:
        """涨停股池。date_str: YYYYMMDD。含连板数、封板资金、首封时间等。"""
        cache_name = f"zt_pool_{date_str}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=30)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_zt_pool_em, date=date_str)
        self._save_cache(df, cache_name)
        return df

    def get_previous_limit_up_pool(self, date_str: str, use_cache: bool = True) -> pd.DataFrame:
        """昨日涨停股池（今日表现，含溢价）。用于情绪判断。"""
        cache_name = f"zt_prev_pool_{date_str}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=30)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_zt_pool_previous_em, date=date_str)
        self._save_cache(df, cache_name)
        return df

    def get_zhaban_pool(self, date_str: str, use_cache: bool = True) -> pd.DataFrame:
        """炸板股池（曾涨停但收盘未封住）。"""
        cache_name = f"zbgc_pool_{date_str}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=30)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_zt_pool_zbgc_em, date=date_str)
        self._save_cache(df, cache_name)
        return df

    def get_dt_pool(self, date_str: str, use_cache: bool = True) -> pd.DataFrame:
        """跌停股池。"""
        cache_name = f"dt_pool_{date_str}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=30)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_zt_pool_dtgc_em, date=date_str)
        self._save_cache(df, cache_name)
        return df

    # ------------------------------------------------------------------
    # 板块（概念 / 行业）
    # ------------------------------------------------------------------
    def get_concept_list(self, use_cache: bool = True) -> pd.DataFrame:
        """概念板块名称列表（含涨跌幅、上涨/下跌家数、领涨股）。"""
        cache_name = "concept_list"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=0.5)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_board_concept_name_em)
        self._save_cache(df, cache_name)
        return df

    def get_industry_list(self, use_cache: bool = True) -> pd.DataFrame:
        """行业板块名称列表。"""
        cache_name = "industry_list"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=0.5)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_board_industry_name_em)
        self._save_cache(df, cache_name)
        return df

    def get_board_hist(
        self,
        board_name: str,
        board_type: str = "concept",
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        use_cache: bool = True,
    ) -> pd.DataFrame:
        """板块指数历史行情。board_type: concept / industry。"""
        start_date = start_date or self.config["data"]["start_date"]
        end_date = end_date or self.config["data"]["end_date"] or _today_str()
        cache_name = f"board_hist_{board_type}_{board_name}_{start_date}_{end_date}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=1)
            if cached is not None:
                return cached
        func = ak.stock_board_concept_hist_em if board_type == "concept" else ak.stock_board_industry_hist_em
        df = self._safe_call(
            func,
            symbol=board_name,
            period="daily",
            start_date=start_date,
            end_date=end_date,
            adjust="",
        )
        self._save_cache(df, cache_name)
        return df

    def get_board_cons(self, board_name: str, board_type: str = "concept", use_cache: bool = True) -> pd.DataFrame:
        """板块成分股。"""
        cache_name = f"board_cons_{board_type}_{board_name}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=0.5)
            if cached is not None:
                return cached
        func = ak.stock_board_concept_cons_em if board_type == "concept" else ak.stock_board_industry_cons_em
        df = self._safe_call(func, symbol=board_name)
        self._save_cache(df, cache_name)
        return df

    # ------------------------------------------------------------------
    # 资金流
    # ------------------------------------------------------------------
    def get_sector_fund_flow(self, indicator: str = "今日", sector_type: str = "行业资金流") -> pd.DataFrame:
        """板块资金流排名。indicator: 今日/5日/10日；sector_type: 行业资金流/概念资金流。"""
        return self._safe_call(ak.stock_sector_fund_flow_rank, indicator=indicator, sector_type=sector_type)

    def get_individual_fund_flow(self, symbol: str, market: Optional[str] = None) -> pd.DataFrame:
        """个股资金流（近 100 日）。"""
        code = normalize_code(symbol)
        if market is None:
            market = "sh" if code.startswith(("6", "688")) else "sz"
        return self._safe_call(ak.stock_individual_fund_flow, stock=code, market=market)

    def get_hot_rank(self, use_cache: bool = True) -> pd.DataFrame:
        """东财人气榜（A10 `popularity_rank` 的数据源；失败返回空表）。

        列名随接口版本变化（`代码` / `当前排名`），解析交给
        `strong_score.hot_rank_map()`，本方法只负责取数与缓存。
        """
        cache_name = "hot_rank"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=0.5)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_hot_rank_em)
        self._save_cache(df, cache_name)
        return df


    # ------------------------------------------------------------------
    # 排雷：解禁 / 减持
    # ------------------------------------------------------------------
    def get_restricted_release(self, symbol: str, use_cache: bool = True) -> pd.DataFrame:
        """个股限售解禁队列。"""
        code = normalize_code(symbol)
        cache_name = f"restricted_release_{code}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=1)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_restricted_release_queue_em, symbol=code)
        self._save_cache(df, cache_name)
        return df

    def get_hold_management(self, symbol: str, use_cache: bool = True) -> pd.DataFrame:
        """个股股东增减持明细。"""
        code = normalize_code(symbol)
        cache_name = f"hold_mgmt_{code}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=1)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_hold_management_detail_em, symbol=code)
        self._save_cache(df, cache_name)
        return df

    # ------------------------------------------------------------------
    # 龙虎榜：akshare（东财）+ tushare（交叉校验）
    # ------------------------------------------------------------------
    def get_lhb_akshare(
        self, start_date: str, end_date: str, use_cache: bool = True
    ) -> pd.DataFrame:
        """龙虎榜每日详情（东方财富源）。"""
        cache_name = f"lhb_ak_{start_date}_{end_date}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=30)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_lhb_detail_em, start_date=start_date, end_date=end_date)
        self._save_cache(df, cache_name)
        return df

    def get_lhb_yyb_rank(self, start_date: str, end_date: str, use_cache: bool = True) -> pd.DataFrame:
        """营业部排行（识别游资席位）。"""
        cache_name = f"lhb_yyb_{start_date}_{end_date}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=30)
            if cached is not None:
                return cached
        df = self._safe_call(ak.stock_lhb_yybph_em, start_date=start_date, end_date=end_date)
        self._save_cache(df, cache_name)
        return df

    def _get_tushare_pro(self):
        token = self.config.get("tushare", {}).get("token", "")
        if not token or ts is None:
            return None
        if self._tushare_pro is None:
            try:
                self._tushare_pro = ts.pro_api(token)
            except Exception as e:  # noqa: BLE001
                logger.warning("tushare 初始化失败: %s", e)
                return None
        return self._tushare_pro

    def get_lhb_tushare(self, trade_date: str, use_cache: bool = True) -> pd.DataFrame:
        """龙虎榜每日明细（tushare top_list）。未配置 token 返回空表。"""
        pro = self._get_tushare_pro()
        if pro is None:
            return pd.DataFrame()
        cache_name = f"lhb_ts_{trade_date}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=30)
            if cached is not None:
                return cached
        try:
            df = pro.top_list(trade_date=trade_date)
        except Exception as e:  # noqa: BLE001
            logger.warning("tushare top_list 失败 %s: %s", trade_date, e)
            return pd.DataFrame()
        self._save_cache(df, cache_name)
        return df

    def get_lhb_inst_tushare(self, trade_date: str, use_cache: bool = True) -> pd.DataFrame:
        """龙虎榜机构/营业部买卖明细（tushare top_inst）。"""
        pro = self._get_tushare_pro()
        if pro is None:
            return pd.DataFrame()
        cache_name = f"lhb_ts_inst_{trade_date}"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=30)
            if cached is not None:
                return cached
        try:
            df = pro.top_inst(trade_date=trade_date)
        except Exception as e:  # noqa: BLE001
            logger.warning("tushare top_inst 失败 %s: %s", trade_date, e)
            return pd.DataFrame()
        self._save_cache(df, cache_name)
        return df

    def get_trade_dates(self, use_cache: bool = True) -> pd.DataFrame:
        """交易日历。"""
        cache_name = "trade_dates"
        if use_cache:
            cached = self._load_cache(cache_name, max_age_days=7)
            if cached is not None:
                return cached
        df = self._safe_call(ak.tool_trade_date_hist_sina)
        self._save_cache(df, cache_name)
        return df

    def get_latest_trade_date(self, on_or_before: Optional[str] = None, use_cache: bool = True) -> str:
        """返回 <= 指定日（默认今天）的最近交易日，格式 YYYYMMDD。"""
        today = _today_str()
        try:
            td = self.get_trade_dates(use_cache=use_cache)
            if td is None or td.empty:
                return on_or_before or today
            col = "trade_date" if "trade_date" in td.columns else td.columns[0]
            dates = pd.to_datetime(td[col], errors="coerce").dropna()
            target = pd.Timestamp(on_or_before or today)
            valid = dates[dates <= target]
            if valid.empty:
                return on_or_before or today
            return valid.iloc[-1].strftime("%Y%m%d")
        except Exception as e:  # noqa: BLE001
            logger.warning("获取最近交易日失败: %s", e)
            return on_or_before or today



