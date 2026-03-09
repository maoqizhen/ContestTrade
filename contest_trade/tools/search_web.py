"""
Search Web Tools
use zhipu (MCP), serpapi and bocha to search web
"""
import sys
import asyncio
import requests
import textwrap
from pathlib import Path
from datetime import datetime, timedelta
from pydantic import BaseModel, Field
from loguru import logger
import json
from config.config import cfg
from tools.tool_utils import smart_tool

# Optional: langchain-mcp-adapters for ZhipuAI MCP
try:
    from langchain_mcp_adapters.client import MultiServerMCPClient
    MCP_ADAPTERS_AVAILABLE = True
except ImportError:
    MCP_ADAPTERS_AVAILABLE = False
    logger.debug("langchain-mcp-adapters not installed. Zhipu MCP search will be unavailable.")


sys.path.append(str(Path(__file__).parent.parent.resolve()))

def ask_bocha(payload: dict, BOCHA_API_KEY: str) -> list:
    """
    Performs a search using the Bocha AI API.
    API Key must be provided as an argument.
    """
    BOCHA_URL = "https://api.bochaai.com/v1/web-search"
    headers = {
        'Authorization': 'Bearer ' + BOCHA_API_KEY,
        'Content-Type': 'application/json'
    }

    start_date = payload.get("start_date")
    end_date = payload.get("end_date")

    try:
        start_formatted = f"{start_date[:4]}-{start_date[4:6]}-{start_date[6:8]}"
        end_formatted = f"{end_date[:4]}-{end_date[4:6]}-{end_date[6:8]}"
        freshness = f"{start_formatted}..{end_formatted}"
    except (TypeError, IndexError):
        logger.error("Bocha search failed: start_date or end_date are missing or malformed in payload.")
        return []

    bocha_payload = {
        "query": payload.get("query", ""),
        "count": payload.get("topk", 3),
        "freshness": freshness
    }

    try:
        response = requests.post(BOCHA_URL, headers=headers, json=bocha_payload, timeout=5)
        response.raise_for_status()  # For non-200 responses

        response_data = response.json()
        web_pages = response_data.get("data", {}).get("webPages", {})
        values = web_pages.get("value", [])

        standardized_results = []
        for item in values[:bocha_payload["count"]]:
            standardized_results.append({
                "title": item.get("name", ""),
                "snippet": item.get("snippet", ""),
                "url": item.get("url", ""),
                "time": item.get("dateLastCrawled", "")[:10]
            })
        return standardized_results

    except requests.exceptions.RequestException as e:
        logger.error(f"Bocha API request failed: {e}")
        return []


def _map_to_recency_filter(start_date: str, end_date: str) -> str:
    """
    Map date range to Zhipu MCP recency_filter parameter.

    Args:
        start_date: Start date in YYYYMMDD format
        end_date: End date in YYYYMMDD format

    Returns:
        One of: "oneDay", "oneWeek", "oneMonth", "oneYear", "noLimit"
    """
    try:
        start_dt = datetime.strptime(start_date, "%Y%m%d")
        end_dt = datetime.strptime(end_date, "%Y%m%d")
        days_diff = (end_dt - start_dt).days

        if days_diff <= 1:
            return "oneDay"
        elif days_diff <= 7:
            return "oneWeek"
        elif days_diff <= 30:
            return "oneMonth"
        elif days_diff <= 365:
            return "oneYear"
        else:
            return "noLimit"
    except (ValueError, TypeError):
        return "noLimit"


async def ask_zhipu(payload: dict, ZHIPU_API_KEY: str) -> list:
    """
    Performs a search using the ZhipuAI Web Search MCP Server.

    Uses langchain-mcp-adapters to call the remote MCP server.

    Args:
        payload: Search payload containing query, topk, start_date, end_date
        ZHIPU_API_KEY: ZhipuAI API key for authentication

    Returns:
        List of standardized search results
    """
    if not MCP_ADAPTERS_AVAILABLE:
        logger.warning("langchain-mcp-adapters not available, skipping Zhipu MCP search")
        return []

    ZHIPU_MCP_URL = "https://open.bigmodel.cn/api/mcp/web_search_prime/mcp"

    try:
        client = MultiServerMCPClient({
            "zhipu": {
                "transport": "http",
                "url": ZHIPU_MCP_URL,
                "headers": {
                    "Authorization": f"Bearer {ZHIPU_API_KEY}"
                }
            }
        })

        tools = await client.get_tools()
        search_tool = next((t for t in tools if t.name == "web_search_prime"), None)

        if not search_tool:
            logger.error("web_search_prime tool not found in Zhipu MCP server")
            return []

        # Map date range to recency filter
        recency_filter = _map_to_recency_filter(
            payload.get("start_date", ""),
            payload.get("end_date", "")
        )

        # Build search arguments
        search_args = {
            "search_query": payload.get("query", ""),
            "search_recency_filter": recency_filter,
            "content_size": "medium",
            "location": "cn"
        }

        logger.debug(f"Calling Zhipu MCP webSearchPrime with args: {search_args}")

        # Invoke the tool
        result = await search_tool.ainvoke(search_args)

        # Parse and standardize results
        # The result format from MCP is typically: [{'type': 'text', 'text': '[...]'}]
        standardized_results = []

        logger.debug(f"Zhipu MCP raw result type: {type(result)}")

        # Handle MCP response format: list of content blocks
        if isinstance(result, list):
            # Extract text content from MCP response
            text_content = ""
            for item in result:
                if isinstance(item, dict) and item.get("type") == "text":
                    text_content = item.get("text", "")
                    break

            if text_content:
                try:
                    # Parse the JSON string inside the text field
                    search_results = json.loads(text_content)
                    logger.debug(f"First parse result type: {type(search_results)}")

                    # Handle double-encoded JSON: the text might be '"[...]"' instead of '[...]'
                    if isinstance(search_results, str):
                        logger.debug("Detected double-encoded JSON, parsing again...")
                        search_results = json.loads(search_results)

                    if not isinstance(search_results, list):
                        logger.warning(f"Unexpected search_results type after parsing: {type(search_results)}")
                        logger.debug(f"Content: {str(search_results)[:300]}")
                        return []

                    logger.debug(f"Parsed {len(search_results)} search results from Zhipu MCP")

                    # Debug: log first result structure
                    if search_results:
                        logger.debug(f"First result type: {type(search_results[0])}")
                        if isinstance(search_results[0], dict):
                            logger.debug(f"First result keys: {search_results[0].keys()}")
                        logger.debug(f"First result sample: {str(search_results[0])[:200]}")

                except json.JSONDecodeError as e:
                    logger.warning(f"Failed to parse Zhipu MCP result as JSON: {e}")
                    logger.debug(f"Raw text content: {text_content[:500]}")
                    return []
            else:
                logger.warning("No text content found in Zhipu MCP response")
                return []

            # Standardize the search results
            for item in search_results[:payload.get("topk", 3)]:
                if isinstance(item, dict):
                    standardized_results.append({
                        "title": item.get("title", ""),
                        "snippet": item.get("content", "") or item.get("snippet", "") or item.get("summary", ""),
                        "url": item.get("link", "") or item.get("url", ""),
                        "time": item.get("date", "") or item.get("time", "")[:10] if item.get("date") or item.get("time") else ""
                    })
                else:
                    logger.debug(f"Skipping non-dict item: {type(item)}")
        elif isinstance(result, str):
            # Fallback: try to parse as JSON directly
            try:
                search_results = json.loads(result)
                for item in search_results[:payload.get("topk", 3)]:
                    if isinstance(item, dict):
                        standardized_results.append({
                            "title": item.get("title", ""),
                            "snippet": item.get("content", "") or item.get("snippet", "") or item.get("summary", ""),
                            "url": item.get("link", "") or item.get("url", ""),
                            "time": item.get("date", "") or item.get("time", "")[:10] if item.get("date") or item.get("time") else ""
                        })
            except json.JSONDecodeError:
                logger.warning(f"Failed to parse Zhipu MCP result as JSON: {result[:200]}")
                return []
        else:
            logger.warning(f"Unexpected result type from Zhipu MCP: {type(result)}")
            return []

        return standardized_results

    except Exception as e:
        logger.error(f"Zhipu MCP search failed: {e}")
        return []


def ask_google(payload: dict, SERP_API_KEY: str) -> list:
    """
    Performs a search using the SerpAPI (Google Search).
    API Key must be provided as an argument.
    """
    SERP_URL = "https://google.serper.dev/search"

    try:
        start_date = payload.get("start_date")
        end_date = payload.get("end_date")
        headers = {
            "X-API-KEY": SERP_API_KEY,
            'Content-Type': 'application/json'
        }
        params = {
            "q": payload.get("query", ""),
            "num": min(payload.get("topk", 3), 10), "gl": "cn", "hl": "zh-cn"
        }

        if start_date and end_date:
            start_formatted = f"{int(start_date[4:6])}/{int(start_date[6:8])}/{start_date[:4]}"
            end_formatted = f"{int(end_date[4:6])}/{int(end_date[6:8])}/{end_date[:4]}"
            params["tbs"] = f"cdr:1,cd_min:{start_formatted},cd_max:{end_formatted}"

        payload = json.dumps(params)
        response = requests.request("POST", SERP_URL, headers=headers, data=payload)
        response.raise_for_status()
        data = response.json()

        standardized_results = []
        organic_results = data.get("organic", [])
        for item in organic_results[:params["num"]]:
            standardized_results.append({
                "title": item.get("title", ""), 
                "snippet": item.get("snippet", ""),
                "url": item.get("link", ""), 
                "time": item.get("date", "")
            })
        
        print(standardized_results)
        return standardized_results
    except requests.exceptions.RequestException as e:
        logger.error(f"SerpAPI request failed: {e}")
        return []



def build_search_result_context(results: list) -> str:
    """Formats a list of search results into a single string context."""
    if not results: return ""
    SearchResultFormat = textwrap.dedent("""
    <search_result id={id}>
    <title>{title}</title>
    <time>{time}</time>
    <url>{url}</url>
    <summary>{summary}</summary>
    </search_result>
    """)
    result_context = [
        SearchResultFormat.format(
            id=idx + 1, title=res.get('title', 'N/A'),
            summary=res.get('snippet', 'N/A'), url=res.get('url', 'N/A'),
            time=res.get('time', 'N/A')
        ) for idx, res in enumerate(results)
    ]
    return "\n".join(result_context)


class SearchWebInput(BaseModel):
    query: str = Field(description="The search keywords, separate with empty space. Simple specific keywords. No more than 3 keywords.")
    topk: int = Field(default=3, description="The number of top results to return, default is 3")
    trigger_time: str = Field(description="The trigger time of the search. Format: YYYY-MM-DD HH:MM:SS.")


@smart_tool(
    description="Searches information from the web based on a query and returns a list of results up to the specified limit.",
    args_schema=SearchWebInput,
    max_output_len=2000,
    timeout_seconds=10.0
)
async def search_web(query: str, topk: int = 3, trigger_time: str = None):
    """
    Main tool function that orchestrates the search process with a fallback mechanism.
    This tool's signature is compatible with the Pydantic model for LangChain.
    """
    if not trigger_time:
        logger.error("Search failed: 'trigger_time' is a mandatory parameter for this tool.")
        return ""

    trigger_date = trigger_time.split(" ")[0].replace("-", "")
    start_time = (datetime.strptime(trigger_date, "%Y%m%d") - timedelta(days=30)).strftime("%Y%m%d")
    end_time = (datetime.strptime(trigger_date, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")

    payload = {
        "query": query, "topk": min(topk, 20),
        "start_date": start_time, "end_date": end_time
    }

    response = []
    zhipu_api_key = cfg.zhipu_key
    serp_api_key = cfg.serp_key
    bocha_api_key = cfg.bocha_key

    if not zhipu_api_key and not serp_api_key and not bocha_api_key:
        logger.warning("No search API keys (ZHIPU_KEY, SERP_KEY, BOCHA_KEY) are configured.")
        return ""

    # Priority 1: Try Zhipu MCP Search
    if zhipu_api_key and MCP_ADAPTERS_AVAILABLE:
        logger.info(f"Attempting search with Zhipu (MCP) for query: '{query}'")
        response = await ask_zhipu(payload, zhipu_api_key)

    # Priority 2: Fallback to Google Search
    if not response and serp_api_key:
        logger.warning("Zhipu MCP search failed or was not configured. Falling back to Google (SerpAPI).")
        logger.info(f"Attempting search with Google (SerpAPI) for query: '{query}'")
        response = ask_google(payload, serp_api_key)

    # Priority 3: Fallback to Bocha if all else fails
    if not response and bocha_api_key:
        logger.warning("Google search failed or was not configured. Falling back to Bocha AI.")
        logger.info(f"Attempting search with Bocha AI for query: '{query}'")
        response = ask_bocha(payload, bocha_api_key)

    if not response:
        logger.warning("All configured search providers failed to return results.")
        return ""

    logger.info(f"Search successful. Returning {len(response)} results.")
    return build_search_result_context(response)

if __name__ == "__main__":
    result = asyncio.run(search_web.ainvoke({"query": "最近电影", "topk": 3, "trigger_time": "2025-01-09 15:00:00"}))
    print(result)
