"""C6 地位与辨识度：龙头 / 中军 / 跟风（谁拿到溢价）。

[为什么这层只能"半量化"]
    ✅ 可算：**连板数**（从日线自算）、当日涨幅、成交额（用于排序强弱）
    ❌ 不可算：**首次封板时间、封单金额、封成比、题材正宗度**
       （`stock_zt_pool_em` 只有**最近 30 个交易日**，无法回测；见 I5 专项 §5）
    -> 所以本模块给的是"**用日线可算的地位代理**"，并在文档里标明
       "封单/首封时间"必须人工看盘。

[三档定义（同日横截面排名）]
    leader 龙头：连板数最高，且（并列时）当日成交额最大
    mid    中军：连板数 >=2 但非最高，或首板里成交额前 20%
    follow 跟风：首板且成交额不在前列
    none   未涨停

[核心命题（docs C6）]
    溢价**归属于龙头**：同日涨停股里，连板数越高、地位越强的那只，
    次日/次三日收益应显著更高（"强者恒强"在**涨停梯队内部**成立）。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG
from src.data.cleaner import standardize_daily
from src.utils import get_board, get_limit_pct

logger = logging.getLogger(__name__)

LEVELS = ("leader", "mid", "follow", "none")

LEVEL_TEXT: Dict[str, str] = {
    "leader": "龙头（连板最高/成交额最大）：溢价归属，可接力、可隔夜",
    "mid": "中军（2 板以上或首板前列）：可跟，但**只做补涨不追高**",
    "follow": "跟风（首板且不靠前）：**只做一日游，不留隔夜**",
    "none": "未涨停：按情绪与板块执行",
}

PLAYBOOK: Dict[str, Dict[str, Any]] = {
    "leader": {"max_hold_days": 5, "overnight": True, "relay": True},
    "mid": {"max_hold_days": 3, "overnight": True, "relay": True},
    "follow": {"max_hold_days": 1, "overnight": False, "relay": False},
    "none": {"max_hold_days": 3, "overnight": True, "relay": True},
}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("status") or {}))


def board_count_series(df: pd.DataFrame, code: str,
                       config: Optional[Mapping[str, Any]] = None) -> pd.Series:
    """逐日**连板数**（连续涨停的天数；当日未涨停则为 0）。

    涨停阈值按板块（主板 10% / 创业板·科创板 20% / 北交所 30%），容差 0.5%。
    """
    d = standardize_daily(df)
    if d.empty or "pct_chg" not in d.columns:
        return pd.Series(dtype=float)
    pct = pd.to_numeric(d["pct_chg"], errors="coerce")
    thr = get_limit_pct(code) * 100.0 - 0.5
    is_zt = (pct >= thr).to_numpy()
    out = np.zeros(len(is_zt), dtype=float)
    run = 0.0
    for i, v in enumerate(is_zt):
        run = run + 1.0 if v else 0.0
        out[i] = run
    return pd.Series(out, index=pd.DatetimeIndex(pd.to_datetime(d["date"])))


def status_rank(day: pd.DataFrame, config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """**同一天横截面**给涨停股定地位。

    day 需要列：`code` / `board`（连板数）/ `amount`（成交额，可缺省）。
    返回新增 `status` 列（leader/mid/follow/none）与 `overheated` 标记。

    ⚠️ **实测修正（见 docs §10.3）**：原先用"首板里成交额前 20% = 中军"，
    但实测**这部分反而更差**（前 20% +0.72% vs 其余 +2.07%，差 −1.35%，t=−2.49）
    → 改为：**中军只按连板数（≥2）认定**；首板里成交额过大的标 `overheated`，
    按"跟风"处理（一日游、不隔夜）。
    """
    if day is None or day.empty or "board" not in day.columns:
        return pd.DataFrame()
    d = day.copy()
    d["board"] = pd.to_numeric(d["board"], errors="coerce").fillna(0.0)
    d["amount"] = (pd.to_numeric(d.get("amount"), errors="coerce")
                   if "amount" in d.columns else np.nan)
    zt = d[d["board"] > 0]
    d["status"] = "none"
    d["overheated"] = False
    if zt.empty:
        return d
    max_board = float(zt["board"].max())
    # 首板内部成交额前 20%：实测更差 -> 标 overheated
    first = zt[zt["board"] <= 1]
    hot_thr = (first["amount"].quantile(0.8)
               if len(first) >= 5 and first["amount"].notna().any() else np.nan)
    for idx, r in zt.iterrows():
        if r["board"] >= max_board:
            d.at[idx, "status"] = "leader"
        elif r["board"] >= 2:
            d.at[idx, "status"] = "mid"
        else:
            d.at[idx, "status"] = "follow"
            if pd.notna(hot_thr) and pd.notna(r["amount"]) and r["amount"] >= hot_thr:
                d.at[idx, "overheated"] = True
    return d


def status_playbook(status: str,
                    config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """地位 → 动作（**不改总仓位**）。"""
    s = (status or "none").lower()
    if s not in PLAYBOOK:
        s = "none"
    return {"status": s, "cap_mult": 1.0, "text": LEVEL_TEXT[s], **PLAYBOOK[s]}


def format_status_line(status: str) -> str:
    if not status:
        return "C6: 数据缺失"
    p = status_playbook(status)
    return (f"C6: {p['status']}（{p['text']}）｜ 最长持 {p['max_hold_days']} 日"
            f" ｜ 隔夜 {p['overnight']} ｜ 接力 {p['relay']}")


# ---------------------------------------------------------------------------
# 首板质量分档（C5 × C6）：把"首板"拆成 低位 / 中位 / 高位·反包
#   为什么需要：同样叫"首板"，位置 100% + 20 日涨 60% + 近期涨停 5 次的票，
#   与位置 20% 的冷启动首板，**次日溢价与容错完全不同**（C5 是反转、C6 是地位）。
#   实测案例见 docs 复盘 2026-11-23：97 只有日线的涨停股里 67 只（69%）是高位/反包。
# ---------------------------------------------------------------------------
FIRST_BOARD_LABELS = ("连板", "高位首板/反包", "中位首板", "低位首板", "首板(无数据)")

FIRST_BOARD_PLAYBOOK: Dict[str, Dict[str, Any]] = {
    "连板": {"max_hold_days": 3, "overnight": True, "relay": True,
             "note": "按 C6 龙头/中军规则另判；3 板以上禁隔夜（X7）"},
    "高位首板/反包": {"max_hold_days": 1, "overnight": False, "relay": False,
                      "note": "上方是获利盘，只做一日游、不留隔夜"},
    "中位首板": {"max_hold_days": 2, "overnight": True, "relay": False,
                 "note": "可持 1~2 日，不做接力"},
    "低位首板": {"max_hold_days": 3, "overnight": True, "relay": True,
                 "note": "冷启动首板，容错最高（但仍需 X1 情绪允许）"},
    "首板(无数据)": {"max_hold_days": 1, "overnight": False, "relay": False,
                     "note": "缺日线无法定位，按最保守处理"},
}


def first_board_features(df: pd.DataFrame, code: str,
                         index_df: Optional[pd.DataFrame] = None,
                         config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """从日线算首板分档所需的量：60 日位置、20 日涨幅、20 日涨停次数、历史最高连板；
    若给了 `index_df`（该板块的基准指数），再算 **10/30 日累计偏离值**（12.3.1 逐日累加）。

    ⚠️ `index_df` **必须是该股所属板块的 A 股综合指数**（12.3.2 硬约束）：
    沪深主板 000002/399107、创业板 399102、科创板 000688、北交所 899050。
    **取不到就传 None（dev 为 N/A）——禁止用其它指数替代。**
    """
    d = standardize_daily(df)
    if d.empty or len(d) < 25:
        return {}
    cl = pd.to_numeric(d["close"], errors="coerce").dropna()
    if cl.empty:
        return {}
    out: Dict[str, Any] = {"close": float(cl.iloc[-1])}
    out["pct20"] = float(cl.iloc[-1] / cl.iloc[-21] - 1) if len(cl) > 21 else None
    win = cl.tail(60)
    out["pos60"] = (float((cl.iloc[-1] - win.min()) / (win.max() - win.min()))
                    if win.max() > win.min() else None)
    pct = pd.to_numeric(d["pct_chg"], errors="coerce")
    thr = get_limit_pct(code) * 100.0 - 0.5
    hit = (pct >= thr).fillna(False)
    out["lu20"] = int(hit.tail(20).sum())
    run = best = 0
    for v in hit.tolist():
        run = run + 1 if v else 0
        best = max(best, run)
    out["hist_max_board"] = int(best)
    if index_df is not None and not getattr(index_df, "empty", True):
        try:
            from src.factors.risk_filter import (
                abnormal_3d_threshold,
                abnormal_counts,
                compute_window_deviation,
            )

            for w in (10, 30):
                r = compute_window_deviation(df, index_df, w)      # 默认 interval（交易所口径）
                out[f"dev{w}"] = None if r is None else r["deviation"]
            abn = abnormal_counts(df, index_df, threshold=abnormal_3d_threshold(code),
                                  board=get_board(code))
            if abn is not None:
                out["abn_up_10d"] = abn["up_count"]
                out["abn_down_10d"] = abn["down_count"]
                out["abn_severe"] = bool(abn["severe_up"] or abn["severe_down"])
        except Exception as e:  # noqa: BLE001
            logger.debug("首板偏离值计算失败: %s", e)
    return out


def first_board_grade(board: int,
                      pos60: Optional[float] = None,
                      pct20: Optional[float] = None,
                      limit_up_20d: int = 0,
                      hist_max_board: int = 0,
                      dev10: Optional[float] = None,
                      dev30: Optional[float] = None,
                      abn_up_10d: Optional[int] = None,
                      abn_severe: bool = False,
                      board_key: Optional[str] = None,
                      config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """首板分档（阈值在 `config: status.first_board`，[需回测校准]）。

    判据（任一成立即"高位首板/反包"）：
      · 60 日位置 ≥ `pos_high`（默认 80%）
      · 20 日涨幅 ≥ `pct20_hot`（默认 50%）
      · 20 日涨停 ≥ `lu20_hot`（默认 3 次）
      · 历史最高连板 ≥ `hist_board_hot`（默认 2 板）
      · **10/30 日累计偏离 ≥ 严重异动阈值的 `dev_warn_ratio`（默认 80%）**
        —— 这是强势股"秀肌肉"必然试探的红线（12.2/12.3.3）；
        达到 100% 即严重异动（X7 禁开仓，`block_open=True`）

    `board>=2` → 连板；缺 `pos60` 且偏离不热 → `首板(无数据)`（最保守）。
    """
    cfg = dict(_cfg(config).get("first_board") or {})
    pos_hi = float(cfg.get("pos_high", 0.80))
    pos_mid = float(cfg.get("pos_mid", 0.50))
    pct_hot = float(cfg.get("pct20_hot", 0.50))
    lu_hot = int(cfg.get("lu20_hot", 3))
    hist_hot = int(cfg.get("hist_board_hot", 2))
    dev_warn = float(cfg.get("dev_warn_ratio", 0.80))

    # ---- 偏离值红线（10/30 日累计，逐日累加口径）
    dev_ratio = None
    dev_level = None
    dev_hot = dev_red = False
    if dev10 is not None or dev30 is not None:
        try:
            from src.factors.risk_filter import classify_deviation_level, severe_thresholds

            th = severe_thresholds(board_key)
            r10 = (float(dev10) / th["up_10d"]) if (dev10 is not None and th["up_10d"]) else None
            r30 = (float(dev30) / th["up_30d"]) if (dev30 is not None and th["up_30d"]) else None
            cands = [x for x in (r10, r30) if x is not None]
            dev_ratio = max(cands) if cands else None
            dev_level = classify_deviation_level(dev10, dev30, board=board_key)
            dev_hot = dev_ratio is not None and dev_ratio >= dev_warn
            dev_red = dev_ratio is not None and dev_ratio >= 1.0
        except Exception as e:  # noqa: BLE001
            logger.debug("偏离值分档失败: %s", e)

    red = []
    if dev_ratio is not None:
        src = "10日" if (dev10 is not None) else "30日"
        red.append(f"{src}累计偏离达阈值 {dev_ratio:.0%}")
        if dev_level and dev_level != "GREEN":
            red.append(f"预警区 {dev_level}")
        if dev_red:
            red.append("已达严重异动阈值（X7 禁开仓）")
    if abn_severe:
        red.append(f"10 日内 {abn_up_10d} 次同向异常波动 → 严重异动/重点监控（X7 禁开仓）")
    elif abn_up_10d is not None and abn_up_10d >= 2:
        red.append(f"10 日内已 {abn_up_10d} 次同向异常波动（达官方次数即严重异动：主板 4 次 / 创业板·科创板 3 次）")
    dev_hot = dev_hot or bool(abn_severe)
    dev_red = dev_red or bool(abn_severe)

    b = int(board or 0)
    if b >= 2:
        label, reasons = "连板", [f"{b} 板"] + red
    elif pos60 is None and not dev_hot:
        label, reasons = "首板(无数据)", ["缺日线，无法定位"] + red
    else:
        hot = []
        if pos60 is not None:
            if pos60 >= pos_hi:
                hot.append(f"60 日位置 {pos60:.0%} ≥ {pos_hi:.0%}")
            if pct20 is not None and pct20 >= pct_hot:
                hot.append(f"20 日涨幅 {pct20:+.0%} ≥ {pct_hot:.0%}")
            if limit_up_20d >= lu_hot:
                hot.append(f"20 日涨停 {limit_up_20d} 次 ≥ {lu_hot}")
            if hist_max_board >= hist_hot:
                hot.append(f"历史最高 {hist_max_board} 板 ≥ {hist_hot}")
        if dev_hot or hot:
            label, reasons = "高位首板/反包", hot + red
        elif pos60 is not None and pos60 >= pos_mid:
            label, reasons = "中位首板", [f"60 日位置 {pos60:.0%}"] + red
        else:
            label, reasons = "低位首板", [f"60 日位置 {pos60:.0%}"] + red

    play = dict(FIRST_BOARD_PLAYBOOK[label])
    if dev_hot:
        play["overnight"] = False
        play["note"] = play["note"] + "；触及偏离红线，禁隔夜"
    if dev_red:
        play["max_hold_days"] = 0
        play["note"] = play["note"] + "；严重异动：禁开仓"
    return {"label": label, "board": b, "pos60": pos60, "pct20": pct20,
            "limit_up_20d": int(limit_up_20d), "hist_max_board": int(hist_max_board),
            "dev10": dev10, "dev30": dev30, "dev_ratio": dev_ratio, "dev_level": dev_level,
            "abn_up_10d": abn_up_10d, "abn_severe": bool(abn_severe),
            "dev_hot": bool(dev_hot), "block_open": bool(dev_red),
            "reasons": reasons, "cap_mult": 1.0, **play}



def format_first_board_line(res: Mapping[str, Any]) -> str:
    if not res:
        return "C6 首板: 数据缺失"
    dev = ""
    if res.get("dev_ratio") is not None:
        dev = f"｜偏离 {res['dev_ratio']:.0%} 阈值（{res.get('dev_level')}）"
    if res.get("abn_severe"):
        dev += f"｜10 日内 {res.get('abn_up_10d')} 次同向异常波动（严重异动）"
    elif res.get("abn_up_10d") is not None:
        dev += f"｜10 日内 {res.get('abn_up_10d')} 次同向异常波动"
    return (f"C6 首板: {res.get('label')}｜{'；'.join(res.get('reasons') or [])}{dev}"
            f"｜最长持 {res.get('max_hold_days')} 日｜隔夜 {res.get('overnight')}")

