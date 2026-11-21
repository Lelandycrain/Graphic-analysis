"""C3 个股估值与安全边际：自身历史分位（PE/PB/PEG）。

[与 I3 的去重（关键）]
    I3 = **市场级**估值（全 A 的 PE/PB 分位）→ 实测对 1/3/6 月收益**全部不显著**（p>0.55）
    C3 = **个股级**估值（该股票**自身**历史分位）→ 机制不同：
        市场级分位反映"整体风险偏好/水位"，个股级分位反映"这一只相对自己的贵贱"（均值回归）
    两者必须分开测，不能把"全 A 便宜"当成"这只票便宜"。

[数据现实（2026-11-21 实测）]
    ✅ `stock_value_em(symbol)` → **日频 2018-01-02 起，2155 行 × 13 列，0.8s**
       列：`PE(TTM)` / `PE(静)` / `市净率` / **`PEG值`** / `市现率` / `市销率` / 总市值 / 收盘价
    ❌ `stock_a_indicator_lg`（乐咕）在本机 akshare 版本**不存在**
    ❌ `stock_zh_valuation_baidu`（百度）**会挂起**（>40s 无返回）
    ✅ AH 溢价：`stock_zh_ah_spot`（仅当前快照，无历史 -> 不做回测）

[五档定义（与 I3 同一套阈值，便于对照）]
    <10% 极低 / <30% 低 / 30~70% 中 / <90% 高 / >=90% 极高
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG, PROJECT_ROOT
from src.factors.valuation import rolling_percentile

logger = logging.getLogger(__name__)

LEVELS = ("very_cheap", "cheap", "mid", "expensive", "very_expensive", "unknown")

LEVEL_TEXT: Dict[str, str] = {
    "very_cheap": "极低分位（<10%）：有承接盘，左尾最短（可放宽隔夜）",
    "cheap": "低分位（10%~30%）：安全边际较好",
    "mid": "中分位（30%~70%）：估值无信息，按情绪执行",
    "expensive": "高分位（70%~90%）：无承接，杀估值时无量下跌",
    "very_expensive": "极高分位（≥90%）：**禁追高、禁隔夜**",
    "unknown": "数据不足：按情绪执行",
}

PLAYBOOK: Dict[str, Dict[str, Any]] = {
    "very_cheap": {"max_hold_days": 10, "overnight": True, "chase": True,
                   "actions": ["可放宽持有期", "回调敢买"]},
    "cheap": {"max_hold_days": 5, "overnight": True, "chase": True,
              "actions": ["正常参与"]},
    "mid": {"max_hold_days": 5, "overnight": True, "chase": True,
            "actions": ["估值无信息"]},
    "expensive": {"max_hold_days": 3, "overnight": False, "chase": False,
                  "actions": ["减少隔夜", "不追高"]},
    "very_expensive": {"max_hold_days": 2, "overnight": False, "chase": False,
                       "actions": ["禁止追高", "禁止隔夜", "优先了结"]},
    "unknown": {"max_hold_days": 3, "overnight": False, "chase": False,
                "actions": ["保守处理"]},
}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("stock_valuation") or {}))


def _cache_dir(config: Optional[Mapping[str, Any]] = None) -> Path:
    c = _cfg(config)
    p = Path(c.get("cache_dir", "data/cache/valuation"))
    return p if p.is_absolute() else PROJECT_ROOT / p


def fetch_stock_valuation(symbol: str, refresh: bool = False,
                          config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """个股估值日序列（东财 `stock_value_em`），按股票缓存。

    返回 index=日期，列：`pe_ttm` / `pe_static` / `pb` / `peg` / `mv`(总市值) / `close`。
    """
    cdir = _cache_dir(config)
    cdir.mkdir(parents=True, exist_ok=True)
    p = cdir / f"{symbol}.pkl"
    if not refresh and p.exists():
        try:
            d = pd.read_pickle(p)
            if isinstance(d, pd.DataFrame) and not d.empty:
                return d
        except Exception as e:  # noqa: BLE001
            logger.debug("估值缓存读取失败 %s: %s", p, e)

    import akshare as ak

    try:
        raw = ak.stock_value_em(symbol=symbol)
    except Exception as e:  # noqa: BLE001
        logger.warning("个股估值获取失败 %s: %s", symbol, e)
        return pd.DataFrame()
    if raw is None or raw.empty or "数据日期" not in raw.columns:
        return pd.DataFrame()

    r = raw.copy()
    idx = pd.DatetimeIndex(pd.to_datetime(r["数据日期"], errors="coerce"))
    mapping = {"pe_ttm": "PE(TTM)", "pe_static": "PE(静)", "pb": "市净率",
               "peg": "PEG值", "mv": "总市值", "close": "当日收盘价"}
    out = pd.DataFrame(index=idx)
    for k, src in mapping.items():
        if src in r.columns:
            out[k] = pd.to_numeric(r[src], errors="coerce").to_numpy()
    out = out[~out.index.isna()].sort_index()
    out = out[~out.index.duplicated(keep="last")]
    if out.empty:
        return out
    try:
        out.to_pickle(p)
    except Exception as e:  # noqa: BLE001
        logger.debug("估值缓存写入失败 %s: %s", p, e)
    return out


def valuation_percentile(df: pd.DataFrame, window: int = 750) -> pd.DataFrame:
    """加上 PE/PB 的**滚动历史分位**（750 交易日 ≈ 3 年，只用过去数据）。

    PE ≤ 0（亏损）时估值分位没有意义 -> 该点置空。
    **用 `rolling().rank(pct=True)`**（C 实现）：在 2155 行 × 20 只的规模下，
    自写的 `rolling_percentile` 是 Python 循环，会把整条流程拖到 >60s。
    """
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    for col in ("pe_ttm", "pb"):
        if col in out.columns:
            s = pd.to_numeric(out[col], errors="coerce")
            s = s.where(s > 0)
            out[f"{col}_pct"] = s.rolling(window, min_periods=max(60, window // 5)) \
                .rank(pct=True, method="average")
    return out


def safety_level(pe_pct: Optional[float], pb_pct: Optional[float] = None,
                 peg: Optional[float] = None,
                 config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """安全边际五档：以 **PE 分位为主**，PB 分位交叉验证，PEG 仅做提示。

    **`cap_mult` 恒 1.0**：估值只决定"敢不敢隔夜/追不追高"，不改总仓位。
    """
    c = _cfg(config)
    lo = float(c.get("very_cheap", 0.10))
    cheap = float(c.get("cheap", 0.30))
    high = float(c.get("high", 0.70))
    very_high = float(c.get("very_high", 0.90))

    if pe_pct is None or (isinstance(pe_pct, float) and np.isnan(pe_pct)):
        return {"level": "unknown", "pe_pct": None, "pb_pct": pb_pct, "peg": peg,
                "cap_mult": 1.0, "text": LEVEL_TEXT["unknown"], **PLAYBOOK["unknown"]}

    v = float(pe_pct)
    lv = ("very_cheap" if v < lo else "cheap" if v < cheap else
          "mid" if v < high else "expensive" if v < very_high else "very_expensive")
    hints = []
    if pb_pct is not None and not (isinstance(pb_pct, float) and np.isnan(pb_pct)):
        # PB 与 PE 分位背离 -> 提示"利润下滑造成的便宜"
        if abs(float(pb_pct) - v) > 0.4:
            hints.append(f"PB 分位 {pb_pct:.0%} 与 PE 分位 {v:.0%} 背离（可能利润波动大）")
    if peg is not None and not (isinstance(peg, float) and np.isnan(peg)):
        if 0 < float(peg) <= 1.0:
            hints.append(f"PEG {float(peg):.2f}（≤1，成长相对便宜）")
        elif float(peg) < 0:
            hints.append("PEG 为负（增速为负，PEG 无意义）")
    return {"level": lv, "pe_pct": round(v, 4),
            "pb_pct": (None if pb_pct is None else round(float(pb_pct), 4)),
            "peg": (None if peg is None else round(float(peg), 2)),
            "cap_mult": 1.0, "text": LEVEL_TEXT[lv], "hints": hints, **PLAYBOOK[lv]}


def stock_valuation_snapshot(symbol: str, window: int = 750,
                             config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """取数 + 分位 + 分档（失败返回 unknown，不抛异常）。"""
    try:
        raw = fetch_stock_valuation(symbol, config=config)
    except Exception as e:  # noqa: BLE001
        logger.warning("C3 取数失败 %s: %s", symbol, e)
        raw = pd.DataFrame()
    if raw is None or raw.empty:
        return {"symbol": symbol, **safety_level(None, config=config)}
    df = valuation_percentile(raw, window)
    last = df.iloc[-1]
    peg = last.get("peg")
    res = safety_level(
        None if pd.isna(last.get("pe_ttm_pct")) else float(last["pe_ttm_pct"]),
        None if pd.isna(last.get("pb_pct")) else float(last["pb_pct"]),
        None if peg is None or pd.isna(peg) else float(peg),
        config=config)
    return {"symbol": symbol, "as_of": str(df.index[-1])[:10],
            "pe_ttm": (None if pd.isna(last.get("pe_ttm")) else round(float(last["pe_ttm"]), 2)),
            "pb": (None if pd.isna(last.get("pb")) else round(float(last["pb"]), 2)),
            **res}


def format_stock_valuation_line(res: Mapping[str, Any]) -> str:
    if not res:
        return "C3: 数据缺失"

    def p(v):
        return "n/a" if v is None else f"{v:.0%}"

    def f2(v):
        return "n/a" if v is None else f"{v:.2f}"

    sym = res.get("symbol", "")
    if res.get("level") == "unknown":
        return f"C3[{sym}]: unknown（无估值数据）"
    return (f"C3[{sym}]: {res.get('level')}（PE {f2(res.get('pe_ttm'))} "
            f"分位 {p(res.get('pe_pct'))} / PB {f2(res.get('pb'))} "
            f"分位 {p(res.get('pb_pct'))} / PEG {f2(res.get('peg'))}）")
