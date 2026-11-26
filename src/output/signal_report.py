"""每日信号报告：市场情绪 + 龙头梯队 + 强势候选 + 操作建议。"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional

import pandas as pd

from src.config import CONFIG, DEVIATION_BENCHMARK
from src.factors.calendar_m5 import format_calendar_line
from src.factors.credit import format_credit_line
from src.factors.cycle_econ import format_econ_line
from src.factors.industry_cycle import format_industry_line
from src.factors.trend_stage import format_trend_line
from src.factors.leader import rank_leaders
from src.factors.macro import format_macro_line, macro_snapshot
from src.factors.sentiment import format_turn_line, get_market_sentiment, turn_signal
from src.factors.strong_score import (
    format_score_line,
    hot_rank_map,
    inflow_5d_from_df,
    score_from_daily,
    seal_ratio_from_row,
)
from src.factors.technical import add_indicators
from src.strategy import emotion_cycle as ec
from src.strategy.pattern import classify_pattern
from src.strategy.sector_stage import sector_stage_table
from src.strategy.stock_selection import select_candidates
from src.utils import get_board

logger = logging.getLogger(__name__)


class DailySignalGenerator:
    def __init__(self, fetcher, config: Optional[Dict] = None):
        self.fetcher = fetcher
        self.config = config or CONFIG

    def generate(self, date_str: str, universe: Optional[List[str]] = None,
                 top_n: int = 20, max_universe: int = 40) -> Dict[str, object]:
        """生成某一交易日的信号报告。"""
        sentiment = get_market_sentiment(self.fetcher, date_str, self.config)
        cycle = sentiment.get("cycle", "ice")

        zt = self.fetcher.get_limit_up_pool(date_str)
        leaders = rank_leaders(zt)

        # 候选池：优先用传入 universe，否则取涨停池（按龙头评分取前 max_universe）
        codes: List[str] = []
        if universe:
            codes = [str(c).zfill(6) for c in universe]
        elif leaders is not None and not leaders.empty:
            codes = leaders["code"].astype(str).str.zfill(6).tolist()
        elif zt is not None and not zt.empty and "代码" in zt.columns:
            codes = zt["代码"].astype(str).str.zfill(6).tolist()
        codes = codes[:max_universe]

        # 按板块分别取基准指数（约 150 自然日窗口，满足 10/30 日偏离值）
        end_ts = pd.to_datetime(date_str, format="%Y%m%d", errors="coerce")
        start_str = (end_ts - pd.Timedelta(days=150)).strftime("%Y%m%d")
        index_map: Dict[str, pd.DataFrame] = {}
        for board, idx_code in DEVIATION_BENCHMARK.items():
            df = self.fetcher.get_index_daily(f"{'sh' if idx_code in ('000002','000688') else ('bj' if idx_code=='899050' else 'sz')}{idx_code}",
                                             start_str, date_str)
            if df is not None and not df.empty:
                index_map[board] = df
        fallback_index = next(iter(index_map.values()), pd.DataFrame())

        daily_map: Dict[str, pd.DataFrame] = {}
        for code in codes:
            df = self.fetcher.get_stock_daily(code)
            if df is not None and not df.empty:
                daily_map[code] = df

        candidates = pd.DataFrame()
        if daily_map:
            candidates = select_candidates(
                daily_map=daily_map,
                zt_pool_df=zt,
                index_daily=fallback_index,
                index_map=index_map,
                top_n=top_n,
                config=self.config,
            )

        # 大盘量价形态（P1~P8）：优先用沪市 A 股指数（000002）作大盘代理
        market_index = index_map.get("sh_main")
        if market_index is None or market_index.empty:
            market_index = fallback_index
        market_pattern = (
            classify_pattern(market_index)
            if market_index is not None and not market_index.empty
            else {}
        )

        # 板块阶段（PL1~PL5）：涨停池必填；有候选池日线时用真实日收益算涨幅与广度
        sector_stage = sector_stage_table(zt, daily_map=daily_map, config=self.config)

        # M2 货币信用 / M1 全球流动性 / E 层事件：同一份日报里合成（取更严一侧）
        from src.factors.credit import credit_snapshot
        from src.factors.events import event_snapshot, final_cap
        from src.factors.macro import fetch_macro_panel

        try:
            panel = fetch_macro_panel()
        except Exception:  # noqa: BLE001
            panel = pd.DataFrame()
        macro = macro_snapshot(panel=panel, config=self.config)
        idx_ret = None
        if market_index is not None and not market_index.empty and "close" in market_index:
            idx_ret = pd.to_numeric(market_index["close"], errors="coerce").pct_change()
        event = event_snapshot(panel=panel, index_ret=idx_ret, config=self.config)
        try:
            credit = credit_snapshot(config=self.config)
        except Exception as e:  # noqa: BLE001
            logger.warning("M2 取数失败: %s", e)
            credit = {}
        # M4：经济与盈利周期（只做风格提示，不改仓位/持有期）
        from src.factors.cycle_econ import econ_snapshot

        try:
            econ = econ_snapshot(config=self.config)
        except Exception as e:  # noqa: BLE001
            logger.warning("M4 取数失败: %s", e)
            econ = {}
        # M5：时间日历（只做 blackout/notice，不缩总仓位）
        from src.factors.calendar_m5 import calendar_snapshot

        try:
            calendar = calendar_snapshot(date=pd.to_datetime(date_str, errors="coerce"),
                                        config=self.config)
        except Exception as e:  # noqa: BLE001
            logger.warning("M5 取数失败: %s", e)
            calendar = {}
        # I1：产业景气（**只做归因提示，实测无预测力**）
        from src.factors.industry_cycle import industry_snapshot

        try:
            industry = industry_snapshot(config=self.config)
        except Exception as e:  # noqa: BLE001
            logger.warning("I1 取数失败: %s", e)
            industry = pd.DataFrame()
        # I2：产业趋势阶段（真渗透率只有新能源车；12 个月窗口）
        from src.factors.trend_stage import nev_stage

        try:
            trend = nev_stage(config=self.config)
        except Exception as e:  # noqa: BLE001
            logger.warning("I2 取数失败: %s", e)
            trend = {}
        # M3：制度硬约束（参数/否决）+ 政策事件（催化，不改仓位）
        from src.factors.policy import policy_snapshot
        from src.strategy.trading_rules import rule_summary

        policy = policy_snapshot(date=pd.to_datetime(date_str, errors="coerce"), config=self.config)
        rule_example = None
        if isinstance(candidates, pd.DataFrame) and not candidates.empty:
            try:
                rule_example = rule_summary(str(candidates.iloc[0]["code"]), config=self.config)
            except Exception as e:  # noqa: BLE001
                logger.debug("规则摘要失败: %s", e)

        mults = [m for m in (macro.get("cap_mult"), credit.get("cap_mult")) if m is not None]
        if isinstance(sector_stage, pd.DataFrame) and not sector_stage.empty:
            sector_stage = sector_stage.copy()
            sector_stage["cap_after_macro"] = sector_stage["cap"].apply(
                lambda c: round(final_cap(c, min(mults) if mults else None, event.get("level")), 4)
            )

        # 13.2 强势股评分（候选首票）+ 7.7 情绪拐点（需前两日情绪）
        strong_line, turn_line = "", ""
        if daily_map:
            code0 = None
            if isinstance(candidates, pd.DataFrame) and not candidates.empty and "code" in candidates.columns:
                code0 = str(candidates.iloc[0]["code"]).zfill(6)
            elif codes:
                code0 = codes[0]
            if code0:
                strong_line = self._strong_line(code0, zt, date_str)
        turn_line = self._turn_line(date_str)

        return {
            "date": date_str,
            "sentiment": sentiment,
            "cycle": cycle,
            "strong_line": strong_line,
            "turn_line": turn_line,
            "cycle_label": ec.label(cycle),
            "advice": ec.advice(cycle),
            "modes": ec.allowed_modes(cycle),
            "market_pattern": market_pattern,
            "sector_stage": sector_stage,
            "macro": macro,
            "event": event,
            "credit": credit,
            "econ": econ,
            "calendar": calendar,
            "industry": industry,
            "trend": trend,
            "policy": policy,
            "rule_example": rule_example,
            "leaders": leaders.head(20) if not leaders.empty else leaders,
            "candidates": candidates,
            "index_map_boards": list(index_map.keys()),
        }

    # ------------------------------------------------------------------
    # 13.2 评分 / 7.7 拐点（取数失败一律返回空串，不影响日报主体）
    # ------------------------------------------------------------------
    def _strong_line(self, code: str, zt, date_str: str) -> str:
        try:
            df = self.fetcher.get_stock_daily(code)
            if df is None or getattr(df, "empty", True):
                return ""
            seal = None
            if zt is not None and not getattr(zt, "empty", True) and "代码" in zt.columns:
                hit = zt[zt["代码"].astype(str).str.zfill(6) == str(code).zfill(6)]
                if not hit.empty:
                    seal = seal_ratio_from_row(hit.iloc[0])
            inflow, rank = None, None
            try:
                inflow = inflow_5d_from_df(self.fetcher.get_individual_fund_flow(code), asof=date_str)
            except Exception as e:  # noqa: BLE001
                logger.debug("A9 资金流失败: %s", e)
            try:
                rank = hot_rank_map(self.fetcher.get_hot_rank()).get(str(code).zfill(6))
            except Exception as e:  # noqa: BLE001
                logger.debug("A10 人气榜失败: %s", e)
            res = score_from_daily(df, code, seal_ratio=seal,
                                   main_net_inflow_5d=inflow,
                                   popularity_rank=rank, config=self.config)
            return f"{format_score_line(res)}｜{code}" if res else ""
        except Exception as e:  # noqa: BLE001
            logger.debug("13.2 评分失败: %s", e)
            return ""

    def _turn_line(self, date_str: str) -> str:
        try:
            dates = self._last_dates(self.fetcher.get_trade_dates(), date_str, 3)
            if len(dates) < 3:
                return ""
            m = [get_market_sentiment(self.fetcher, d, self.config) for d in dates]
            return format_turn_line(turn_signal(m[-1], m[-2], m[-3], self.config))
        except Exception as e:  # noqa: BLE001
            logger.debug("7.7 拐点失败: %s", e)
            return ""

    @staticmethod
    def _last_dates(dates, date_str: str, n: int) -> List[str]:
        """交易日历 → 截至 date_str 的最后 n 个交易日期（yyyyMMdd）。"""
        if dates is None or getattr(dates, "empty", True):
            return []
        col = next((c for c in ("trade_date", "日期", "date") if c in dates.columns), None)
        if col is None:
            return []
        s = pd.to_datetime(dates[col].astype(str), errors="coerce").dropna().sort_values()
        tgt = pd.to_datetime(date_str, errors="coerce")
        if pd.notna(tgt):
            s = s[s <= tgt]
        return [d.strftime("%Y%m%d") for d in s.tail(int(n))]

    @staticmethod
    def format_report(report: Dict[str, object]) -> str:
        """把报告格式化为可读文本。"""
        s = report.get("sentiment", {})
        lines = [
            f"===== {report.get('date')} 短线信号报告 =====",
            f"情绪周期: {report.get('cycle_label')} ({report.get('cycle')})",
            f"操作建议: {report.get('advice')}",
            f"涨停 {s.get('zt_count')} / 跌停 {s.get('dt_count')} / 炸板率 {s.get('zhaban_rate')}",
            f"最高连板 {s.get('max_board')} / 昨日涨停溢价 {s.get('prev_zt_premium')}",
        ]
        mp = report.get("market_pattern") or {}
        if mp:
            lines.append(
                f"大盘形态: {mp.get('name')}({mp.get('pattern')}) "
                f"确认={mp.get('confirmed')} 倾向={mp.get('action')}"
            )
        macro = report.get("macro")
        if macro:
            lines.append(format_macro_line(macro))
            if macro.get("text"):
                lines.append(f"  → {macro['text']}")
        ev = report.get("event") or {}
        if ev.get("level"):
            d = ev.get("detail") or {}
            lines.append(
                f"事件层: {ev.get('level')} (cap×{ev.get('cap_mult')}) | "
                f"QVIX {d.get('qvix_level')} 1d{d.get('qvix_1d')} 5d{d.get('qvix_5d')} | "
                f"CNY1d {d.get('cny_1d')} | US10Y1d {d.get('us10y_1d_bp')}bp"
            )
            lines.append(f"  → {ev.get('text')}｜{ev.get('overnight')}")
        cr = report.get("credit")
        if cr:
            lines.append(format_credit_line(cr))
            if cr.get("style"):
                lines.append(f"  → 风格: {cr['style']}")
        ec = report.get("econ")
        if ec:
            lines.append(format_econ_line(ec))
            if ec.get("text"):
                lines.append(f"  → {ec['text']}（不改仓位，只影响风格排序）")
        cal_rep = report.get("calendar")
        if cal_rep:
            lines.append(format_calendar_line(cal_rep))
            plan = cal_rep.get("plan") or {}
            if plan.get("level") and plan.get("level") != "none":
                lines.append(f"  → 隔夜: {plan.get('overnight')}｜" + "；".join(plan.get("actions") or []))
        ind_rep = report.get("industry")
        if isinstance(ind_rep, pd.DataFrame) and not ind_rep.empty:
            lines.append(format_industry_line(ind_rep))
            lines.append("  → 仅作归因（实测对行业指数未来 5 日收益无预测力，不作信号）")
        tr = report.get("trend")
        if tr:
            lines.append(format_trend_line(tr))
            if tr.get("text"):
                lines.append(f"  → {tr['text']}（渗透率真数据仅新能源车，12 个月窗口）")
        lines.append(
            "M3 制度: 主板 ±10%（含 ST/*ST，2026 修订已取消 5%）/ 创业板·科创板 ±20% / 北交所 ±30% / "
            "新股前 5 日无涨跌幅限制 / T+1 / 印花税 0.05%（卖出）"
        )
        ex = report.get("rule_example")
        if ex:
            lines.append(f"  候选首票规则: {ex.get('text')}")
        pol = report.get("policy")
        if pol:
            lines.append(f"M3 政策: {pol.get('text')}")
        sectors = report.get("sector_stage")
        if isinstance(sectors, pd.DataFrame) and not sectors.empty:
            lines.append("--- 板块阶段 (Top5) ---")
            for _, r in sectors.head(5).iterrows():
                cap_after = r.get("cap_after_macro")
                cap_txt = f"{r['cap']:.0%}" if cap_after is None or pd.isna(cap_after) else \
                    f"{r['cap']:.0%}→{cap_after:.0%}"
                lines.append(
                    f"  {r['sector']} | {r['stage']} {r['stage_name']} | "
                    f"涨停{r['limit_up_count']} 高度{r['board_max']} 仓位上限{cap_txt}"
                )
        leaders = report.get("leaders")
        if leaders is not None and not leaders.empty:
            lines.append("--- 龙头梯队 (Top5) ---")
            for _, r in leaders.head(5).iterrows():
                lines.append(f"  {r['code']} {r.get('name','')} 连板{r['board_count']} 角色={r.get('role','')} 分={r.get('leader_score','')}")
        cands = report.get("candidates")
        if cands is not None and not cands.empty:
            lines.append("--- 强势候选 (Top5) ---")
            for _, r in cands.head(5).iterrows():
                lines.append(f"  {r['code']} 分={r['score']} 风险={r.get('risk_level')}")
        for key in ("strong_line", "turn_line"):
            val = report.get(key)
            if val:
                lines.append(str(val))
        return "\n".join(lines)


def save_report(report: Dict[str, object], path: str) -> None:
    """保存报告为 CSV + 文本。"""
    import os
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    base, _ = os.path.splitext(path)
    leaders = report.get("leaders")
    cands = report.get("candidates")
    if isinstance(leaders, pd.DataFrame) and not leaders.empty:
        leaders.to_csv(f"{base}_leaders.csv", index=False, encoding="utf-8-sig")
    if isinstance(cands, pd.DataFrame) and not cands.empty:
        cands.to_csv(f"{base}_candidates.csv", index=False, encoding="utf-8-sig")
    sectors = report.get("sector_stage")
    if isinstance(sectors, pd.DataFrame) and not sectors.empty:
        sectors.to_csv(f"{base}_sectors.csv", index=False, encoding="utf-8-sig")
    with open(f"{base}.txt", "w", encoding="utf-8") as f:
        f.write(DailySignalGenerator.format_report(report))
