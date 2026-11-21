"""M1 全球流动性与风险偏好：数据契约 + 合成分 + 三档开关 + 仓位乘数。

数据可用性（2026-11-20 实测，akshare）：
    ✅ bond_zh_us_rate()            -> 美国国债收益率10年/2年（数据中心，非 push2，稳定）
    ✅ currency_boc_sina("美元")     -> 人民币中间价/汇买价（Sina，稳定；单位：分，需 /100）
    ✅ index_option_*_qvix()        -> A 股期权隐含波动率 QVIX（50ETF/300ETF/1000，稳定）
    ⚠️ forex_hist_em / index_global_*（东财 push2）经常限流 -> 仅作可选，失败自动跳过
    ⚠️ 美元指数 DXY / 美股 VIX 免费源不可靠 -> 用 data/macro/manual.csv 手工填（Tier B）

核心口径（全部可量化）：
    dxy_chg_20d   美元指数 20 日变化（小数，正=美元升值）
    us10y_bp_20d  美债 10 年期 20 日变化（bp）
    cny_chg_20d   人民币中间价 20 日变化（小数，正=人民币贬值）
    qvix_level    50ETF 期权隐含波动率（水平，0~100）
    qvix_chg_5d   5 日变化（跳升 = 恐慌加速）
    -> score 0~100（越高越 risk-on）-> regime（4 档）-> cap_mult（仓位乘数）

注意：M1 不进短线 score（见 docs 1.6.3 权重组：短线 M=0），
      它只改两件事：**仓位上限 cap** 与 **允许的进场模式**。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import numpy as np
import pandas as pd

from src.config import CONFIG, PROJECT_ROOT

logger = logging.getLogger(__name__)

REGIMES = ("risk_on", "neutral", "caution", "risk_off")

REGIME_TEXT: Dict[str, str] = {
    "risk_on": "全球流动性宽松/风险偏好上行：可正常执行，题材弹性可放大",
    "neutral": "中性：按情绪与板块阶段执行，不做额外的宏观加减仓",
    "caution": "收紧预警（美元/美债/汇率走弱）：**仅作预警标签**——实测该档打板溢价不降反升，不缩减仓位、不限模式",
    "risk_off": "风险偏好崩塌：只做超跌与防御，禁止打板/接力，禁止隔夜重仓",
}

# 每档允许的进场模式（与 docs 9.5 的六种模式对应）
# 实测（2026-11-21）：只有 risk_off 档的止损证据充分（打板 T+1 期望 -3.50%，p=0.003）；
# caution 档与 risk_on 无显著差异（p=0.59），故 caution 不限制模式，只保留隔夜提示。
REGIME_MODES: Dict[str, Dict[str, bool]] = {
    "risk_on": {"打板": True, "半路": True, "低吸": True, "弱转强": True, "首板接力": True},
    "neutral": {"打板": True, "半路": True, "低吸": True, "弱转强": True, "首板接力": True},
    "caution": {"打板": True, "半路": True, "低吸": True, "弱转强": True, "首板接力": True},
    "risk_off": {"打板": False, "半路": False, "低吸": True, "弱转强": False, "首板接力": False},
}

MANUAL_CSV = PROJECT_ROOT / "data" / "macro" / "manual.csv"


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("macro") or {}))


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def _uniq(s: Optional[pd.Series]) -> Optional[pd.Series]:
    """按日期去重（保留最后一条）并排序——不同数据源会出现同日重复行。"""
    if s is None or s.empty:
        return s
    return s[~s.index.duplicated(keep="last")].sort_index()


def _clean_qvix(df: Optional[pd.DataFrame]) -> pd.Series:
    """QVIX 清洗：数值化、0 视为缺失、去掉尾部 NaN、按日期索引。"""
    if df is None or df.empty or "close" not in df.columns:
        return pd.Series(dtype=float)
    d = df.copy()
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d["close"] = _num(d["close"]).replace(0.0, np.nan)
    d = d.dropna(subset=["date", "close"]).sort_values("date")
    d = d.drop_duplicates(subset=["date"], keep="last")
    return d.set_index("date")["close"].astype(float)


def load_manual_panel(path: Optional[str | Path] = None) -> pd.DataFrame:
    """Tier B：手工/第三方维护的 DXY、VIX（列: date,dxy,vix）。缺失返回空表。"""
    p = Path(path) if path else MANUAL_CSV
    if not p.exists():
        return pd.DataFrame()
    try:
        d = pd.read_csv(p)
        d.columns = [str(c).strip().lower() for c in d.columns]
        if "date" not in d.columns:
            return pd.DataFrame()
        d["date"] = pd.to_datetime(d["date"], errors="coerce")
        for c in ("dxy", "vix"):
            if c in d.columns:
                d[c] = _num(d[c])
        return d.dropna(subset=["date"]).sort_values("date").set_index("date")
    except Exception as e:  # noqa: BLE001
        logger.warning("读取 %s 失败: %s", p, e)
        return pd.DataFrame()


def fetch_macro_panel(
    start_date: str = "20240101",
    end_date: Optional[str] = None,
    manual_path: Optional[str | Path] = None,
) -> pd.DataFrame:
    """Tier A 自动取数（每个接口独立 try，失败只降级不清空）。

    返回列：us10y, us2y, cny, qvix_50, qvix_300（+ 可选 dxy, vix）
    """
    import akshare as ak

    end = pd.to_datetime(end_date) if end_date else pd.Timestamp.today()
    parts: Dict[str, pd.Series] = {}

    try:
        b = ak.bond_zh_us_rate(start_date=start_date)
        b["日期"] = pd.to_datetime(b["日期"], errors="coerce")
        b = b.dropna(subset=["日期"]).set_index("日期").sort_index()
        if "美国国债收益率10年" in b.columns:
            parts["us10y"] = _uniq(_num(b["美国国债收益率10年"]).dropna())
        if "美国国债收益率2年" in b.columns:
            parts["us2y"] = _uniq(_num(b["美国国债收益率2年"]).dropna())
    except Exception as e:  # noqa: BLE001
        logger.warning("美债收益率获取失败: %s", e)

    try:
        c = ak.currency_boc_sina(
            symbol="美元",
            start_date=pd.Timestamp(start_date).strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
        )
        c["日期"] = pd.to_datetime(c["日期"], errors="coerce")
        c = c.dropna(subset=["日期"]).set_index("日期").sort_index()
        col = "央行中间价" if "央行中间价" in c.columns else "中行汇买价"
        parts["cny"] = _uniq((_num(c[col]) / 100.0).dropna())  # 分 -> 元
    except Exception as e:  # noqa: BLE001
        logger.warning("人民币中间价获取失败: %s", e)

    for key, fn in (("qvix_50", ak.index_option_50etf_qvix),
                    ("qvix_300", ak.index_option_300etf_qvix)):
        try:
            s = _clean_qvix(fn())
            if not s.empty:
                parts[key] = s
        except Exception as e:  # noqa: BLE001
            logger.warning("%s 获取失败: %s", key, e)

    if not parts:
        return pd.DataFrame()
    panel = pd.concat(parts, axis=1).sort_index()
    panel = panel[~panel.index.duplicated(keep="last")].sort_index()
    panel = panel.ffill(limit=5)  # 不同市场交易日历不一致，最多顺延 5 日
    manual = load_manual_panel(manual_path)
    if not manual.empty:
        panel = panel.join(manual, how="outer").sort_index()
        panel[["dxy", "vix"]] = panel[[c for c in ("dxy", "vix") if c in panel.columns]].ffill(limit=10)
    return panel


def _pct_change(s: Optional[pd.Series], n: int) -> Optional[float]:
    if s is None or len(s.dropna()) < n + 1:
        return None
    v = s.dropna()
    base = float(v.iloc[-n - 1])
    if not base:
        return None
    return float(v.iloc[-1] / base - 1.0)


def macro_features(panel: pd.DataFrame, config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """把行情面板压成 5 个可量化读数（缺列则对应值为 None）。"""
    c = _cfg(config)
    lb = int(c.get("lookback", 20))
    out: Dict[str, Any] = {"as_of": None, "lookback": lb,
                           "dxy_chg_20d": None, "us10y_bp_20d": None,
                           "cny_chg_20d": None, "qvix_level": None, "qvix_chg_5d": None}
    if panel is None or panel.empty:
        return out

    def _col(name: str) -> Optional[pd.Series]:
        if name not in panel.columns:
            return None
        s = _num(panel[name]).dropna()
        return s if not s.empty else None

    us10y = _col("us10y")
    cny = _col("cny")
    qvix = _col("qvix_50")
    if qvix is None:
        qvix = _col("qvix_300")

    out["dxy_chg_20d"] = _pct_change(_col("dxy"), lb)
    out["cny_chg_20d"] = _pct_change(cny, lb)
    if us10y is not None:
        lb_u = min(lb, len(us10y) - 1)
        if lb_u > 0:
            out["us10y_bp_20d"] = float((us10y.iloc[-1] - us10y.iloc[-lb_u - 1]) * 100.0)
    if qvix is not None:
        out["qvix_level"] = float(qvix.iloc[-1])
        if len(qvix) > 5:
            out["qvix_chg_5d"] = float(qvix.iloc[-1] - qvix.iloc[-6])

    stamps = [s.index[-1] for s in (us10y, cny, qvix) if s is not None]
    if stamps:
        out["as_of"] = str(max(stamps))[:10]
    return out


def _sub_dollar(chg: Optional[float], thr: float) -> Optional[float]:
    if chg is None:
        return None
    return 100.0 - 100.0 * float(np.clip(chg / thr, -1.0, 1.0))


def _sub_us10y(bp: Optional[float], thr: float) -> Optional[float]:
    if bp is None:
        return None
    return 100.0 - 100.0 * float(np.clip(bp / thr, -1.0, 1.0))


def _sub_qvix(level: Optional[float], high: float) -> Optional[float]:
    if level is None:
        return None
    if level <= high:
        return 100.0
    return 100.0 - 100.0 * float(np.clip((level - high) / high, 0.0, 1.0))


def _severity(chg: Optional[float], thr: float) -> int:
    """收紧程度记分：达到阈值 2 分，达到一半 1 分，宽松 0 分。"""
    if chg is None or thr <= 0:
        return 0
    if chg >= thr:
        return 2
    if chg >= thr / 2.0:
        return 1
    return 0


def _severity_qvix(level: Optional[float], high: float) -> int:
    if level is None or high <= 0:
        return 0
    if level >= high * 1.4:      # 35 当 high=25
        return 3
    if level >= high:
        return 2
    if level >= high * 0.85:
        return 1
    return 0


def macro_score(features: Dict[str, Any], config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """离散触发分定档（0~9，可审计）+ 连续分展示（0~100，50=中性）。

    记分规则（每个信号独立、可复算）：
        DXY   20 日升值 >= 阈值 → 2 分；>= 阈值/2 → 1 分
        美债10Y 20 日上行 >= 30bp → 2 分；>= 15bp → 1 分
        人民币 20 日贬值 >= 1.5% → 2 分；>= 0.75% → 1 分
        QVIX  >= 35 → 3 分；>= 25 → 2 分；>= 21.25 → 1 分
    定档：
        总分 >= 5 或任一"恐慌覆盖项" → risk_off
        总分 >= 3 → caution；>= 1 → neutral；= 0 → risk_on
        QVIX 5 日跳升 >= 5 → 不允许 risk_on（降为 neutral）
    """
    c = _cfg(config)
    dxy_thr = float(c.get("dxy_chg_strong", 0.02))
    bp_thr = float(c.get("us10y_bp_strong", 30.0))
    cny_thr = float(c.get("cny_dep_strong", 0.015))
    qvix_high = float(c.get("qvix_high", 25.0))
    qvix_panic = float(c.get("qvix_panic", 35.0))
    cny_panic = float(c.get("cny_dep_panic", 0.025))
    bp_panic = float(c.get("us10y_bp_panic", 50.0))
    qvix_jump = float(c.get("qvix_jump", 5.0))
    w = dict(c.get("weights") or {"dxy": 0.30, "us10y": 0.30, "cny": 0.20, "qvix": 0.20})

    dxy_chg = features.get("dxy_chg_20d")
    bp = features.get("us10y_bp_20d")
    cny_chg = features.get("cny_chg_20d")
    qv = features.get("qvix_level")
    qv_jump = features.get("qvix_chg_5d")

    pts = {
        "dxy": _severity(dxy_chg, dxy_thr),
        "us10y": _severity(bp, bp_thr),
        "cny": _severity(cny_chg, cny_thr),
        "qvix": _severity_qvix(qv, qvix_high),
    }
    total = int(sum(pts.values()))
    available = [k for k in ("dxy", "us10y", "cny", "qvix")
                 if {"dxy": dxy_chg, "us10y": bp, "cny": cny_chg, "qvix": qv}[k] is not None]

    # 连续分（只用于展示/排序）：50 = 中性，收紧信号拉低
    subs = {
        "dxy": None if dxy_chg is None else 50.0 - 50.0 * float(np.clip(dxy_chg / dxy_thr, -1, 1)),
        "us10y": None if bp is None else 50.0 - 50.0 * float(np.clip(bp / bp_thr, -1, 1)),
        "cny": None if cny_chg is None else 50.0 - 50.0 * float(np.clip(cny_chg / cny_thr, -1, 1)),
        "qvix": (None if qv is None else
                 (50.0 if qv <= qvix_high else 50.0 - 50.0 * float(np.clip((qv - qvix_high) / qvix_high, 0, 1)))),
    }
    have = {k: v for k, v in subs.items() if v is not None}
    weight_sum = sum(w.get(k, 0.0) for k in have)
    if not available or weight_sum <= 0:
        return {"score": None, "points": 0, "regime": "unknown", "cap_mult": 1.0,
                "reasons": ["M1 数据缺失"], "subs": subs, "overrides": [], "detail": pts}
    score = sum(w.get(k, 0.0) * v for k, v in have.items()) / weight_sum

    overrides: List[str] = []
    if qv is not None and qv >= qvix_panic:
        overrides.append(f"QVIX {qv:.1f} >= {qvix_panic:.0f}")
    if cny_chg is not None and cny_chg >= cny_panic:
        overrides.append(f"人民币 20 日贬值 {cny_chg:.1%} >= {cny_panic:.1%}")
    if bp is not None and bp >= bp_panic:
        overrides.append(f"美债10Y 20 日 +{bp:.0f}bp >= {bp_panic:.0f}bp")

    if overrides or total >= 5:
        regime = "risk_off"
    elif total >= 3:
        regime = "caution"
    elif total >= 1:
        regime = "neutral"
    else:
        regime = "risk_on"

    reasons: List[str] = []
    if overrides:
        reasons.extend(overrides)
    if qv_jump is not None and qv_jump >= qvix_jump and regime == "risk_on":
        regime = "neutral"
        reasons.append(f"QVIX 5 日跳升 {qv_jump:+.1f} >= {qvix_jump:.1f} → 不允许 risk_on")
    if dxy_chg is None:
        reasons.append("缺 DXY（用 data/macro/manual.csv 手工补，或用人民币作代理）")
    if qv is None:
        reasons.append("缺 QVIX（检查 index_option_50etf_qvix 是否取到数）")

    cap_map = dict(c.get("cap_mult") or {})
    cap_mult = float(cap_map.get(regime, {"risk_on": 1.0, "neutral": 1.0,
                                          "caution": 1.0, "risk_off": 0.2}.get(regime, 1.0)))
    return {"score": round(score, 1), "points": total, "regime": regime, "cap_mult": cap_mult,
            "reasons": reasons, "subs": subs, "overrides": overrides, "detail": pts}


def macro_snapshot(
    panel: Optional[pd.DataFrame] = None,
    config: Optional[Mapping[str, Any]] = None,
    manual_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """一步到位：取数（可选）→ 特征 → 打分 → 动作，返回给日报/交易闸门。"""
    if panel is None:
        try:
            panel = fetch_macro_panel(manual_path=manual_path)
        except Exception as e:  # noqa: BLE001
            logger.warning("M1 取数失败，降级为 unknown：%s", e)
            panel = pd.DataFrame()
    feats = macro_features(panel, config)
    scored = macro_score(feats, config)
    regime = scored.get("regime", "unknown")
    snap = {**feats, **scored, "text": REGIME_TEXT.get(regime, "数据不足：按情绪与板块执行"),
            "modes": REGIME_MODES.get(regime, REGIME_MODES["neutral"])}
    return snap


def apply_macro_cap(cap: float, snapshot: Optional[Mapping[str, Any]]) -> float:
    """把 M1 的仓位乘数作用到情绪 cap 上：cap_final = cap × cap_mult。"""
    mult = 1.0
    if snapshot:
        try:
            mult = float(snapshot.get("cap_mult", 1.0))
        except (TypeError, ValueError):
            mult = 1.0
    return max(0.0, float(cap) * mult)


def macro_playbook(regime: str) -> Dict[str, Any]:
    """每一笔交易要执行的规则（模式白名单 + 仓位乘数 + 一句话）。"""
    key = regime if regime in REGIMES else "neutral"
    c = _cfg()
    cap_map = dict(c.get("cap_mult") or {})
    return {
        "regime": key,
        "cap_mult": float(cap_map.get(key, {"risk_on": 1.0, "neutral": 1.0,
                                            "caution": 1.0, "risk_off": 0.2}.get(key, 1.0))),
        "modes": REGIME_MODES[key],
        "text": REGIME_TEXT[key],
        "overnight": {"risk_on": "允许隔夜",
                      "neutral": "允许隔夜",
                      "caution": "允许隔夜（实测无隔夜惩罚证据）",
                      "risk_off": "禁止隔夜（当日了结）"}.get(key, "按情绪规则"),
    }


def regime_stats(
    returns_by_date: pd.Series,
    regime_by_date: pd.Series,
    order: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """证伪检验：按 regime 分档统计日收益（若该层无用，各档均值应无差异）。

    returns_by_date: index=date, values=策略日收益
    regime_by_date : index=date, values=档位标签（M1/M2/M4…）
    order          : 期望的档位顺序（缺省用 M1 的四档）
    """
    if returns_by_date is None or returns_by_date.empty:
        return pd.DataFrame()
    df = pd.DataFrame({"ret": pd.to_numeric(returns_by_date, errors="coerce"),
                       "regime": regime_by_date}).dropna()
    if df.empty:
        return pd.DataFrame()
    g = df.groupby("regime")["ret"]
    out = pd.DataFrame({
        "n_days": g.size(),
        "mean_ret": g.mean().round(6),
        "win_rate": g.apply(lambda s: float((s > 0).mean())).round(4),
        "std": g.std().round(6),
    }).reset_index()
    order_map = {r: i for i, r in enumerate(order or REGIMES)}
    out["order"] = out["regime"].map(order_map).fillna(9)
    return out.sort_values("order").drop(columns=["order"]).reset_index(drop=True)


def format_macro_line(snapshot: Mapping[str, Any]) -> str:
    """日报用的一行摘要（含各分项，便于人工复核）。"""
    if not snapshot:
        return "M1: 数据缺失"
    def _f(v, pct=False):
        if v is None:
            return "n/a"
        return f"{v:.1%}" if pct else f"{v:.1f}"
    return (
        f"M1: {snapshot.get('regime')} (points {snapshot.get('points')}/9, "
        f"score {snapshot.get('score')}, cap×{snapshot.get('cap_mult')}) | "
        f"DXY20d {_f(snapshot.get('dxy_chg_20d'), True)} / "
        f"US10Y20d {_f(snapshot.get('us10y_bp_20d'))}bp / "
        f"CNY20d {_f(snapshot.get('cny_chg_20d'), True)} / "
        f"QVIX {_f(snapshot.get('qvix_level'))}"
    )


