"""
ETF动量轮动策略选股工具

注册为 Research Agent 可调用的 @smart_tool，让 LLM 能查询ETF推荐。
基于 contest_trade/etf_strategy 模块的核心策略引擎。
"""
import json
from pydantic import BaseModel, Field

from tools.tool_utils import smart_tool
from etf_strategy.strategy import run_etf_strategy, StrategyParams
from loguru import logger


class ETFStrategyInput(BaseModel):
    trigger_time: str = Field(
        description="触发时间，格式：YYYY-MM-DD HH:MM:SS"
    )
    target_num: int = Field(
        default=3, description="推荐ETF数量，默认3，最多10"
    )
    pool_file: str = Field(
        default="", description="自定义ETF池txt文件路径，留空使用默认池"
    )


@smart_tool(
    description="""
    ETF动量轮动策略选股工具。基于风险调整动量评分，从ETF池中选出强势ETF。
    
    策略核心评分: score = (年化收益 / 年化波动率) × R² + 0.3 × 21日动量
    
    包含4层风控筛选:
    1. 市场择时: 沪深300ETF 120日均线判断多空，空头时切换防御池(黄金/红利低波/可转债)
    2. 排名缓冲: 跌出 top(持仓数+3) 才剔除
    3. 绝对动量过滤: 21日收益≤0不选
    4. 相关性分散: 与已选ETF的60日相关性>0.85则跳过
    
    适用场景: 用户询问ETF轮动选股、动量策略推荐、强势ETF筛选等。
    例如:
    - "帮我用动量轮动策略选几只ETF"
    - "当前哪些ETF比较强势"
    - "推荐3只适合轮动的ETF"
    """,
    args_schema=ETFStrategyInput,
    max_output_len=3000,
    timeout_seconds=180.0,  # 获取100+只ETF数据需要较长时间
)
async def etf_strategy_tool(
    trigger_time: str, target_num: int = 3, pool_file: str = ""
) -> str:
    try:
        target_num = max(1, min(int(target_num), 10))
        params = StrategyParams(target_num=target_num)

        pool = pool_file if pool_file else None
        logger.info(f"ETF策略工具调用: trigger_time={trigger_time}, target_num={target_num}")

        result = run_etf_strategy(
            trigger_time=trigger_time, params=params, pool_file=pool
        )

        # 构建简洁的输出摘要
        selected = result.get("selected", [])
        regime = result.get("regime", "unknown")

        output = {
            "trade_date": result.get("trade_date"),
            "regime": regime,
            "benchmark_close": result.get("benchmark_close"),
            "benchmark_ma": result.get("benchmark_ma"),
            "pool_size": result.get("pool_size"),
            "valid_count": result.get("valid_count"),
            "selected_count": len(selected),
            "selected": [
                {
                    "code": s["ts_code"],
                    "name": s.get("name", ""),
                    "score": s.get("score", 0),
                    "annualized_return": s.get("annualized_return", 0),
                    "volatility": s.get("volatility", 0),
                    "r_squared": s.get("r_squared", 0),
                    "momentum": s.get("momentum", 0),
                    "last_close": s.get("last_close", 0),
                }
                for s in selected
            ],
        }

        return json.dumps(output, ensure_ascii=False, indent=2)

    except Exception as e:
        logger.error(f"ETF策略工具执行失败: {e}")
        return json.dumps(
            {"success": False, "error_message": str(e)}, ensure_ascii=False
        )
