# -*- coding: utf-8 -*-
"""
Report chart generation utilities for ContestTrade.

Generates matplotlib summary charts from analysis reports for email embedding.
"""
import re
from io import BytesIO
from typing import List

import matplotlib
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm


def _find_chinese_font() -> str:
    """Find a Chinese-capable font on the system."""
    candidates = [
        "PingFang SC", "Heiti SC", "STHeiti", "Microsoft YaHei",
        "SimHei", "WenQuanYi Micro Hei", "Noto Sans CJK SC",
        "Source Han Sans SC", "Arial Unicode MS",
    ]
    available = {f.name for f in fm.fontManager.ttflist}
    for font in candidates:
        if font in available:
            return font
    return "sans-serif"


def parse_stock_table(report_md: str) -> List[dict]:
    """Parse the recommended stocks table from a research report.

    Args:
        report_md: Markdown content of the report.

    Returns:
        List of dicts with keys: code, name, action.
    """
    stocks: List[dict] = []
    in_table = False
    header_found = False
    for line in report_md.splitlines():
        stripped = line.strip()
        if "股票代码" in stripped and "股票名称" in stripped:
            in_table = True
            header_found = False
            continue
        if in_table:
            if not stripped.startswith("|"):
                in_table = False
                continue
            if re.match(r"^\|[\s\-:|]+\|$", stripped):
                header_found = True
                continue
            if header_found:
                cells = [c.strip() for c in stripped.strip("|").split("|")]
                if len(cells) >= 3:
                    stocks.append({
                        "code": cells[0],
                        "name": cells[1],
                        "action": cells[2],
                    })
    return stocks


def generate_summary_chart(stocks: List[dict]) -> bytes:
    """Generate a horizontal bar chart of recommended stocks.

    Args:
        stocks: List of dicts from parse_stock_table().

    Returns:
        PNG image bytes.
    """
    if not stocks:
        return b""

    plt.switch_backend("Agg")
    font_name = _find_chinese_font()

    fig, ax = plt.subplots(figsize=(8, max(3, len(stocks) * 0.7)))

    names = [f"{s['name']} ({s['code']})" for s in stocks]
    scores = [1] * len(stocks)
    colors = ["#0366d6"] * len(stocks)

    bars = ax.barh(names, scores, color=colors, height=0.6, edgecolor="white")

    ax.set_xlim(0, 1.5)
    ax.set_xticks([])
    ax.set_yticklabels(names, fontsize=11, fontfamily=font_name)
    ax.invert_yaxis()
    ax.set_title(
        "ContestTrade 推荐股票汇总",
        fontsize=14, fontweight="bold", fontfamily=font_name, pad=15,
    )

    action_map = {"buy": "买入", "sell": "卖出", "hold": "持有"}
    for bar, stock in zip(bars, stocks):
        label = action_map.get(stock["action"].lower(), stock["action"]) or ""
        ax.text(
            0.05, bar.get_y() + bar.get_height() / 2, label,
            va="center", ha="left", fontsize=11, color="white",
            fontweight="bold", fontfamily=font_name,
        )

    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["bottom"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.tick_params(left=False)
    fig.tight_layout()

    buf = BytesIO()
    fig.savefig(
        buf, format="png", dpi=150, bbox_inches="tight",
        facecolor="white", edgecolor="none",
    )
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()
