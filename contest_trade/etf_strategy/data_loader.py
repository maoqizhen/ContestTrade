"""
ETF数据获取层

封装 tushare fund_daily / index_daily 接口，为策略引擎提供:
  - ETF日线收盘价序列
  - ETF日线OHLC数据
  - ETF代码→名称映射
  - 指数日线（市场择时基准）
  - ETF池txt文件解析

所有 tushare 调用通过 pro_cached 获得磁盘缓存，避免重复请求。
"""
import re
from pathlib import Path
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from loguru import logger

from utils.tushare_utils import pro_cached
from config.config import PROJECT_ROOT

# 默认ETF池文件路径
DEFAULT_POOL_FILE = Path(PROJECT_ROOT) / "config" / "etf_pool.txt"


# ---------------------------------------------------------------------------
# ETF池文件解析
# ---------------------------------------------------------------------------
def _normalize_ts_code(code: str) -> str:
    """将代码标准化为 tushare ts_code 格式（带 .SH/.SZ 后缀）。

    支持的输入:
      - "510300.SH" / "159915.SZ"  → 原样返回
      - "510300" / "159915"        → 按前缀推断交易所后缀
      - "510300.SS"                → SS 转 SH（QMT格式兼容）
    """
    code = code.strip().upper()
    # QMT 用 .SS 表示上交所，tushare 用 .SH
    if code.endswith(".SS"):
        code = code[:-3] + ".SH"

    if "." in code:
        return code

    # 无后缀：按代码前缀推断
    # 上交所(.SH): 5xxxxx(基金/ETF), 6xxxxx(股票), 588xxx(科创), 511/512/513/515/516/517/520/560/561/562/563
    # 深交所(.SZ): 1xxxxx, 15xxxx, 159xxx(ETF), 16xxxx(LOF)
    pure_digits = re.sub(r"[^\d]", "", code)
    if not pure_digits:
        return code
    if pure_digits.startswith("5") or pure_digits.startswith("6"):
        return pure_digits + ".SH"
    else:
        return pure_digits + ".SZ"


def load_etf_pool(pool_file: str | Path | None = None) -> list[str]:
    """从txt文件加载ETF代码池。

    文件格式:
      - 每行一个ETF代码（可带后缀），行内 "#" 之后为注释
      - "#" 开头的整行为分类注释，忽略
      - 空行忽略

    Args:
        pool_file: txt文件路径。None 则使用默认池 DEFAULT_POOL_FILE

    Returns:
        标准化后的 ts_code 列表，如 ["510300.SH", "159915.SZ", ...]
    """
    pool_path = Path(pool_file) if pool_file else DEFAULT_POOL_FILE
    if not pool_path.exists():
        logger.error(f"ETF池文件不存在: {pool_path}")
        return []

    codes = []
    with open(pool_path, "r", encoding="utf-8") as f:
        for line_no, raw_line in enumerate(f, 1):
            # 去掉行内注释
            line = raw_line.split("#")[0].strip()
            if not line:
                continue
            # 可能一行多个代码（空格/逗号分隔）
            for token in re.split(r"[\s,]+", line):
                token = token.strip()
                if token:
                    codes.append(_normalize_ts_code(token))

    # 去重保序
    seen = set()
    unique_codes = []
    for c in codes:
        if c not in seen:
            seen.add(c)
            unique_codes.append(c)

    logger.info(f"从 {pool_path.name} 加载 {len(unique_codes)} 只ETF")
    return unique_codes


# ---------------------------------------------------------------------------
# tushare 数据获取
# ---------------------------------------------------------------------------
def _calc_start_date(end_date: str, count: int) -> str:
    """根据结束日期和需要的交易日数，估算开始日期。

    交易日约占自然日的 5/7，再加缓冲，按 count * 1.6 自然日回溯。
    """
    end_dt = datetime.strptime(end_date, "%Y%m%d")
    start_dt = end_dt - timedelta(days=int(count * 1.6) + 30)
    return start_dt.strftime("%Y%m%d")


def get_etf_daily_ohlc(
    ts_code: str, end_date: str, count: int = 250
) -> pd.DataFrame:
    """获取ETF近 count 个交易日的日线OHLC数据。

    Args:
        ts_code: ETF代码，如 "510300.SH"
        end_date: 结束日期，格式 YYYYMMDD
        count: 需要的交易日数（自然日回溯会更多）

    Returns:
        DataFrame，按 trade_date 升序排列，列:
        ts_code, trade_date, open, high, low, close, pre_close, pct_chg, vol, amount
        数据不足或获取失败时返回空 DataFrame。
    """
    start_date = _calc_start_date(end_date, count)
    try:
        df = pro_cached.run(
            func_name="fund_daily",
            func_kwargs={
                "ts_code": ts_code,
                "start_date": start_date,
                "end_date": end_date,
            },
        )
        if df is None or df.empty:
            logger.debug(f"{ts_code}: fund_daily 无数据 ({end_date})")
            return pd.DataFrame()
        # tushare fund_daily 默认按 trade_date 降序，反转为升序
        df = df.sort_values("trade_date", ascending=True).reset_index(drop=True)
        return df
    except Exception as e:
        logger.warning(f"获取 {ts_code} 日线数据失败: {e}")
        return pd.DataFrame()


def get_etf_daily_close(
    ts_code: str, end_date: str, count: int = 250
) -> np.ndarray:
    """获取ETF收盘价序列（numpy数组，按日期升序）。

    已剔除 NaN 和非正价格（防止 log(0)）。

    Returns:
        收盘价 numpy 数组；数据不足返回空数组。
    """
    df = get_etf_daily_ohlc(ts_code, end_date, count)
    if df.empty:
        return np.array([])
    close = pd.to_numeric(df["close"], errors="coerce").dropna().values
    close = close[close > 0]  # 剔除非正价格
    return close


def get_index_daily_close(
    ts_code: str, end_date: str, count: int = 250
) -> np.ndarray:
    """获取指数收盘价序列（用于市场择时基准）。

    Args:
        ts_code: 指数代码，如 "000300.SH"（沪深300指数）
        end_date: 结束日期 YYYYMMDD
        count: 交易日数

    Returns:
        收盘价 numpy 数组（升序）；失败返回空数组。
    """
    start_date = _calc_start_date(end_date, count)
    try:
        df = pro_cached.run(
            func_name="index_daily",
            func_kwargs={
                "ts_code": ts_code,
                "start_date": start_date,
                "end_date": end_date,
            },
        )
        if df is None or df.empty:
            logger.warning(f"指数 {ts_code} 无数据")
            return np.array([])
        df = df.sort_values("trade_date", ascending=True).reset_index(drop=True)
        close = pd.to_numeric(df["close"], errors="coerce").dropna().values
        return close
    except Exception as e:
        logger.warning(f"获取指数 {ts_code} 数据失败: {e}")
        return np.array([])


def get_etf_names(ts_codes: list[str]) -> dict[str, str]:
    """获取ETF代码→名称映射（通过 fund_basic）。

    Returns:
        {"510300.SH": "沪深300ETF", ...}；未找到的代码不在字典中。
    """
    if not ts_codes:
        return {}
    try:
        df = pro_cached.run(
            func_name="fund_basic",
            func_kwargs={"market": "E", "fields": "ts_code,name"},
        )
        if df is None or df.empty:
            return {}
        mapping = dict(zip(df["ts_code"], df["name"]))
        return {c: mapping.get(c, "") for c in ts_codes if c in mapping}
    except Exception as e:
        logger.warning(f"获取ETF名称失败: {e}")
        return {}


def get_etf_daily_returns(
    ts_code: str, end_date: str, count: int = 90
) -> np.ndarray:
    """获取ETF日收益率序列（用于相关性计算）。

    Returns:
        日收益率 numpy 数组（pct_chg）；数据不足返回空数组。
    """
    df = get_etf_daily_ohlc(ts_code, end_date, count)
    if df.empty:
        return np.array([])
    close = pd.to_numeric(df["close"], errors="coerce").dropna()
    if len(close) < 2:
        return np.array([])
    return close.pct_change().dropna().values
