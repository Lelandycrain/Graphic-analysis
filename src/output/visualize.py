"""可视化：净值曲线、情绪指标、板块强度。"""
from __future__ import annotations

import logging
import os
from typing import Optional

import matplotlib

matplotlib.use("Agg")  # 无界面环境
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

logger = logging.getLogger(__name__)

# 中文字体（Windows）
try:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial"]
    plt.rcParams["axes.unicode_minus"] = False
except Exception:  # noqa: BLE001
    pass


def plot_equity_curve(equity_curve: pd.DataFrame, path: str = "output/equity_curve.png") -> Optional[str]:
    """绘制净值曲线与回撤。"""
    if equity_curve is None or equity_curve.empty:
        logger.warning("净值曲线为空，跳过绘图")
        return None
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    eq = equity_curve.copy()
    eq["date"] = pd.to_datetime(eq["date"])
    eq = eq.sort_values("date")
    equity = eq["equity"]
    cummax = equity.cummax()
    dd = equity / cummax - 1.0

    fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True,
                             gridspec_kw={"height_ratios": [3, 1]})
    axes[0].plot(eq["date"], equity, color="#c0392b", label="Equity")
    axes[0].set_title("Equity Curve")
    axes[0].legend()
    axes[0].grid(alpha=0.3)
    axes[1].fill_between(eq["date"], dd, 0, color="#2980b9", alpha=0.5)
    axes[1].set_title("Drawdown")
    axes[1].grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def plot_sentiment(metrics_df: pd.DataFrame, path: str = "output/sentiment.png") -> Optional[str]:
    """绘制情绪指标（涨停家数/最高连板/炸板率/溢价）。"""
    if metrics_df is None or metrics_df.empty:
        return None
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    df = metrics_df.copy()
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
        x = df["date"]
    else:
        x = range(len(df))
    fig, axes = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    if "zt_count" in df.columns:
        axes[0].plot(x, df["zt_count"], label="涨停家数", color="#c0392b")
    if "dt_count" in df.columns:
        axes[0].plot(x, df["dt_count"], label="跌停家数", color="#27ae60")
    axes[0].legend()
    axes[0].grid(alpha=0.3)
    if "zhaban_rate" in df.columns:
        axes[1].plot(x, df["zhaban_rate"], label="炸板率", color="#8e44ad")
    if "prev_zt_premium" in df.columns:
        axes[1].plot(x, df["prev_zt_premium"], label="昨日涨停溢价", color="#e67e22")
    axes[1].legend()
    axes[1].grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path
