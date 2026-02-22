# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

ContestTrade is a Multi-Agent Trading System based on an internal contest mechanism for event-driven stock selection. It supports both Chinese (A-share) and US stock markets. The system uses LangGraph to orchestrate multiple agents that analyze market data and generate investment signals.

## Commands

### Running the System
```bash
# Interactive CLI (recommended)
python -m cli.main run

# Docker
docker run -it --rm --name contest_trade -v $(pwd)/config.yaml:/ContestTrade/config.yaml finstep/contesttrade:v2.0
```

### Development Setup
```bash
# Using pip
pip install -r requirements.txt

# Using uv
uv sync
```

### CLI Commands
```bash
python -m cli.main run          # Run analysis
python -m cli.main config       # Display current configuration
python -m cli.main update-cache # Update market data cache files from Tushare API
python -m cli.main version      # Show version
```

### Cache Management

Market data cache files are stored in `contest_trade/utils/cache/market_manager/`:

- `stock_basic_cache.json` - A-share stock basic information (including delisted)
- `trade_calendar.json` - Trading calendar (2024-01-01 to 2028-12-31)
- `csi300_components_cache.json` - CSI 300 index component stocks
- `csi500_components_cache.json` - CSI 500 index component stocks
- `csi1000_components_cache.json` - CSI 1000 index component stocks
- `namechange_data.json` - Historical stock name mappings

Update caches with latest Tushare data:
```bash
python -m cli.main update-cache
```

## Architecture

### Two-Phase Pipeline

1. **Data Analysis Agents (Data Team)**: Process raw market data from multiple sources (news, price data, hot money flows) into structured "text factors"
2. **Research Agents (Research Team)**: Analyze factors using tools and generate investment signals based on configurable "trading beliefs"

### Key Components

| Directory | Purpose |
|-----------|---------|
| `contest_trade/agents/` | Agent implementations (DataAnalysisAgent, ResearchAgent) |
| `contest_trade/data_source/` | Data adapters (akshare, tushare, polygon, etc.) |
| `contest_trade/tools/` | Tool implementations (stock info, price, web search) |
| `contest_trade/models/` | LLM model interfaces |
| `contest_trade/config/` | Configuration files (belief_list.json, market_config.yaml) |
| `cli/` | Typer-based CLI interface |

### LangGraph Workflow

Both agent types use LangGraph StateGraph with similar patterns:
- `init_*_dir` -> Check for cached results
- `recompute_*` -> Conditional: skip if cached
- Processing nodes -> Main computation
- `submit_result` -> Save to JSON file

Results are cached in `agents_workspace/factors/` (data agents) and `agents_workspace/reports/` (research agents).

## Configuration

### Environment Setup (.env file)

API keys and sensitive configuration should be stored in a `.env` file:

```bash
# Copy the example file and edit with your keys
cp .env.example .env
```

**Key Environment Variables:**

| Variable | Description |
|----------|-------------|
| `LLM_API_KEY` | Shared API key for all LLM models (llm, llm_thinking, vlm) |
| `LLM_THINKING_API_KEY` | Optional: Separate key for thinking model |
| `VLM_API_KEY` | Optional: Separate key for vision model |
| `TUSHARE_KEY` | Tushare data source API key |
| `BOCHA_KEY` | Bocha AI search API key |
| `SERP_KEY` | SerpAPI (Google Search) key |
| `FMP_KEY` | Financial Modeling Prep API key |
| `FINNHUB_KEY` | Finnhub API key |
| `ALPHA_VANTAGE_KEY` | Alpha Vantage API key (US market) |
| `POLYGON_KEY` | Polygon.io API key (US market) |

Environment variables take precedence over values in `config.yaml`.

### Market Selection

Set via environment variable `CONTEST_TRADE_MARKET`:
- `CN-Stock` (default): Uses `config.yaml`
- `US-Stock`: Uses `config_us.yaml`

### LLM Configuration

Supports multiple providers in `config.yaml`:
```yaml
llm:
  provider: "openai"  # or "gemini", "ollama"
  base_url: "https://api.deepseek.com"
  api_key: null  # Set via LLM_API_KEY in .env
  model_name: "deepseek-chat"
```

**Note:** The `api_key` field in config.yaml can be left as `null`. Set `LLM_API_KEY` in your `.env` file instead.

### Trading Beliefs

Edit `contest_trade/config/belief_list.json` to customize Research Agent analysis strategies. Each belief spawns a separate Research Agent.

### Data Source Configuration

Data agents are configured in `config.yaml` via module paths:
```yaml
data_agents_config:
  - agent_name: "sina_summary_agent"
    data_source_list:
      - "data_source.sina_news_crawl.SinaNewsCrawl"
```

## Tool System

Tools are registered dynamically via module paths defined in `config.yaml`. Use the `@smart_tool` decorator from `tools/tool_utils.py`:

```python
@smart_tool(
    description="Tool description",
    args_schema=InputModel,  # Optional Pydantic model
    max_output_len=4000,
    timeout_seconds=30.0
)
async def my_tool(param: str, trigger_time: str = None):
    return {"success": True, "data": "result"}
```

## Output

Analysis results are saved to:
- `agents_workspace/factors/`: Data analysis outputs
- `agents_workspace/reports/`: Research agent signals
- `agents_workspace/results/`: Final markdown reports
- `agents_workspace/logs/`: Execution logs

## Git Workflow

- PRs target the `dev` branch (not `main`)
- Use Conventional Commits format: `feat:`, `fix:`, `docs:`, etc.