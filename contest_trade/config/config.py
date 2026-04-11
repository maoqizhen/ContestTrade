"""
config module for trade agent
"""
from pathlib import Path
from typing import Optional
import yaml
import os
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).parent.parent.resolve()

# Load .env file from project root
env_path = PROJECT_ROOT.parent / ".env"
load_dotenv(env_path)


def _get_env_or_config(env_var: str, config_value: Optional[str] = None) -> Optional[str]:
    """
    Get value from environment variable with fallback to config value.

    Args:
        env_var: Name of the environment variable
        config_value: Value from YAML config (fallback)

    Returns:
        Environment variable value if set and non-empty, otherwise config_value
    """
    env_value = os.environ.get(env_var)
    if env_value is not None and env_value.strip() != "":
        return env_value
    return config_value


class ProjectConfig:
    # Type hints for dynamically loaded attributes
    llm: dict
    llm_thinking: dict
    vlm: dict
    tushare_key: str
    bocha_key: str
    serp_key: str
    fmp_key: str
    finnhub_key: str
    alpha_vantage_key: str
    polygon_key: str
    zhipu_key: str
    data_agents_config: list
    research_agent_config: dict
    market_config_file: str
    system_language: str
    researcher_contest_config: dict
    market_type: str

    def __init__(self) -> None:
        # Get market type from environment variable, default to CN-Stock
        market_type = os.environ.get('CONTEST_TRADE_MARKET', 'CN-Stock')

        # Choose config file based on market type
        if market_type == 'US-Stock':
            config_filename = "config_us.yaml"
        else:
            config_filename = "config.yaml"

        yaml_path = PROJECT_ROOT.parent / config_filename
        print(f"Loading config from: {yaml_path} (Market: {market_type})")

        with open(yaml_path, "r", encoding="utf-8") as fr:
            config = yaml.load(fr, Loader=yaml.FullLoader)
        for k in config:
            setattr(self, k, config[k])

        # Store the market type for reference
        self.market_type = market_type

        # Override with environment variables for API keys
        self._load_env_overrides()

    def _load_env_overrides(self) -> None:
        """Load environment variable overrides for sensitive configuration."""
        # Data source API keys
        self.tushare_key = _get_env_or_config("TUSHARE_KEY", self.tushare_key) or ""
        self.bocha_key = _get_env_or_config("BOCHA_KEY", self.bocha_key) or ""
        self.serp_key = _get_env_or_config("SERP_KEY", self.serp_key) or ""
        self.fmp_key = _get_env_or_config("FMP_KEY", self.fmp_key) or ""
        self.finnhub_key = _get_env_or_config("FINNHUB_KEY", self.finnhub_key) or ""
        self.alpha_vantage_key = _get_env_or_config("ALPHA_VANTAGE_KEY", getattr(self, 'alpha_vantage_key', None)) or ""
        self.polygon_key = _get_env_or_config("POLYGON_KEY", getattr(self, 'polygon_key', None)) or ""
        self.zhipu_key = _get_env_or_config("ZHIPU_KEY", getattr(self, 'zhipu_key', None)) or ""

        # Email configuration
        self.email_sender = os.environ.get("EMAIL_SENDER")
        self.email_password = os.environ.get("EMAIL_PASSWORD")
        self.email_sender_name = os.environ.get("EMAIL_SENDER_NAME", "ContestTrade")
        self.email_receivers = [
            e.strip() for e in os.environ.get("EMAIL_RECEIVERS", "").split(",") if e.strip()
        ]

        # LLM API keys - use shared LLM_API_KEY as default
        shared_llm_key = os.environ.get("LLM_API_KEY")

        if hasattr(self, 'llm') and self.llm:
            api_key = _get_env_or_config("LLM_API_KEY", self.llm.get("api_key"))
            self.llm["api_key"] = api_key

        if hasattr(self, 'llm_thinking') and self.llm_thinking:
            # Prefer LLM_THINKING_API_KEY, then LLM_API_KEY, then config value
            thinking_key = os.environ.get("LLM_THINKING_API_KEY") or shared_llm_key or self.llm_thinking.get("api_key")
            self.llm_thinking["api_key"] = thinking_key

        if hasattr(self, 'vlm') and self.vlm:
            # Prefer VLM_API_KEY, then LLM_API_KEY, then config value
            vlm_key = os.environ.get("VLM_API_KEY") or shared_llm_key or self.vlm.get("api_key")
            self.vlm["api_key"] = vlm_key

cfg = ProjectConfig()

if __name__ == "__main__":
    print(f"Market Type: {cfg.market_type}")
    print(f"Data Agents Config: {cfg.data_agents_config}")
    print(f"Research Agent Config: {cfg.research_agent_config}")
    print(f"Market Config File: {cfg.market_config_file}")
    print(f"System Language: {cfg.system_language}")
    print(f"LLM Config: {cfg.llm}")
    print(f"Available attributes: {[attr for attr in dir(cfg) if not attr.startswith('_')]}")