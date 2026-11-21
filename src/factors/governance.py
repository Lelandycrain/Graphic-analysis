"""C4 治理与股东回报：质押 / 减持 / 回购 / 分红。

[本层的核心现实（2026-11-21 实测，必须先说清）]
    ✅ 市场级质押：`stock_gpzy_profile_em` → 649 行（2014-03 起），2.1s
       列：A股质押总比例 / 质押公司数量 / 质押笔数 / 质押总股数 / 质押总市值
    ❌ **个股质押比例**：`stock_gpzy_pledge_ratio_em(date=)` → `TypeError: 'NoneType'`
    ❌ **全市场增减持明细**：`stock_hold_management_detail_em` → **挂起 >75s**
    ❌ **全市场回购**：`stock_repurchase_em` → **挂起 >75s**
    -> 结论：**C4 的"事件层"（减持/回购公告）在本机拿不到可回测数据**，
       因此本层只交付两样东西：
         ① **市场级质押背景**（可实测，但对短线大概率无效，见 docs §10）
         ② **规则引擎**（减持/质押/回购的硬规则，参数来自常识与监管口径，**未经回测校准**）

[为什么仍然要做规则引擎]
    治理类风险是"**一票否决**"型：它不产生 alpha，但它能在一次减持公告里
    把一笔盈利单变成亏损单。**宁可少做，不可做错**。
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

GOV_LEVELS = ("clean", "watch", "block", "unknown")

GOV_TEXT: Dict[str, str] = {
    "clean": "无治理风险信号：按情绪与板块执行",
    "watch": "有治理关注项（高质押/小额减持）：**禁接力、不留隔夜**",
    "block": "有硬否决项（大额减持计划/极高质押/退市风险）：**不开仓**",
    "unknown": "治理数据缺失：保守处理（不因缺数据而加仓）",
}

# 阈值（[规则口径]，未经回测校准，已在 docs §11 标注）
PLEDGE_WATCH = 0.50      # 质押占总股本 >=50% 关注
PLEDGE_BLOCK = 0.70      # >=70% 硬否决（平仓风险）


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("governance") or {}))


def _cache_dir(config: Optional[Mapping[str, Any]] = None) -> Path:
    c = _cfg(config)
    p = Path(c.get("cache_dir", "data/cache/governance"))
    return p if p.is_absolute() else PROJECT_ROOT / p


def fetch_pledge_profile(refresh: bool = False,
                         config: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """**市场级**质押总量（`stock_gpzy_profile_em`），index=日期。

    个股级接口在本机坏掉（TypeError），只能用市场级做背景。
    """
    cdir = _cache_dir(config)
    cdir.mkdir(parents=True, exist_ok=True)
    p = cdir / "pledge_profile.pkl"
    if not refresh and p.exists():
        try:
            d = pd.read_pickle(p)
            if isinstance(d, pd.DataFrame) and not d.empty:
                return d
        except Exception as e:  # noqa: BLE001
            logger.debug("质押缓存读取失败: %s", e)

    import akshare as ak

    try:
        raw = ak.stock_gpzy_profile_em()
    except Exception as e:  # noqa: BLE001
        logger.warning("市场质押获取失败: %s", e)
        return pd.DataFrame()
    if raw is None or raw.empty or "交易日期" not in raw.columns:
        return pd.DataFrame()
    r = raw.copy()
    idx = pd.DatetimeIndex(pd.to_datetime(r["交易日期"], errors="coerce"))
    out = pd.DataFrame(index=idx)
    for k, src in (("pledge_ratio", "A股质押总比例"), ("n_company", "质押公司数量"),
                   ("n_deal", "质押笔数"), ("mv", "质押总市值")):
        if src in r.columns:
            out[k] = pd.to_numeric(r[src], errors="coerce").to_numpy()
    out = out[~out.index.isna()].sort_index()
    out = out[~out.index.duplicated(keep="last")]
    try:
        out.to_pickle(p)
    except Exception as e:  # noqa: BLE001
        logger.debug("质押缓存写入失败: %s", e)
    return out


def pledge_market_level(profile: pd.DataFrame, window: int = 250,
                        config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """市场级质押比例的分位 → 三档（**背景变量，不改仓位**）。"""
    if profile is None or profile.empty or "pledge_ratio" not in profile.columns:
        return {"level": "unknown", "ratio": None, "pct": None, "cap_mult": 1.0}
    s = pd.to_numeric(profile["pledge_ratio"], errors="coerce").dropna()
    if s.empty:
        return {"level": "unknown", "ratio": None, "pct": None, "cap_mult": 1.0}
    pct = rolling_percentile(s, window)
    last = float(s.iloc[-1])
    p = pct.iloc[-1] if len(pct) else np.nan
    lv = "unknown" if pd.isna(p) else ("high" if p >= 0.8 else "low" if p <= 0.2 else "mid")
    return {"level": lv, "ratio": round(last, 2),
            "pct": (None if pd.isna(p) else round(float(p), 4)),
            "as_of": str(s.index[-1])[:10], "cap_mult": 1.0}


def governance_gate(reduction_flag: bool = False,
                    reduction_ratio: Optional[float] = None,
                    pledge_ratio: Optional[float] = None,
                    buyback_flag: bool = False,
                    delisting_risk: bool = False,
                    config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """治理硬规则引擎（**输入靠人工从公告读**，输出否决/降级）。

    参数都是"是否/多少"，因为**接口拿不到公告明细**（见模块头）。
    `reduction_ratio`：拟减持占总股本比例（如 0.03 = 3%）。
    """
    c = _cfg(config)
    watch_p = float(c.get("pledge_watch", PLEDGE_WATCH))
    block_p = float(c.get("pledge_block", PLEDGE_BLOCK))
    big_cut = float(c.get("reduction_big", 0.02))     # ≥2% 视为大额减持

    reasons = []
    level = "clean"
    block_open = False

    if delisting_risk:
        level = "block"
        block_open = True
        reasons.append("退市/ST 风险：不开仓")

    if reduction_flag:
        if reduction_ratio is not None and reduction_ratio >= big_cut:
            level = "block"
            block_open = True
            reasons.append(f"减持计划 {reduction_ratio:.1%} ≥ {big_cut:.0%}：一票否决")
        else:
            level = "watch" if level == "clean" else level
            reasons.append("存在减持计划：禁接力、不留隔夜")
    elif reduction_ratio is not None and reduction_ratio >= big_cut:
        level = "block"
        block_open = True
        reasons.append(f"已披露减持比例 {reduction_ratio:.1%}：一票否决")

    if pledge_ratio is not None:
        if pledge_ratio >= block_p:
            level = "block"
            block_open = True
            reasons.append(f"质押比例 {pledge_ratio:.0%} ≥ {block_p:.0%}：平仓风险，不开仓")
        elif pledge_ratio >= watch_p and level == "clean":
            level = "watch"
            reasons.append(f"质押比例 {pledge_ratio:.0%} ≥ {watch_p:.0%}：禁隔夜")

    if buyback_flag and level == "clean":
        reasons.append("有回购（正向提示，不改变仓位）")

    if level == "clean" and not reasons:
        reasons.append("无治理风险信号")

    return {"level": level, "block_open": block_open,
            "block_overnight": level in ("watch", "block"),
            "block_relay": level in ("watch", "block"),
            "cap_mult": 1.0, "text": GOV_TEXT[level], "reasons": reasons}


def format_governance_line(res: Mapping[str, Any]) -> str:
    if not res:
        return "C4: 数据缺失"
    head = f"C4: {res.get('level')}"
    if res.get("block_open"):
        head += "（**否决开仓**）"
    rs = res.get("reasons") or []
    return head + ("｜" + "；".join(rs) if rs else "")
