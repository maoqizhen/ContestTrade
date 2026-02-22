"""
Update market manager cache files from Tushare API.

This script updates the following cache files:
- stock_basic_cache.json: Basic A-share stock information
- trade_calendar.json: A-share trading calendar (20240101 to 20281231)
- csi300_components_cache.json: CSI 300 index components
- csi500_components_cache.json: CSI 500 index components
- csi1000_components_cache.json: CSI 1000 index components
- namechange_data.json: Historical stock name mappings
"""
import json
import tushare as ts
from pathlib import Path
from datetime import datetime
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TimeRemainingColumn
import sys

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from contest_trade.config.config import cfg

console = Console()

# Cache directory
CACHE_DIR = Path(__file__).parent / "market_manager"


def get_tushare_pro():
    """Initialize and return Tushare Pro API instance."""
    token = cfg.tushare_key
    if not token or token.strip() == "YOUR_TUSHARE_KEY":
        console.print("[red]Error: TUSHARE_KEY not configured![/red]")
        console.print("Please set TUSHARE_KEY in your .env file or config.yaml")
        raise ValueError("TUSHARE_KEY not configured")
    ts.set_token(token)
    return ts.pro_api(token)


def update_stock_basic_cache(pro, cache_dir):
    """Update stock_basic_cache.json with all A-share stocks (including delisted)."""
    cache_file = cache_dir / "stock_basic_cache.json"

    console.print("\n[cyan]Updating stock_basic_cache.json...[/cyan]")

    try:
        df = pro.stock_basic(
            exchange="SSE,SZSE,BJSE",
            fields='ts_code,symbol,name,area,industry,list_date,list_status,fullname'
        )

        # Convert to list of dicts for JSON serialization
        data = df.to_dict(orient='records')

        with open(cache_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        console.print(f"[green]✓ stock_basic_cache.json updated ({len(data)} stocks)[/green]")
        return data

    except Exception as e:
        console.print(f"[red]✗ Failed to update stock_basic_cache.json: {e}[/red]")
        raise


def update_trade_calendar_cache(pro, cache_dir):
    """Update trade_calendar.json with A-share trading calendar (20240101 to 20281231)."""
    cache_file = cache_dir / "trade_calendar.json"

    console.print("\n[cyan]Updating trade_calendar.json...[/cyan]")

    try:
        df = pro.trade_cal(
            exchange="SSE",
            start_date="20240101",
            end_date="20281231"
        )

        # Filter for trading days only
        trade_dates = df[df["is_open"] == 1]["cal_date"].astype(str).sort_values().tolist()

        # Build the JSON structure
        data = {
            "description": "A股交易日历缓存文件（简化版，所有市场共用）",
            "generated_by": "Tushare pro.trade_cal()",
            "last_updated": datetime.now().strftime("%Y-%m-%d"),
            "date_range": "20240101 ~ 20281231",
            "trade_dates": trade_dates
        }

        with open(cache_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        console.print(f"[green]✓ trade_calendar.json updated ({len(trade_dates)} trading days)[/green]")
        return data

    except Exception as e:
        console.print(f"[red]✗ Failed to update trade_calendar.json: {e}[/red]")
        raise


def calculate_index_date_range():
    """
    Calculate dynamic date range for index_weight API.
    Returns (start_date, end_date) in YYYYMMDD format.

    start_date = last month start
    end_date = current month start
    """
    now = datetime.now()
    current_year = now.year
    current_month = now.month

    # Calculate last month
    if current_month == 1:
        last_month_year = current_year - 1
        last_month = 12
    else:
        last_month_year = current_year
        last_month = current_month - 1

    start_date = f"{last_month_year}{last_month:02d}01"
    end_date = f"{current_year}{current_month:02d}01"

    return start_date, end_date


def update_index_components_cache(pro, cache_dir):
    """Update CSI 300/500/1000 component caches."""
    index_configs = [
        ("000300.SH", "csi300_components_cache.json", "CSI 300"),
        ("000905.SH", "csi500_components_cache.json", "CSI 500"),
        ("000852.SH", "csi1000_components_cache.json", "CSI 1000"),
    ]

    start_date, end_date = calculate_index_date_range()

    console.print(f"\n[cyan]Updating index components caches...[/cyan]")
    console.print(f"  Date range: {start_date} to {end_date}")

    for index_code, filename, index_name in index_configs:
        cache_file = cache_dir / filename

        try:
            df = pro.index_weight(
                index_code=index_code,
                start_date=start_date,
                end_date=end_date
            )

            if df.empty:
                console.print(f"[yellow]⚠ No data for {index_name}, trying wider range...[/yellow]")
                # Try last 3 months as fallback
                fallback_start = f"{datetime.now().year - (1 if datetime.now().month <= 3 else 0)}{(datetime.now().month - 3) % 12 or 12:02d}01"
                df = pro.index_weight(
                    index_code=index_code,
                    start_date=fallback_start,
                    end_date=end_date
                )

            # Get the latest entry by trade_date
            latest_trade_date = df['trade_date'].max()
            latest_df = df[df['trade_date'] == latest_trade_date].copy()

            # Convert to list of dicts
            data = latest_df.to_dict(orient='records')

            with open(cache_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            console.print(f"[green]✓ {filename} updated ({len(data)} components, trade_date={latest_trade_date})[/green]")

        except Exception as e:
            console.print(f"[red]✗ Failed to update {filename}: {e}[/red]")
            raise


def update_namechange_cache(pro, cache_dir):
    """
    Update namechange_data.json with historical stock name mappings.
    NOTE: ts_code is NOT mandatory - we can get all name changes in one API call!
    """
    cache_file = cache_dir / "namechange_data.json"

    console.print("\n[cyan]Updating namechange_data.json...[/cyan]")

    try:
        # Single API call - no ts_code parameter needed!
        df = pro.namechange(
            fields='ts_code,name,start_date,end_date,change_reason'
        )

        # Build name-to-code mapping dictionary
        name2code = {}

        # Group by ts_code and collect all names
        for ts_code in df['ts_code'].unique():
            code_df = df[df['ts_code'] == ts_code]
            names = code_df['name'].dropna().unique().tolist()
            for name in names:
                name2code[name] = ts_code

        with open(cache_file, 'w', encoding='utf-8') as f:
            json.dump(name2code, f, ensure_ascii=False, indent=2)

        console.print(f"[green]✓ namechange_data.json updated ({len(name2code)} name mappings)[/green]")
        return name2code

    except Exception as e:
        console.print(f"[red]✗ Failed to update namechange_data.json: {e}[/red]")
        raise


def main():
    """Main entry point for updating all cache files."""
    console.print("[bold blue]ContestTrade Cache Update[/bold blue]")
    console.print("=" * 50)

    # Ensure cache directory exists
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    try:
        # Initialize Tushare Pro API
        console.print("\n[yellow]Initializing Tushare Pro API...[/yellow]")
        pro = get_tushare_pro()
        console.print("[green]✓ Tushare Pro API initialized[/green]")

        # Update all cache files
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
            TimeRemainingColumn(),
            console=console
        ) as progress:

            # Create overall progress task
            overall_task = progress.add_task("[cyan]Updating cache files...", total=6)

            # Update stock_basic_cache
            progress.update(overall_task, description="Updating stock_basic_cache...")
            update_stock_basic_cache(pro, CACHE_DIR)
            progress.advance(overall_task)

            # Update trade_calendar
            progress.update(overall_task, description="Updating trade_calendar...")
            update_trade_calendar_cache(pro, CACHE_DIR)
            progress.advance(overall_task)

            # Update index components
            progress.update(overall_task, description="Updating CSI 300 components...")
            # update_index_components_cache handles all three indices
            update_index_components_cache(pro, CACHE_DIR)
            progress.advance(overall_task)  # CSI 300
            progress.advance(overall_task)  # CSI 500
            progress.advance(overall_task)  # CSI 1000

            # Update namechange
            progress.update(overall_task, description="Updating namechange_data...")
            update_namechange_cache(pro, CACHE_DIR)
            progress.advance(overall_task)

        console.print("\n[bold green]✓ All cache files updated successfully![/bold green]")
        console.print(f"\nCache directory: {CACHE_DIR}")

        # List updated files
        console.print("\n[bold]Updated files:[/bold]")
        for f in CACHE_DIR.glob("*.json"):
            if f.name != "us_stock_basic_cache.json":  # Skip US stock cache
                size = f.stat().st_size
                console.print(f"  - {f.name} ({size:,} bytes)")

    except Exception as e:
        console.print(f"\n[bold red]✗ Cache update failed: {e}[/bold red]")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
