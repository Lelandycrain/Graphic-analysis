"""数据清洗与标准化：列名统一、龙虎榜双源交叉校验。

统一后的日线 schema:
    date, open, high, low, close, volume, amount, pct_chg, turnover
"""
from __future__ import annotations

import logging
from typing import Optional

import pandas as pd

logger = logging.getLogger(__name__)

# akshare 中文列 -> 标准列
CN_COLUMN_MAP = {
    "日期": "date", "时间": "date", "股票代码": "code",
    "开盘": "open", "收盘": "close", "最高": "high", "最低": "low",
    "成交量": "volume", "成交额": "amount", "振幅": "amplitude",
    "涨跌幅": "pct_chg", "涨跌额": "chg", "换手率": "turnover",
}

# tushare 龙虎榜列 -> 标准列
TS_LHB_COLUMN_MAP = {
    "trade_date": "date", "ts_code": "code", "name": "name", "close": "close",
    "pct_change": "pct_chg", "turnover_rate": "turnover", "amount": "amount",
    "l_sell": "l_sell", "l_buy": "l_buy", "l_amount": "l_amount",
    "net_amount": "net_amount", "net_rate": "net_rate",
    "amount_rate": "amount_rate", "float_values": "float_mktcap", "reason": "reason",
}

# akshare 龙虎榜列 -> 标准列
AK_LHB_COLUMN_MAP = {
    "代码": "code", "名称": "name", "上榜日": "date", "收盘价": "close",
    "涨跌幅": "pct_chg", "龙虎榜净买额": "net_amount", "龙虎榜买入额": "l_buy",
    "龙虎榜卖出额": "l_sell", "龙虎榜成交额": "l_amount",
    "换手率": "turnover", "流通市值": "float_mktcap", "上榜原因": "reason",
}

STANDARD_DAILY_COLS = [
    "date", "open", "high", "low", "close",
    "volume", "amount", "pct_chg", "turnover",
]


def _rename_known(df: pd.DataFrame, mapping: dict) -> pd.DataFrame:
    df = df.copy()
    rename = {k: v for k, v in mapping.items() if k in df.columns}
    return df.rename(columns=rename)


def standardize_daily(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    """把 akshare 个股/指数日线统一为标准 schema。"""
    if df is None or df.empty:
        return pd.DataFrame(columns=STANDARD_DAILY_COLS)
    out = _rename_known(df, CN_COLUMN_MAP)
    if "date" not in out.columns:
        logger.warning("standardize_daily: 找不到日期列, 现有列=%s", list(df.columns))
        return pd.DataFrame(columns=STANDARD_DAILY_COLS)
    out["date"] = pd.to_datetime(out["date"])
    for col in ["open", "high", "low", "close", "volume", "amount", "pct_chg", "turnover"]:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
        else:
            out[col] = float("nan")
    # 新浪源无 pct_chg 列，由收盘价推算（单位：百分数，与东财一致）
    if out["pct_chg"].isna().all():
        out["pct_chg"] = out["close"].pct_change() * 100.0
    out = out.sort_values("date").drop_duplicates("date").reset_index(drop=True)
    return out[STANDARD_DAILY_COLS]


def standardize_index_daily(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    """指数日线标准化（指数一般没有换手率）。"""
    return standardize_daily(df)


def standardize_lhb_akshare(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    """标准化 akshare 龙虎榜详情。"""
    if df is None or df.empty:
        return pd.DataFrame()
    out = _rename_known(df, AK_LHB_COLUMN_MAP)
    if "code" in out.columns:
        out["code"] = out["code"].astype(str).str.zfill(6)
    if "date" in out.columns:
        out["date"] = pd.to_datetime(out["date"], errors="coerce")
    for col in ["net_amount", "l_buy", "l_sell", "l_amount", "pct_chg", "turnover", "float_mktcap"]:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
    return out.drop_duplicates(subset=["code", "date"]).reset_index(drop=True)


def standardize_lhb_tushare(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    """标准化 tushare top_list 龙虎榜。"""
    if df is None or df.empty:
        return pd.DataFrame()
    out = _rename_known(df, TS_LHB_COLUMN_MAP)
    if "code" in out.columns:
        out["code"] = out["code"].astype(str).str.split(".").str[0].str.zfill(6)
    if "date" in out.columns:
        out["date"] = pd.to_datetime(out["date"], errors="coerce")
    for col in ["net_amount", "l_buy", "l_sell", "l_amount", "pct_chg", "turnover", "float_mktcap"]:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
    return out.drop_duplicates(subset=["code", "date"]).reset_index(drop=True)


def cross_validate_lhb(
    ak_df: Optional[pd.DataFrame],
    ts_df: Optional[pd.DataFrame],
    trade_date: str,
) -> pd.DataFrame:
    """龙虎榜双源交叉校验。

    返回列:
        code, name, net_amount_ak, net_amount_ts, in_ak, in_ts,
        net_direction_agree, diff_ratio, flag
    flag: both_agree / both_disagree / only_akshare / only_tushare / no_data
    """
    ak = standardize_lhb_akshare(ak_df)
    ts = standardize_lhb_tushare(ts_df)
    d = pd.to_datetime(trade_date, format="%Y%m%d", errors="coerce")

    if not ak.empty and "date" in ak.columns:
        ak = ak[ak["date"] == d]
    if not ts.empty and "date" in ts.columns:
        ts = ts[ts["date"] == d]

    if not ak.empty:
        ak_s = ak[["code", "name", "net_amount"]].rename(
            columns={"name": "name_ak", "net_amount": "net_amount_ak"}
        )
    else:
        ak_s = pd.DataFrame(columns=["code", "name_ak", "net_amount_ak"])

    if not ts.empty:
        ts_s = ts[["code", "name", "net_amount"]].rename(
            columns={"name": "name_ts", "net_amount": "net_amount_ts"}
        )
    else:
        ts_s = pd.DataFrame(columns=["code", "name_ts", "net_amount_ts"])

    merged = ak_s.merge(ts_s, on="code", how="outer")
    merged["in_ak"] = merged["net_amount_ak"].notna()
    merged["in_ts"] = merged["net_amount_ts"].notna()
    merged["name"] = merged["name_ak"].fillna(merged.get("name_ts"))

    def _flag(row) -> str:
        if row["in_ak"] and row["in_ts"]:
            a, t = row["net_amount_ak"], row["net_amount_ts"]
            if pd.notna(a) and pd.notna(t) and (a >= 0) == (t >= 0):
                return "both_agree"
            return "both_disagree"
        return "only_akshare" if row["in_ak"] else ("only_tushare" if row["in_ts"] else "no_data")

    merged["flag"] = merged.apply(_flag, axis=1)
    merged["net_direction_agree"] = merged["flag"] == "both_agree"
    denom = merged["net_amount_ak"].abs().where(merged["net_amount_ak"].abs() > 0)
    merged["diff_ratio"] = (merged["net_amount_ts"] - merged["net_amount_ak"]).abs() / denom
    merged["date"] = d
    return merged.reset_index(drop=True)

