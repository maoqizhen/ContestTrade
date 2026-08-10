"""
ETF动量轮动策略核心引擎

移植自 QMT「ETF全市场轮动动量交易策略」，平台无关化改造:
  - 数据源: tushare fund_daily / index_daily（替换 QMT get_market_data_ex）
  - 仅选股信号输出，不含实际下单逻辑
  - 评分用序数索引 np.arange（更鲁棒，不依赖时间戳均匀性）

核心评分公式:
  score = (年化收益 / 年化波动率) × R² + 0.3 × 21日动量

4层风控筛选:
  Layer 1 - 市场择时: 沪深300基准 vs 120日均线
  Layer 2 - 排名缓冲: top(target_num + rank_buffer)
  Layer 3 - 绝对动量过滤: 21日收益 <= 0 剔除
  Layer 4 - 相关性分散: 60日收益率相关性 > corr_cap 跳过
"""
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from scipy import stats
from loguru import logger

from etf_strategy.data_loader import (
    load_etf_pool,
    get_etf_daily_close,
    get_etf_daily_returns,
    get_etf_names,
    get_index_daily_close,
)
from utils.date_utils import get_previous_trading_date


# ---------------------------------------------------------------------------
# 策略参数
# ---------------------------------------------------------------------------
@dataclass
class StrategyParams:
    """ETF动量轮动策略参数"""

    # --- 选股输出 ---
    target_num: int = 3  # 推荐ETF数量
    rank_buffer: int = 3  # 排名缓冲宽度

    # --- 评分参数 ---
    lookback_window: int = 63  # 评分最小数据窗口（约3个月）
    data_count: int = 250  # 获取的日线天数

    # --- Layer 3: 绝对动量过滤 ---
    mom_filter: bool = True  # 动量过滤开关
    mom_window: int = 21  # 动量计算窗口（交易日）

    # --- Layer 1: 市场择时 ---
    regime_filter: bool = True  # 市场择时开关
    regime_benchmark: str = "510300.SH"  # 基准ETF（沪深300ETF）
    regime_ma: int = 120  # 基准均线周期
    regime_defensive: bool = True  # 风险off时是否切换防御池
    defensive_pool: list = field(
        default_factory=lambda: ["518880.SH", "512890.SH", "511380.SH"]
    )  # 防御池：黄金/红利低波/可转债

    # --- Layer 4: 相关性分散 ---
    diversify_on: bool = True  # 相关性约束开关
    corr_cap: float = 0.85  # 最大允许相关性
    corr_window: int = 60  # 相关性计算窗口（交易日）


# ---------------------------------------------------------------------------
# 核心评分
# ---------------------------------------------------------------------------
def compute_scores(
    price_data: dict[str, np.ndarray],
    names: dict[str, str],
    params: StrategyParams,
) -> list[dict]:
    """计算全部ETF的风险调整动量评分并排名。

    评分 = (年化收益 / 年化波动率) × R² + 0.3 × 21日动量

    Args:
        price_data: {ts_code: 收盘价numpy数组(升序)}
        names: {ts_code: ETF名称}
        params: 策略参数

    Returns:
        按评分降序排列的字典列表，每个元素:
        {
            "rank": int, "ts_code": str, "name": str,
            "score": float, "annualized_return": float,
            "volatility": float, "r_squared": float,
            "momentum": float, "last_close": float
        }
    """
    min_bars = params.lookback_window
    scores = []

    for ts_code, close in price_data.items():
        # 数据量检查
        if len(close) < min_bars:
            continue
        # 非正价格已在 data_loader 剔除，这里二次保护
        if np.any(close <= 0):
            close = close[close > 0]
            if len(close) < min_bars:
                continue

        y = np.log(close)
        x = np.arange(len(y), dtype=float)

        # 线性回归: log(close) ~ slope * t + intercept
        slope, _intercept, r_value, _p_value, _std_err = stats.linregress(x, y)

        # 年化收益率
        daily_growth = np.exp(slope) - 1
        annualized = (1 + daily_growth) ** 252 - 1

        # 年化波动率 (log收益的日波动 * sqrt(252))
        volatility = np.std(np.diff(y)) * np.sqrt(252)

        # 风险调整收益
        risk_adjusted = annualized / (volatility + 1e-6)

        # R² (趋势拟合优度)
        r_squared = r_value ** 2

        # N日动量
        if len(close) > params.mom_window:
            momentum = close[-1] / close[-params.mom_window - 1] - 1
        else:
            momentum = 0.0

        # 综合得分
        score = risk_adjusted * r_squared + 0.3 * momentum

        # 跳过无效分数
        if not np.isfinite(score):
            continue

        scores.append(
            {
                "ts_code": ts_code,
                "name": names.get(ts_code, ts_code),
                "score": round(float(score), 4),
                "annualized_return": round(float(annualized), 4),
                "volatility": round(float(volatility), 4),
                "r_squared": round(float(r_squared), 4),
                "momentum": round(float(momentum), 4),
                "last_close": round(float(close[-1]), 4),
            }
        )

    # 按得分降序排列
    scores.sort(key=lambda d: d["score"], reverse=True)
    for i, item in enumerate(scores, 1):
        item["rank"] = i

    return scores


# ---------------------------------------------------------------------------
# Layer 1: 市场择时
# ---------------------------------------------------------------------------
def _check_regime(
    benchmark_close: np.ndarray, params: StrategyParams
) -> dict:
    """市场环境判断：基准收盘价 vs MA(period)。

    Returns:
        {
            "regime": "risk_on" | "risk_off",
            "benchmark_close": float, "benchmark_ma": float,
        }
    """
    if len(benchmark_close) < params.regime_ma:
        # 数据不足默认 risk_on（不错误退出，与参考策略一致）
        logger.warning(
            f"基准数据不足 {len(benchmark_close)}/{params.regime_ma}，默认 risk_on"
        )
        return {
            "regime": "risk_on",
            "benchmark_close": float(benchmark_close[-1]) if len(benchmark_close) else 0.0,
            "benchmark_ma": 0.0,
        }

    ma = float(np.mean(benchmark_close[-params.regime_ma:]))
    last = float(benchmark_close[-1])
    regime = "risk_on" if last > ma else "risk_off"
    return {"regime": regime, "benchmark_close": last, "benchmark_ma": ma}


# ---------------------------------------------------------------------------
# Layer 4: 相关性检查
# ---------------------------------------------------------------------------
def _correlation_ok(
    candidate: str,
    accepted: list[str],
    end_date: str,
    params: StrategyParams,
) -> bool:
    """检查候选ETF与已选入ETF的60日收益率相关性是否低于阈值。

    Returns:
        True 表示通过（相关性 < corr_cap），可选入。
    """
    if not accepted:
        return True

    cand_returns = get_etf_daily_returns(candidate, end_date, params.corr_window + 10)
    if len(cand_returns) < params.corr_window:
        return True  # 数据不足无法判断，放行

    for acc_code in accepted:
        acc_returns = get_etf_daily_returns(acc_code, end_date, params.corr_window + 10)
        if len(acc_returns) < params.corr_window:
            continue
        # 对齐长度
        min_len = min(len(cand_returns), len(acc_returns))
        corr = np.corrcoef(cand_returns[-min_len:], acc_returns[-min_len:])[0, 1]
        if np.isfinite(corr) and abs(corr) > params.corr_cap:
            return False
    return True


# ---------------------------------------------------------------------------
# 4层风控选股
# ---------------------------------------------------------------------------
def run_selection(
    ranked: list[dict],
    params: StrategyParams,
    benchmark_close: np.ndarray,
    end_date: str,
) -> dict:
    """执行完整的4层风控选股流程。

    Args:
        ranked: compute_scores 返回的排名列表
        params: 策略参数
        benchmark_close: 基准ETF收盘价数组（用于择时）
        end_date: 数据截止日期 YYYYMMDD（用于获取相关性数据）

    Returns:
        {
            "regime": "risk_on" | "risk_off",
            "benchmark_close": float, "benchmark_ma": float,
            "selected": [ {...}, ... ],        # 最终推荐列表
            "all_ranked": [ {...}, ... ],      # 全部排名（供展示）
            "excluded": {ts_code: reason},     # 被剔除原因
        }
    """
    excluded: dict[str, str] = {}

    # === Layer 1: 市场择时 ===
    regime_info = _check_regime(benchmark_close, params)

    if params.regime_filter and regime_info["regime"] == "risk_off":
        # 风险off
        if params.regime_defensive:
            # 切换到防御池
            logger.info(
                f"市场择时: risk_off（基准 {regime_info['benchmark_close']:.3f} "
                f"<= MA{params.regime_ma} {regime_info['benchmark_ma']:.3f}），"
                f"切换防御池: {params.defensive_pool}"
            )
            # 从排名中找防御池ETF，若不在排名中则单独获取
            selected = [r for r in ranked if r["ts_code"] in params.defensive_pool]
            # 防御池ETF若未评分（数据不足等），补充基本信息
            ranked_codes = {r["ts_code"] for r in ranked}
            for code in params.defensive_pool:
                if code not in ranked_codes:
                    selected.append(
                        {
                            "ts_code": code,
                            "name": code,
                            "score": 0.0,
                            "rank": 0,
                            "note": "防御池",
                        }
                    )
        else:
            logger.info("市场择时: risk_off，持现金")
            selected = []

        return {
            "regime": regime_info["regime"],
            "benchmark_close": regime_info["benchmark_close"],
            "benchmark_ma": regime_info["benchmark_ma"],
            "selected": selected,
            "all_ranked": ranked,
            "excluded": excluded,
        }

    logger.info(
        f"市场择时: risk_on（基准 {regime_info['benchmark_close']:.3f} "
        f"> MA{params.regime_ma} {regime_info['benchmark_ma']:.3f}）"
    )

    # === Layer 2 & 3 & 4: 从排名中选入 ===
    # 先取排名缓冲范围内的候选
    buffer_cutoff = params.target_num + params.rank_buffer
    candidates = ranked[:buffer_cutoff]
    # 缓冲范围外的标记为排名淘汰
    for item in ranked[buffer_cutoff:]:
        excluded[item["ts_code"]] = "rank_buffer_exceeded"

    selected = []
    # 从候选中选，如果不够再从后续排名补
    search_list = list(ranked)  # 全量排名用于补选

    for item in search_list:
        if len(selected) >= params.target_num:
            break

        code = item["ts_code"]

        # Layer 3: 绝对动量过滤
        if params.mom_filter and item["momentum"] <= 0:
            if code not in excluded:
                excluded[code] = "momentum_non_positive"
            continue

        # Layer 4: 相关性分散
        if params.diversify_on:
            accepted_codes = [s["ts_code"] for s in selected]
            if not _correlation_ok(code, accepted_codes, end_date, params):
                if code not in excluded:
                    excluded[code] = "high_correlation"
                continue

        selected.append(item)

    # 如果选不满 target_num，记录警告
    if len(selected) < params.target_num:
        logger.warning(
            f"仅选出 {len(selected)}/{params.target_num} 只ETF"
            f"（动量/相关性过滤后候选不足）"
        )

    return {
        "regime": regime_info["regime"],
        "benchmark_close": regime_info["benchmark_close"],
        "benchmark_ma": regime_info["benchmark_ma"],
        "selected": selected,
        "all_ranked": ranked,
        "excluded": excluded,
    }


# ---------------------------------------------------------------------------
# 一站式入口
# ---------------------------------------------------------------------------
def run_etf_strategy(
    trigger_time: str | None = None,
    params: StrategyParams | None = None,
    pool_file: str | None = None,
) -> dict:
    """运行完整的ETF动量轮动选股流程（一站式入口）。

    Args:
        trigger_time: 触发时间 "YYYY-MM-DD HH:MM:SS"。None 则用当前时间。
        params: 策略参数。None 用默认 StrategyParams()。
        pool_file: ETF池txt文件路径。None 用默认池。

    Returns:
        选股结果字典（见 run_selection），额外包含元数据:
        {
            "trigger_time": str, "trade_date": str,
            "pool_size": int, "valid_count": int,
            "regime": ..., "selected": ..., "all_ranked": ...,
            "excluded": ..., ...
        }
    """
    if params is None:
        params = StrategyParams()

    # 确定交易日
    if not trigger_time:
        trigger_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    trade_date = get_previous_trading_date(trigger_time)
    logger.info(f"ETF策略选股开始 | trigger_time={trigger_time} trade_date={trade_date}")

    # 加载ETF池
    pool = load_etf_pool(pool_file)
    if not pool:
        raise ValueError(f"ETF池为空，请检查池文件: {pool_file or 'default'}")
    logger.info(f"ETF池: {len(pool)} 只")

    # 获取全部ETF收盘价
    price_data: dict[str, np.ndarray] = {}
    for i, code in enumerate(pool, 1):
        close = get_etf_daily_close(code, trade_date, params.data_count)
        if len(close) >= params.lookback_window:
            price_data[code] = close
        if i % 20 == 0:
            logger.info(f"  数据获取进度: {i}/{len(pool)}")
    logger.info(f"有效数据: {len(price_data)}/{len(pool)} 只")

    # 获取ETF名称
    names = get_etf_names(list(price_data.keys()))

    # 获取基准数据（市场择时）
    benchmark_close = get_index_daily_close(
        params.regime_benchmark, trade_date, params.data_count
    )
    # 基准用 fund_daily (ETF) 而非 index_daily，因为 regime_benchmark 是ETF代码
    if len(benchmark_close) == 0:
        benchmark_close = get_etf_daily_close(
            params.regime_benchmark, trade_date, params.data_count
        )

    # 评分排名
    ranked = compute_scores(price_data, names, params)
    logger.info(f"评分完成: {len(ranked)} 只有效ETF")

    if not ranked:
        logger.error("无有效评分结果")
        return {
            "trigger_time": trigger_time,
            "trade_date": trade_date,
            "pool_size": len(pool),
            "valid_count": 0,
            "regime": "unknown",
            "benchmark_close": 0.0,
            "benchmark_ma": 0.0,
            "selected": [],
            "all_ranked": [],
            "excluded": {},
        }

    # 4层风控选股
    result = run_selection(ranked, params, benchmark_close, trade_date)

    return {
        "trigger_time": trigger_time,
        "trade_date": trade_date,
        "pool_size": len(pool),
        "valid_count": len(ranked),
        **result,
    }
