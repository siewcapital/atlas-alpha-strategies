#!/usr/bin/env python3
"""
PAFI Strategy Runner

CLI interface for running the Passive-Aggressive Flow Imbalance strategy
in backtest, paper trading, or live trading modes.
"""

import argparse
import yaml
import sys
import logging
from datetime import datetime, timedelta
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from src.strategy import PAFIStrategy
from src.signal_generator import SignalGenerator
from src.risk_manager import RiskManager
from backtest.backtest import PAFIBacktester
from backtest.data_loader import PAFIDataGenerator

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def load_config(config_path: str) -> dict:
    """Load configuration from YAML file"""
    with open(config_path, 'r') as f:
        return yaml.safe_load(f)


def run_backtest(args):
    """Run backtest mode"""
    logger.info("=" * 60)
    logger.info("PAFI STRATEGY BACKTEST")
    logger.info("=" * 60)
    
    # Load config
    config = load_config(args.config)
    strategy_config = config.get('strategy', {})
    
    # Parse dates
    start_date = datetime.strptime(args.start, '%Y-%m-%d')
    end_date = datetime.strptime(args.end, '%Y-%m-%d')
    
    logger.info(f"Backtest period: {start_date.date()} to {end_date.date()}")
    
    # Generate synthetic data
    logger.info("Generating synthetic data with PAFI dynamics...")
    data_config = {
        'drift': 0.0001,
        'volatility': 0.02,
        'passive_ratio': 0.7,
        'ticks_per_minute': 60
    }
    
    data_generator = PAFIDataGenerator(data_config)
    tick_data, price_data = data_generator.generate(
        start_date=start_date,
        end_date=end_date,
        initial_price=args.initial_price
    )
    
    logger.info(f"Generated {len(tick_data):,} ticks, {len(price_data):,} bars")
    
    # Initialize backtester
    execution_config = config.get('execution', {})
    backtester = PAFIBacktester(strategy_config, execution_config)
    
    # Load data and run
    backtester.load_data(tick_data, price_data)
    results = backtester.run_backtest(
        initial_equity=args.equity,
        start_date=start_date,
        end_date=end_date
    )
    
    # Generate and print report
    report = backtester.generate_report(results)
    print("\n" + report)
    
    # Save results
    if args.output:
        import json
        output_data = {
            'config': config,
            'results': {
                'total_return': results['total_return'],
                'sharpe_ratio': results['sharpe_ratio'],
                'max_drawdown': results['max_drawdown'],
                'total_trades': results['total_trades'],
                'win_rate': results['win_rate'],
                'profit_factor': results['profit_factor']
            }
        }
        with open(args.output, 'w') as f:
            json.dump(output_data, f, indent=2, default=str)
        logger.info(f"Results saved to {args.output}")
    
    return results


def run_paper(args):
    """Run paper trading mode"""
    logger.info("=" * 60)
    logger.info("PAFI STRATEGY PAPER TRADING")
    logger.info("=" * 60)
    
    config = load_config(args.config)
    
    logger.info("Paper trading mode - no real orders will be placed")
    logger.info("Connecting to exchange: {}".format(args.exchange))
    
    # TODO: Implement paper trading connector
    logger.warning("Paper trading not yet implemented")
    
    return None


def run_live(args):
    """Run live trading mode"""
    logger.info("=" * 60)
    logger.info("PAFI STRATEGY LIVE TRADING")
    logger.info("=" * 60)
    
    config = load_config(args.config)
    
    logger.critical("⚠️  LIVE TRADING MODE ⚠️")
    logger.critical("Real orders will be placed!")
    
    # Safety confirmation
    if not args.force:
        confirm = input("Type 'YES' to confirm live trading: ")
        if confirm != 'YES':
            logger.info("Live trading cancelled")
            return None
    
    # TODO: Implement live trading connector
    logger.warning("Live trading not yet implemented")
    
    return None


def run_tests():
    """Run unit tests"""
    import subprocess
    
    logger.info("Running unit tests...")
    result = subprocess.run(
        ['python', '-m', 'pytest', 'tests/test_strategy.py', '-v'],
        capture_output=False
    )
    
    return result.returncode == 0


def main():
    parser = argparse.ArgumentParser(
        description='PAFI Strategy Runner',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Run backtest
  python run.py --mode backtest --config config/params.yaml --start 2024-01-01 --end 2024-03-01

  # Run paper trading
  python run.py --mode paper --config config/params.yaml --exchange binance

  # Run unit tests
  python run.py --mode test
        """
    )
    
    parser.add_argument(
        '--mode',
        choices=['backtest', 'paper', 'live', 'test'],
        required=True,
        help='Operation mode'
    )
    
    parser.add_argument(
        '--config',
        default='config/params.yaml',
        help='Path to configuration file'
    )
    
    # Backtest arguments
    parser.add_argument(
        '--start',
        help='Backtest start date (YYYY-MM-DD)'
    )
    parser.add_argument(
        '--end',
        help='Backtest end date (YYYY-MM-DD)'
    )
    parser.add_argument(
        '--equity',
        type=float,
        default=100000.0,
        help='Initial equity for backtest'
    )
    parser.add_argument(
        '--initial-price',
        type=float,
        default=50000.0,
        help='Initial price for synthetic data'
    )
    parser.add_argument(
        '--output',
        help='Output file for backtest results (JSON)'
    )
    
    # Trading arguments
    parser.add_argument(
        '--exchange',
        choices=['binance', 'bybit', 'okx'],
        help='Exchange for paper/live trading'
    )
    
    parser.add_argument(
        '--force',
        action='store_true',
        help='Skip confirmation for live trading'
    )
    
    args = parser.parse_args()
    
    # Route to appropriate handler
    if args.mode == 'backtest':
        if not args.start or not args.end:
            parser.error('--start and --end required for backtest mode')
        run_backtest(args)
    
    elif args.mode == 'paper':
        if not args.exchange:
            parser.error('--exchange required for paper mode')
        run_paper(args)
    
    elif args.mode == 'live':
        if not args.exchange:
            parser.error('--exchange required for live mode')
        run_live(args)
    
    elif args.mode == 'test':
        success = run_tests()
        sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()
