"""
ETF动量轮动策略选股模块

基于风险调整动量评分的ETF轮动选股策略，包含4层风控筛选：
  Layer 1 - 市场择时（沪深300 ETF 120日均线判断多空）
  Layer 2 - 排名缓冲（跌出 top(target_num + rank_buffer) 才剔除）
  Layer 3 - 绝对动量过滤（21日收益 <= 0 不选）
  Layer 4 - 相关性分散（60日收益率相关性 > 0.85 跳过）

核心评分公式:
  score = (年化收益 / 年化波动率) × R² + 0.3 × 21日动量

数据源: tushare fund_daily / index_daily（通过 pro_cached 磁盘缓存）
"""

from etf_strategy.strategy import (
    StrategyParams,
    run_etf_strategy,
    compute_scores,
    run_selection,
)
from etf_strategy.data_loader import load_etf_pool, DEFAULT_POOL_FILE

__all__ = [
    "StrategyParams",
    "run_etf_strategy",
    "compute_scores",
    "run_selection",
    "load_etf_pool",
    "DEFAULT_POOL_FILE",
]
