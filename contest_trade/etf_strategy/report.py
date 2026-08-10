"""
ETF策略选股报告生成

生成 Markdown 格式的选股报告，包含:
  - 选股日期、市场环境（risk_on/off）
  - 推荐ETF明细表格
  - 评分排名 Top 20
  - 被剔除ETF及原因
"""
from pathlib import Path
from datetime import datetime

from config.config import PROJECT_ROOT

# 剔除原因中文映射
EXCLUDE_REASON_CN = {
    "rank_buffer_exceeded": "排名超出缓冲区",
    "momentum_non_positive": "21日动量≤0",
    "high_correlation": "与已选相关性过高",
}


def _fmt_pct(val: float) -> str:
    """格式化百分比"""
    if val is None:
        return "-"
    return f"{val * 100:+.2f}%"


def _fmt_num(val: float, decimals: int = 4) -> str:
    """格式化数值"""
    if val is None:
        return "-"
    return f"{val:.{decimals}f}"


def generate_etf_report(result: dict, save: bool = True) -> tuple[str, Path | None]:
    """生成ETF策略选股 Markdown 报告。

    Args:
        result: run_etf_strategy 返回的结果字典
        save: 是否保存到文件

    Returns:
        (markdown_content, report_path)
    """
    trade_date = result.get("trade_date", "")
    regime = result.get("regime", "unknown")
    benchmark_close = result.get("benchmark_close", 0.0)
    benchmark_ma = result.get("benchmark_ma", 0.0)
    pool_size = result.get("pool_size", 0)
    valid_count = result.get("valid_count", 0)
    selected = result.get("selected", [])
    all_ranked = result.get("all_ranked", [])
    excluded = result.get("excluded", {})
    trigger_time = result.get("trigger_time", "")

    lines = []
    lines.append(f"# ETF动量轮动策略选股报告")
    lines.append("")
    lines.append(f"- **选股日期**: {trade_date}")
    lines.append(f"- **触发时间**: {trigger_time}")
    lines.append(f"- **ETF池规模**: {pool_size} 只")
    lines.append(f"- **有效评分**: {valid_count} 只")
    lines.append("")

    # 市场环境
    lines.append("## 市场环境")
    lines.append("")
    if regime == "risk_on":
        lines.append(f"🟢 **多头环境 (Risk-On)**")
    elif regime == "risk_off":
        lines.append(f"🔴 **空头环境 (Risk-Off)**")
    else:
        lines.append(f"⚪ **环境未知**")
    lines.append("")
    lines.append(f"| 项目 | 值 |")
    lines.append(f"|------|------|")
    lines.append(f"| 基准(沪深300ETF)最新价 | {_fmt_num(benchmark_close, 3)} |")
    lines.append(f"| 基准120日均线 | {_fmt_num(benchmark_ma, 3)} |")
    lines.append(f"| 均线判断 | {'价格在均线上方' if benchmark_close > benchmark_ma else '价格在均线下方'} |")
    lines.append("")

    # 推荐ETF
    lines.append("## 📌 推荐ETF")
    lines.append("")
    if not selected:
        lines.append("> 无推荐（空头环境持现金）")
        lines.append("")
    else:
        lines.append(
            f"| 排名 | 代码 | 名称 | 综合评分 | 年化收益 | 年化波动率 | R² | 21日动量 | 最新价 |"
        )
        lines.append(
            f"|------|------|------|----------|----------|------------|-----|----------|--------|"
        )
        for i, item in enumerate(selected, 1):
            lines.append(
                f"| {i} | {item['ts_code']} | {item.get('name', '')} "
                f"| {_fmt_num(item.get('score', 0))} "
                f"| {_fmt_pct(item.get('annualized_return'))} "
                f"| {_fmt_pct(item.get('volatility'))} "
                f"| {_fmt_num(item.get('r_squared'))} "
                f"| {_fmt_pct(item.get('momentum'))} "
                f"| {_fmt_num(item.get('last_close', 0), 3)} |"
            )
    lines.append("")

    # 评分排名 Top 20
    if all_ranked:
        lines.append("## 📊 评分排名 Top 20")
        lines.append("")
        lines.append(
            f"| 排名 | 代码 | 名称 | 综合评分 | 年化收益 | R² | 21日动量 |"
        )
        lines.append(f"|------|------|------|----------|----------|-----|----------|")
        for item in all_ranked[:20]:
            lines.append(
                f"| {item['rank']} | {item['ts_code']} | {item.get('name', '')} "
                f"| {_fmt_num(item.get('score', 0))} "
                f"| {_fmt_pct(item.get('annualized_return'))} "
                f"| {_fmt_num(item.get('r_squared'))} "
                f"| {_fmt_pct(item.get('momentum'))} |"
            )
        lines.append("")

    # 被剔除的ETF
    if excluded:
        lines.append("## ⚠️ 被剔除ETF及原因")
        lines.append("")
        # 只展示前20个被剔除的（排名缓冲外的太多）
        shown = 0
        lines.append(f"| 代码 | 名称 | 剔除原因 |")
        lines.append(f"|------|------|----------|")
        # 按原因分组，优先展示动量/相关性剔除
        for code, reason in excluded.items():
            if reason == "rank_buffer_exceeded":
                continue  # 排名缓冲外的跳过（太多）
            name = ""
            for r in all_ranked:
                if r["ts_code"] == code:
                    name = r.get("name", "")
                    break
            reason_cn = EXCLUDE_REASON_CN.get(reason, reason)
            lines.append(f"| {code} | {name} | {reason_cn} |")
            shown += 1
            if shown >= 20:
                break
        rank_excluded = sum(1 for r in excluded.values() if r == "rank_buffer_exceeded")
        if rank_excluded:
            lines.append("")
            lines.append(f"> 另有 {rank_excluded} 只ETF因排名超出缓冲区未选入")
        lines.append("")

    # 策略说明
    lines.append("## 📝 策略说明")
    lines.append("")
    lines.append("**核心评分公式**: `score = (年化收益 / 年化波动率) × R² + 0.3 × 21日动量`")
    lines.append("")
    lines.append("**4层风控筛选**:")
    lines.append("1. **市场择时**: 沪深300ETF 120日均线判断多空，空头时切换防御池")
    lines.append("2. **排名缓冲**: 跌出 top(持仓数+3) 才剔除，减少频繁调仓")
    lines.append("3. **绝对动量过滤**: 21日收益≤0的ETF不选入")
    lines.append("4. **相关性分散**: 与已选ETF的60日相关性>0.85则跳过")
    lines.append("")

    markdown_content = "\n".join(lines)

    # 保存报告（文件名含触发时间戳，同一天多次运行不覆盖）
    report_path = None
    if save:
        results_dir = Path(PROJECT_ROOT) / "agents_workspace" / "results" / "etf_strategy_report"
        results_dir.mkdir(parents=True, exist_ok=True)
        date_str = trade_date or datetime.now().strftime("%Y%m%d")
        # 时间戳：优先用 trigger_time，无则用当前时刻
        if trigger_time:
            time_str = trigger_time.split()[1].replace(":", "-") if " " in trigger_time else trigger_time.replace(":", "-")
        else:
            time_str = datetime.now().strftime("%H-%M-%S")
        filename = f"etf_strategy_{date_str}_{time_str}.md"
        report_path = results_dir / filename
        report_path.write_text(markdown_content, encoding="utf-8")

    return markdown_content, report_path
