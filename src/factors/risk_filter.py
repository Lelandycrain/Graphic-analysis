"""排雷因子：ST、严重异常波动（涨跌幅偏离值）、解禁、减持。

偏离值口径（doc 12.3.1，[硬约束]）:
    **交易所口径 = 区间涨跌幅相减（含复利）**：
        dev_Nd = (个股期末收盘 / 个股期初收盘 − 1) − (指数期末收盘 / 指数期初收盘 − 1)
    期初 = 窗口前一个交易日收盘（除权已由复权价处理）
    对照口径 daily：Σ(个股日涨幅 − 指数日涨幅) —— **会漏掉复利，系统性低估**
    （实测 002148 2026-11-24：区间 +100.09% vs 累加 +77.55%，差 22.5pct，
      用 daily 会漏判严重异动）

基准指数（该板块 A 股综合指数，固定写死，见 config.DEVIATION_BENCHMARK）:
    沪市主板 000002 / 深市主板 399107 / 创业板 399102 / 科创板 000688 / 北交所 899050

严重异动（[硬约束]）:
    10 日偏离 >= +100% 或 <= -50%；30 日偏离 >= +200% 或 <= -70%
    **连续 10 个交易日内出现 3 次同向异常波动**（每次=3 日偏离 ≥ 板块阈值）亦构成严重异动
    单次 3 日异动（异常波动）只作 INFO 提示，**不否决开仓**（doc 12.2.1）；
    但 10 日内累计 3 次同向 → 升级为严重异动，一票否决（doc 12.2 第 3 条）
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd

from src.config import CONFIG, DEVIATION_BENCHMARK
from src.data.cleaner import standardize_daily, standardize_index_daily
from src.data.name_cache import st_codes as _load_st_codes
from src.utils import (get_benchmark_index, get_board, get_board_name,
                       get_limit_pct, is_st, normalize_code)

logger = logging.getLogger(__name__)

# 基准指数别名，便于对照 doc 12.3.2 审查
BENCHMARK_INDEX: Dict[str, str] = dict(DEVIATION_BENCHMARK)

SEVERE_10D = float(CONFIG["risk"]["severe_deviation_10d"])
SEVERE_30D = float(CONFIG["risk"]["severe_deviation_30d"])
# 兼容旧口径（= orange 档）
WARNING_RATIO = float(CONFIG["risk"].get("warning_ratio", 0.80))
WARNING_LEVELS: Dict[str, float] = dict(
    CONFIG["risk"].get("warning_levels") or {"red": 0.90, "orange": 0.80, "yellow": 0.65}
)
SEVERE_DROP_10D = float(CONFIG["risk"].get("severe_drop_10d", -0.50))
SEVERE_DROP_30D = float(CONFIG["risk"].get("severe_drop_30d", -0.70))
SEVERE_BY_BOARD: Dict[str, Dict[str, float]] = dict(CONFIG["risk"].get("severe_by_board") or {})


def severe_thresholds(board: Optional[str] = None) -> Dict[str, float]:
    """严重异动阈值（按板块）。官方原文：北交所 10 日 +150%（-60%）、30 日 +300%（-75%）。"""
    th = {"up_10d": SEVERE_10D, "up_30d": SEVERE_30D,
          "down_10d": SEVERE_DROP_10D, "down_30d": SEVERE_DROP_30D}
    if board and board in SEVERE_BY_BOARD:
        for k, v in (SEVERE_BY_BOARD[board] or {}).items():
            if k in th:
                th[k] = float(v)
    return th
DEVIATION_METHOD = str(CONFIG["risk"].get("deviation_method", "daily")).lower()
ABNORMAL_3D: Dict[str, float] = dict(CONFIG["risk"].get("abnormal_deviation_3d") or {})
# ⚠️ 已废弃：2026 修订取消 ST 5%，ST 不再单列更低异动阈值（保留常量仅为兼容旧配置读取）
ST_ABNORMAL_3D = float(CONFIG["risk"].get("st_abnormal_3d", 0.15))
_SA = dict(CONFIG["risk"].get("severe_abnormal") or {})
SEVERE_ABNORMAL_LOOKBACK = int(_SA.get("lookback", 10))
# 官方原文（docs/官方依据/原文/）：
#   沪/深主板 10 日内 4 次同向异常波动；创业板 3 次；科创板 3 次；北交所 3 次（推断）
_BY_BOARD = {"sh_main": 4, "sz_main": 4, "chinext": 3, "star": 3, "bse": 3}
SEVERE_ABNORMAL_TIMES: Dict[str, int] = (
    dict(_SA["times"]) if isinstance(_SA.get("times"), dict) else dict(_BY_BOARD)
)
LIMIT_DOWN_CFG: Dict[str, float] = dict(
    CONFIG["risk"].get("limit_down_score") or {"warn_10d": 0.85, "warn_30d": 0.85, "block": 0.60, "reduce": 0.40}
)
LEVEL_BLOCK = ("RED", "ORANGE")  # 禁止开仓的等级



def _close_on_or_before(indexed: pd.DataFrame, dt: pd.Timestamp) -> Optional[float]:
    """取 <= dt 的最近收盘价。"""
    sub = indexed[indexed.index <= dt]
    if sub.empty:
        return None
    return float(sub["close"].iloc[-1])


def _aligned_returns(
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
) -> Optional[pd.DataFrame]:
    """按交易日对齐个股与基准指数，返回逐日收益率与逐日偏离值。

    列: date, close_stk, close_idx, ret_stk, ret_idx, dev_daily
    """
    s = standardize_daily(stock_daily)
    idx = standardize_index_daily(index_daily)
    if s.empty or idx.empty:
        return None
    s = s[["date", "close"]].rename(columns={"close": "close_stk"})
    idx = idx[["date", "close"]].rename(columns={"close": "close_idx"})
    df = s.merge(idx, on="date", how="inner").sort_values("date").reset_index(drop=True)
    if len(df) < 2:
        return None
    df["ret_stk"] = df["close_stk"].pct_change()
    df["ret_idx"] = df["close_idx"].pct_change()
    df["dev_daily"] = df["ret_stk"] - df["ret_idx"]
    return df.dropna(subset=["ret_stk", "ret_idx"]).reset_index(drop=True)


def compute_daily_deviation(
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
    window: int,
) -> Optional[Dict[str, Any]]:
    """逐日差值累加口径（交易所口径，doc 12.3.1）。

    deviation = Σ(个股日涨幅 − 指数日涨幅)，最近 window 个交易日。

    与区间法的差别：
      - 复权（分红送转）不影响逐日累加，区间法会失真
      - 中途停牌按实际交易日推进，不会"跳空"
      - 波动剧烈时两者可相差数个百分点
    """
    df = _aligned_returns(stock_daily, index_daily)
    if df is None or window < 1 or len(df) < window:
        return None
    tail = df.tail(window)
    end_dt = tail["date"].iloc[-1]
    n = len(df)
    base_idx = n - window - 1
    start_dt = df["date"].iloc[base_idx] if base_idx >= 0 else df["date"].iloc[0]
    stock_ret = (
        float(df["close_stk"].iloc[-1] / df["close_stk"].iloc[base_idx] - 1.0)
        if base_idx >= 0 and df["close_stk"].iloc[base_idx]
        else float("nan")
    )
    index_ret = (
        float(df["close_idx"].iloc[-1] / df["close_idx"].iloc[base_idx] - 1.0)
        if base_idx >= 0 and df["close_idx"].iloc[base_idx]
        else float("nan")
    )
    return {
        "window": window,
        "method": "daily",
        "days": int(len(tail)),
        "start": start_dt,
        "end": end_dt,
        "stock_ret": stock_ret,
        "index_ret": index_ret,
        "deviation": float(tail["dev_daily"].sum()),
    }


def _interval_deviation(
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
    window: int,
) -> Optional[Dict[str, Any]]:
    """区间涨跌幅相减（**交易所公告口径**，doc 12.3.1）。

    窗口按**市场交易日**推进（以基准指数日历为准）：
    个股停牌日按停牌前收盘价前向填充（停牌期间涨跌幅视为 0），
    与交易所"停牌不改变偏离值"的处理一致。
    """
    s = standardize_daily(stock_daily)
    idx = standardize_index_daily(index_daily)
    if s.empty or idx.empty:
        return None
    ci = idx.set_index("date").sort_index()["close"]
    cs = s.set_index("date").sort_index()["close"]
    # 窗口终点 = 个股与指数共同的最后一天（数据滞后时**不**用旧价外推，交给调用方标注）
    end_dt = min(cs.index.max(), ci.index.max())
    cal_idx = ci.index[ci.index <= end_dt]
    if cs.index.max() < end_dt:
        cal_idx = cal_idx[cal_idx <= cs.index.max()]
    # 以指数日历为刻度；个股停牌日按前值填充（停牌期间涨跌幅视为 0）
    cs = cs.reindex(cs.index.union(cal_idx)).ffill().reindex(cal_idx)
    cal = pd.DataFrame({"ci": ci.reindex(cal_idx), "cs": cs}).dropna(subset=["ci", "cs"])
    if len(cal) < window + 1:
        return None
    b = len(cal) - window - 1
    start_dt, end_dt = cal.index[b], cal.index[-1]
    if pd.isna(cal["cs"].iloc[b]) or pd.isna(cal["cs"].iloc[-1]):
        return None
    stock_ret = float(cal["cs"].iloc[-1] / cal["cs"].iloc[b] - 1.0)
    index_ret = float(cal["ci"].iloc[-1] / cal["ci"].iloc[b] - 1.0)
    return {
        "window": window,
        "method": "interval",
        "days": window,
        "start": start_dt,
        "end": end_dt,
        "stock_base": float(cal["cs"].iloc[b]),
        "stock_end": float(cal["cs"].iloc[-1]),
        "index_base": float(cal["ci"].iloc[b]),
        "index_end": float(cal["ci"].iloc[-1]),
        "stock_ret": stock_ret,
        "index_ret": index_ret,
        "deviation": stock_ret - index_ret,
    }


def compute_window_deviation(
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
    window: int,
    method: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """计算个股相对基准指数 window 个交易日的涨跌幅偏离值。

    method:
        "interval" -> 区间涨跌幅相减（**默认，交易所公告口径**，含复利；停牌日按前收盘填充）
        "daily"    -> 逐日差值累加（研究对照，低估复利，勿用于合规判断）
    """
    m = (method or DEVIATION_METHOD).lower()
    if m == "interval":
        return _interval_deviation(stock_daily, index_daily, window)
    return compute_daily_deviation(stock_daily, index_daily, window)


def classify_deviation_level(
    dev10: Optional[float],
    dev30: Optional[float],
    levels: Optional[Dict[str, float]] = None,
    board: Optional[str] = None,
) -> str:
    """预警区四级（doc 12.3.3）：GREEN / YELLOW / ORANGE / RED。

    只看 10 日 / 30 日（3 日不参与预警，否则天天误报）。
    阈值按板块取（北交所 10/30 日分别为 150%/300%）。
    """
    lv = levels or WARNING_LEVELS
    th = severe_thresholds(board)
    r10 = float(dev10 or 0.0) / th["up_10d"] if th["up_10d"] else 0.0
    r30 = float(dev30 or 0.0) / th["up_30d"] if th["up_30d"] else 0.0
    max_warn = max(r10, r30)
    if max_warn >= float(lv.get("red", 0.90)):
        return "RED"
    if max_warn >= float(lv.get("orange", 0.80)):
        return "ORANGE"
    if max_warn >= float(lv.get("yellow", 0.65)):
        return "YELLOW"
    return "GREEN"


def abnormal_3d_threshold(stock_code: str, stock_name: str = "") -> float:
    """3 日异动阈值（按板块：主板 ±20%、创业板/科创板 ±30%、北交所 ±40%）。

    ⚠️ 2026 修订后**不再对 ST 单列更低阈值**（上交所《起草说明》：主板风险警示股涨跌幅由 5% 调为 10%，
    与主板其他股票一致；5.4.2/5.4.3 只按"股票"设阈值）。原 `st_abnormal_3d=0.15` 已废弃。
    """
    return float(ABNORMAL_3D.get(get_board(stock_code), 0.20))


# ---- 无涨跌幅限制（原文：上交所 5.4.5、深交所 5.4.5、北交所 5.4.5：
#      「无价格涨跌幅限制的股票不纳入异常波动指标和严重异常波动指标的计算」）
NO_LIMIT_FIRST_DAYS: Dict[str, int] = dict(
    (CONFIG["risk"].get("no_price_limit") or {}).get("first_days")
    or {"sh_main": 5, "sz_main": 5, "chinext": 5, "star": 5, "bse": 1}
)
NO_LIMIT_TOL = float((CONFIG["risk"].get("no_price_limit") or {}).get("excess_tolerance", 0.005))


def is_price_limited(
    stock_code: str,
    stock_name: str = "",
    pct_chg: Optional[float] = None,
    bars_since_list: Optional[int] = None,
    board: Optional[str] = None,
) -> bool:
    """是否属于「有价格涨跌幅限制」的股票（原文：三所均规定无限制者不纳入计算）。

    判定依据（按可靠性排序）：
      1) `bars_since_list`：上市以来第几个交易日（0 = 上市首日）< 板块免限天数 → 无限制
         （主板/北交所首日无限制；创业板、科创板前 5 个交易日无限制）
      2) `pct_chg`：当日涨跌幅超过板块限制 + 容差 → 已是"无限制"状态（数据旁证）
      3) 退市整理期：名称含「退市」且当日涨跌幅超限 → 视为无限制
    数据不足时**默认按有限制处理**（宁可算，不静默放过）。
    """
    b = board or get_board(stock_code)
    if bars_since_list is not None:
        if int(bars_since_list) < int(NO_LIMIT_FIRST_DAYS.get(b, 1)):
            return False
    if pct_chg is not None:
        try:
            lim = float(get_limit_pct(stock_code))          # 0.10 / 0.20 / 0.30
            if abs(float(pct_chg)) / 100.0 > lim + NO_LIMIT_TOL:
                return False
        except Exception:  # noqa: BLE001
            pass
    if "退市" in (stock_name or "") and pct_chg is not None and abs(float(pct_chg)) / 100.0 > 0.105:
        return False
    return True


def turnover_abnormal(
    stock_daily: pd.DataFrame,
    window: int = 3,
    prior: int = 5,
    ratio: Optional[float] = None,
    cum: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """换手率异常（原文：上交所 5.4.2(二)、深交所 5.4.3(二)）：

    连续 3 个交易日日均换手率 / 前 5 个交易日日均换手率 ≥ **30 倍**，
    且该 3 个交易日累计换手率 ≥ **20%** → 属于**异常波动**。

    ⚠️ 需要 `turnover` 列（换手率）。本地 `bulk_hist/*.pkl` 的 turnover 目前多为 None
    （数据缺口），此时返回 None（**不猜测、不误报**）。
    """
    c = CONFIG["risk"].get("turnover_abnormal") or {}
    r_th = float(ratio if ratio is not None else c.get("ratio", 30.0))
    c_th = float(cum if cum is not None else c.get("cum", 0.20))
    d = standardize_daily(stock_daily)
    if d.empty or "turnover" not in d.columns:
        return None
    t = pd.to_numeric(d["turnover"], errors="coerce").dropna()
    if len(t) < window + prior:
        return None
    seg = t.tail(window + prior)
    if float(seg.max()) > 1.5:          # 百分数口径 → 转小数
        seg = seg / 100.0
    recent = seg.tail(window)
    base = seg.iloc[:prior]
    if float(base.mean()) <= 0:
        return None
    r = float(recent.mean() / base.mean())
    csum = float(recent.sum())
    return {"window": window, "prior": prior, "ratio": r, "cum": csum,
            "ratio_threshold": r_th, "cum_threshold": c_th,
            "triggered": bool(r >= r_th and csum >= c_th)}


def data_completeness(
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
    end_date: Optional[Any] = None,
) -> Dict[str, Any]:
    """计算前的数据完整性校验（**先补全再计算**）。

    返回 {ok, stock_last, index_last, end_date, missing}：
      · `end_date` 缺省 = 指数最后一天（市场交易日）
      · 个股最后一天 < end_date → ok=False（**不允许**用滞后数据算偏离）
      · 个股缺失的交易日数量给出（停牌 vs 数据缺口由调用方判断）
    """
    s = standardize_daily(stock_daily)
    idx = standardize_index_daily(index_daily)
    if s.empty or idx.empty:
        return {"ok": False, "stock_last": None, "index_last": None,
                "end_date": None, "missing_days": None,
                "reason": "个股或指数无数据"}
    s_last = pd.Timestamp(s["date"].max())
    i_last = pd.Timestamp(idx["date"].max())
    end = pd.Timestamp(end_date) if end_date is not None else i_last
    ok = bool(s_last >= end and i_last >= end)
    miss = None
    if ok:
        seg = idx[(idx["date"] > s_last)]
        miss = int(len(seg))
    reason = ""
    if not ok:
        reason = (f"个股日线止于 {s_last.date()}、指数止于 {i_last.date()}，"
                  f"未覆盖 {end.date()} → 不计算（先补齐数据）")
    return {"ok": ok, "stock_last": s_last, "index_last": i_last,
            "end_date": end, "missing_days": miss, "reason": reason}


def deviation_steps(
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
    window: int,
    board: Optional[str] = None,
    method: Optional[str] = None,
    end_date: Optional[Any] = None,
) -> Dict[str, Any]:
    """给出**可核对的计算步骤**（官方口径：区间涨跌幅相减）。

    返回含：基期/期末日期与收盘、个股涨幅、指数涨幅、偏离值、阈值与红线占比、
    以及数据完整性校验结果（不完整时 `ok=False`，不给偏离值）。
    """
    chk = data_completeness(stock_daily, index_daily, end_date=end_date)
    out: Dict[str, Any] = {"window": int(window), "completeness": chk, "ok": chk["ok"]}
    if not chk["ok"]:
        out["deviation"] = None
        return out
    m = str(method or DEVIATION_METHOD).lower()
    if m == "interval":
        r = _interval_deviation(stock_daily, index_daily, window)
    else:
        r = compute_daily_deviation(stock_daily, index_daily, window)
    if r is None:
        out["ok"] = False
        out["deviation"] = None
        out["reason"] = "窗口长度不足"
        return out
    th = severe_thresholds(board)
    th_val = th["up_10d"] if window == 10 else (th["up_30d"] if window == 30 else None)
    out.update({
        "method": r["method"],
        "base_date": pd.Timestamp(r["start"]),
        "end_date": pd.Timestamp(r["end"]),
        "stock_base": r.get("stock_base"),
        "stock_end": r.get("stock_end"),
        "index_base": r.get("index_base"),
        "index_end": r.get("index_end"),
        "stock_ret": r["stock_ret"],
        "index_ret": r["index_ret"],
        "deviation": r["deviation"],
        "threshold": th_val,
        "ratio": (None if not th_val else r["deviation"] / th_val),
        "triggered": (None if not th_val else bool(r["deviation"] >= th_val)),
    })
    return out


def abnormal_counts(
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
    threshold: float = 0.20,
    lookback: Optional[int] = None,
    times: Optional[int] = None,
    method: Optional[str] = None,
    board: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """连续 3 日偏离 ≥ 阈值 = 一次「异常波动」；统计最近 lookback 个交易日内的同向次数。

    官方原文（docs/官方依据/原文/）：
      上交所 5.4.3(一) / 深交所 5.4.4(一)：**主板** 连续 10 个交易日内 **4 次**同向异常波动
      深交所 5.4.4(一)：**创业板** 3 次；上交所 6.11(一)：**科创板** 3 次
      北交所：3 次（推断，原文待补）

    `times` 未显式给出时按 `board` 取（config: risk.severe_abnormal.times）。

    返回 up_count / down_count / severe_up / severe_down / dates（触发日）。
    """
    lb = int(lookback if lookback is not None else SEVERE_ABNORMAL_LOOKBACK)
    if times is not None:
        tm = int(times)
    elif board:
        tm = int(SEVERE_ABNORMAL_TIMES.get(board, 3))
    else:
        tm = int(SEVERE_ABNORMAL_TIMES.get("sz_main", 4))
    df = _aligned_returns(stock_daily, index_daily)
    if df is None or len(df) < 4:
        return None
    if str(method or DEVIATION_METHOD).lower() == "interval":
        # 区间口径：3 个交易日跨度 = close[t]/close[t-3] − 1
        dev3 = df["close_stk"].pct_change(3) - df["close_idx"].pct_change(3)
    else:
        dev3 = df["dev_daily"].rolling(3).sum()
    tail = df.assign(dev3=dev3).dropna(subset=["dev3"]).tail(lb)
    if tail.empty:
        return None
    up = tail[tail["dev3"] >= threshold]
    down = tail[tail["dev3"] <= -threshold]
    return {
        "window": 3,
        "lookback": lb,
        "times": tm,
        "threshold": float(threshold),
        "up_count": int(len(up)),
        "down_count": int(len(down)),
        "severe_up": bool(len(up) >= tm),
        "severe_down": bool(len(down) >= tm),
        "dates": [str(pd.Timestamp(x).date()) for x in up["date"].tolist()],
    }


def next_day_limit_down_score(
    dev10: Optional[float] = None,
    dev30: Optional[float] = None,
    *,
    severe_announcement: bool = False,
    lhb_inst_sell: bool = False,
    lhb_hot_money_sell: bool = False,
    tail_drop: bool = False,
    break_count: int = 0,
    next_auction_gap: Optional[float] = None,
    cfg: Optional[Dict[str, float]] = None,
    board: Optional[str] = None,
) -> float:
    """次日跌停风险分（0~1，doc 12.3.4）。

    权重：10 日 0.40 + 30 日 0.30 为主导项，其余为确认信号。

    ⚠️ `next_auction_gap` 属于**次日数据**，只能用于盘前/盘中决策，回测严禁传入。
    """
    c = cfg or LIMIT_DOWN_CFG
    th = severe_thresholds(board)
    w10 = float(c.get("warn_10d", 0.85))
    w30 = float(c.get("warn_30d", 0.85))
    score = 0.0
    if dev10 is not None and dev10 >= th["up_10d"] * w10:
        score += 0.40
    if dev30 is not None and dev30 >= th["up_30d"] * w30:
        score += 0.30
    if severe_announcement:
        score += 0.10
    if lhb_inst_sell or lhb_hot_money_sell:
        score += 0.10
    if tail_drop or (break_count or 0) > 0:
        score += 0.05
    if next_auction_gap is not None and next_auction_gap < -0.03:
        score += 0.05
    return round(min(score, 1.0), 4)



def check_severe_deviation(
    stock_code: str,
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
    stock_name: str = "",
    method: Optional[str] = None,
    reset_date: Optional[Any] = None,
    bars_since_list: Optional[int] = None,
) -> Dict[str, Any]:
    """检查异常波动 / 严重异常波动。

    返回:
        dev3 / dev10 / dev30      : 累计偏离值（默认逐日累加口径）
        deviation_level           : GREEN / YELLOW / ORANGE / RED（只看 10/30 日）
        level                     : normal / watch / warning / severe / no_data
        triggered                 : 是否触发严重异动（含下跌方向）
        block_open                : 是否禁止开仓（severe 或 RED/ORANGE）
        info_abnormal_3d          : 3 日异动（仅提示，不否决）
        risk_limit_down_next_day_score : 次日跌停风险分（T 日可算部分）
        reasons                   : 说明
    """
    board = get_board(stock_code)
    last_pct = None
    try:
        _p = pd.to_numeric(stock_daily["pct_chg"], errors="coerce").dropna()
        last_pct = float(_p.iloc[-1]) if len(_p) else None
    except Exception:  # noqa: BLE001
        last_pct = None
    limited = is_price_limited(stock_code, stock_name, pct_chg=last_pct,
                               bars_since_list=bars_since_list, board=board)
    result: Dict[str, Any] = {
        "board": board,
        "board_name": get_board_name(stock_code),
        "benchmark": get_benchmark_index(stock_code),
        "method": (method or DEVIATION_METHOD).lower(),
        "excluded": not limited,
        "reset_date": None if reset_date is None else str(pd.Timestamp(reset_date).date()),
        "dev3": None,
        "dev10": None,
        "dev30": None,
        "deviation_level": "GREEN",
        "level": "unknown",
        "triggered": False,
        "block_open": False,
        "info_abnormal_3d": False,
        "abnormal_3d_threshold": abnormal_3d_threshold(stock_code, stock_name),
        "abn_up_count_10d": None,
        "abn_down_count_10d": None,
        "abn_times": None,
        "abn_severe": False,
        "turnover_abnormal": None,
        "risk_limit_down_next_day_score": 0.0,
        "reasons": [],
    }
    if not limited:
        result["level"] = "excluded"
        result["reasons"].append(
            "无价格涨跌幅限制的股票不纳入异常波动 / 严重异常波动指标计算"
            "（上交所 5.4.5、深交所 5.4.5、北交所 5.4.5）"
        )
        return result

    # 原文：异常波动指标/严重异常波动指标自公布次一交易日或复牌之日起重新计算（三所同款）
    if reset_date is not None:
        rd = pd.Timestamp(reset_date)
        try:
            stock_daily = stock_daily[pd.to_datetime(stock_daily["date"]) > rd]
            index_daily = index_daily[pd.to_datetime(index_daily["date"]) > rd]
        except Exception:  # noqa: BLE001
            pass

    d3 = compute_window_deviation(stock_daily, index_daily, 3, method=method)
    d10 = compute_window_deviation(stock_daily, index_daily, 10, method=method)
    d30 = compute_window_deviation(stock_daily, index_daily, 30, method=method)
    for key, d in (("dev3", d3), ("dev10", d10), ("dev30", d30)):
        if d is not None:
            result[key] = d["deviation"]

    if d10 is None and d30 is None:
        result["level"] = "no_data"
        result["reasons"].append("数据不足，无法计算偏离值")
        return result

    abn = abnormal_counts(stock_daily, index_daily, threshold=result["abnormal_3d_threshold"],
                          method=method, board=board)
    if abn is not None:
        result["abn_up_count_10d"] = abn["up_count"]
        result["abn_down_count_10d"] = abn["down_count"]
        result["abn_times"] = abn["times"]
        result["abn_severe"] = bool(abn["severe_up"] or abn["severe_down"])

    dev10 = result["dev10"] or 0.0
    dev30 = result["dev30"] or 0.0
    dev3 = result["dev3"] or 0.0

    th = severe_thresholds(board)
    severe_up = ((dev10 >= th["up_10d"]) or (dev30 >= th["up_30d"])
                 or bool(abn and abn["severe_up"]))
    severe_down = ((dev10 <= th["down_10d"]) or (dev30 <= th["down_30d"])
                   or bool(abn and abn["severe_down"]))
    result["thresholds"] = th
    result["triggered"] = bool(severe_up or severe_down)
    result["deviation_level"] = classify_deviation_level(result["dev10"], result["dev30"],
                                                         board=board)
    result["info_abnormal_3d"] = bool(dev3 >= result["abnormal_3d_threshold"])
    result["risk_limit_down_next_day_score"] = next_day_limit_down_score(
        result["dev10"], result["dev30"], board=board
    )

    if result["triggered"]:
        result["level"] = "severe"
        result["block_open"] = True
        if dev10 >= th["up_10d"]:
            result["reasons"].append(
                f"10日偏离值 {dev10:.1%} >= {th['up_10d']:.0%}，严重异动，停牌核查风险"
            )
        if dev30 >= th["up_30d"]:
            result["reasons"].append(
                f"30日偏离值 {dev30:.1%} >= {th['up_30d']:.0%}，严重异动，停牌核查风险"
            )
        if dev10 <= th["down_10d"]:
            result["reasons"].append(
                f"10日偏离值 {dev10:.1%} <= {th['down_10d']:.0%}，严重异常下跌"
            )
        if dev30 <= th["down_30d"]:
            result["reasons"].append(
                f"30日偏离值 {dev30:.1%} <= {th['down_30d']:.0%}，严重异常下跌"
            )
        if abn is not None and abn["severe_up"]:
            result["reasons"].append(
                f"连续 {abn['lookback']} 个交易日内出现 {abn['up_count']} 次同向异常波动"
                f"（3日偏离 ≥ {abn['threshold']:.0%}），构成严重异常波动 → 重点监控"
            )
        if abn is not None and abn["severe_down"]:
            result["reasons"].append(
                f"连续 {abn['lookback']} 个交易日内出现 {abn['down_count']} 次同向异常下跌"
                f"（3日偏离 ≤ -{abn['threshold']:.0%}），构成严重异常波动 → 重点监控"
            )
    elif result["deviation_level"] in LEVEL_BLOCK:
        result["level"] = "warning"
        result["block_open"] = True
        result["reasons"].append(
            f"偏离值进入 {result['deviation_level']} 预警区"
            f"（10日 {dev10:.1%} / 30日 {dev30:.1%}），禁止开仓"
        )
    elif result["deviation_level"] == "YELLOW":
        result["level"] = "watch"
        result["reasons"].append(
            f"偏离值进入 YELLOW 预警区（10日 {dev10:.1%} / 30日 {dev30:.1%}），仓位减半"
        )
    else:
        result["level"] = "normal"

    if result["info_abnormal_3d"]:
        result["reasons"].append(
            f"3日偏离值 {dev3:.1%} >= {result['abnormal_3d_threshold']:.0%}（异常波动，仅提示）"
        )
    tv = turnover_abnormal(stock_daily)
    if tv is not None:
        result["turnover_abnormal"] = tv
        if tv["triggered"]:
            result["reasons"].append(
                f"换手率异常：3日均换手/前5日均换手 = {tv['ratio']:.1f} 倍 "
                f"(≥{tv['ratio_threshold']:.0f})，3日累计换手 {tv['cum']:.1%} (≥{tv['cum_threshold']:.0%})"
                "（异常波动，见上交所 5.4.2(二)/深交所 5.4.3(二)）"
            )
    return result



def evaluate_risk(
    stock_code: str,
    stock_daily: pd.DataFrame,
    index_daily: pd.DataFrame,
    stock_name: str = "",
    restricted_release: Optional[pd.DataFrame] = None,
    hold_management: Optional[pd.DataFrame] = None,
    st_codes: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """综合排雷：ST + 严重异动 + 解禁 + 减持。

    `st_codes`：风险警示股代码集合（6 位或带后缀均可）。
        · 不传（None）→ 自动读 `data/cache/all_a_names.json`（`name_cache.st_codes()`，
          **零请求**、按 mtime 缓存）；
        · 传 `set()` → 显式关闭名单兜底，只用名称判断（便于单测/离线场景）；
        · 传集合 → 用调用方给的名单（可来自盘中池的 `is_st` 字段）。
    ST 判据：**名称命中 或 名单命中** → 否决开仓；返回值 `st_by` 说明命中来源
    （`name` / `list` / `None`），便于报告区分「数据源自己标的 ST」与「本地名单兜底」。
    """
    reasons: List[str] = []
    passed = True

    st_list = set(_load_st_codes()) if st_codes is None else {
        normalize_code(c) for c in st_codes if c}
    code6 = normalize_code(stock_code)
    st_by_name = is_st(stock_name)
    st_by_list = bool(code6) and code6 in st_list
    st_by = "name" if st_by_name else ("list" if st_by_list else None)
    if st_by:
        passed = False
        reasons.append("%s: ST/退市风险（%s命中）"
                       % (stock_name or code6, "名称" if st_by_name else "ST名单"))

    dev = check_severe_deviation(stock_code, stock_daily, index_daily, stock_name=stock_name)
    reasons.extend(dev["reasons"])  # severe/warning/watch/info 的说明都保留
    if dev["level"] == "severe" or dev.get("block_open"):
        passed = False


    # 解禁：未来 30 日内有大额解禁
    if restricted_release is not None and not restricted_release.empty:
        try:
            df = restricted_release.copy()
            date_col = next((c for c in df.columns if "解禁" in str(c) or "日期" in str(c)), None)
            if date_col:
                df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
                soon = df[df[date_col].between(pd.Timestamp.now(), pd.Timestamp.now() + pd.Timedelta(days=30))]
                if not soon.empty:
                    reasons.append(f"未来30日内有 {len(soon)} 笔解禁")
        except Exception as e:  # noqa: BLE001
            logger.debug("解禁检查异常: %s", e)

    # 减持：近 30 日有减持
    if hold_management is not None and not hold_management.empty:
        try:
            df = hold_management.copy()
            if "变动方向" in df.columns:
                reduce = df[df["变动方向"].astype(str).str.contains("减持", na=False)]
                if not reduce.empty:
                    reasons.append(f"近期有 {len(reduce)} 笔减持记录")
        except Exception as e:  # noqa: BLE001
            logger.debug("减持检查异常: %s", e)

    return {
        "passed": passed,
        "reasons": reasons,
        "st_by": st_by,
        "deviation": dev,
        "board": dev["board"],
        "benchmark": dev["benchmark"],
    }
