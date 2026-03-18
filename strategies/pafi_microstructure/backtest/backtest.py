"""
Backtesting Engine for PAFI Strategy

Event-driven backtesting with realistic execution simulation.
Models latency, slippage, and market impact.
"""

import numpy as np
import pandas as pd
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
import logging

from src.strategy import PAFIStrategy, SignalDirection, Trade, FlowMetrics
from src.signal_generator import SignalGenerator, create_default_config
from src.risk_manager import RiskManager, create_default_risk_config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class OrderType(Enum):
    MARKET = "market"
    LIMIT = "limit"


@dataclass
class Order:
    """Order object for backtesting"""
    timestamp: datetime
    order_type: OrderType
    direction: str  # 'buy' or 'sell'
    size: float
    price: Optional[float] = None  # For limit orders
    filled: bool = False
    fill_price: Optional[float] = None
    fill_time: Optional[datetime] = None


class ExecutionSimulator:
    """
    Simulates order execution with realistic market impact and slippage.
    """
    
    def __init__(self, config: Dict):
        self.base_latency_ms = config.get('base_latency_ms', 100)
        self.slippage_model = config.get('slippage_model', 'linear')
        self.maker_fee = config.get('maker_fee', 0.0002)
        self.taker_fee = config.get('taker_fee', 0.0005)
        
        # Market impact parameters
        self.impact_coefficient = config.get('impact_coefficient', 0.1)
        self.impact_exponent = config.get('impact_exponent', 0.5)
    
    def simulate_market_order(self,
                              timestamp: datetime,
                              direction: str,
                              size: float,
                              current_price: float,
                              recent_volume: float,
                              volatility: float) -> Order:
        """
        Simulate market order execution.
        
        Models:
        1. Latency delay
        2. Slippage based on order size vs volume
        3. Market impact
        """
        # Calculate slippage
        if recent_volume > 0:
            size_ratio = size / recent_volume
        else:
            size_ratio = 0.01
        
        # Market impact formula: impact = coefficient * size^exponent * volatility
        impact = self.impact_coefficient * (size_ratio ** self.impact_exponent) * (volatility * 100)
        
        # Add random slippage component
        random_slippage = np.random.normal(0, volatility * 0.1)
        
        total_slippage = impact + random_slippage
        
        # Apply to price
        if direction == 'buy':
            fill_price = current_price * (1 + total_slippage)
        else:  # sell
            fill_price = current_price * (1 - total_slippage)
        
        # Simulate latency
        latency = timedelta(milliseconds=self.base_latency_ms + np.random.exponential(50))
        fill_time = timestamp + latency
        
        return Order(
            timestamp=timestamp,
            order_type=OrderType.MARKET,
            direction=direction,
            size=size,
            filled=True,
            fill_price=fill_price,
            fill_time=fill_time
        )
    
    def calculate_fees(self, size: float, price: float, order_type: OrderType) -> float:
        """Calculate trading fees"""
        notional = size * price
        if order_type == OrderType.MARKET:
            return notional * self.taker_fee
        else:
            return notional * self.maker_fee


class PAFIBacktester:
    """
    Event-driven backtester for PAFI strategy.
    
    Features:
    - Realistic execution simulation
    - Tick-level data processing
    - Performance analytics
    - Trade-by-trade reporting
    """
    
    def __init__(self, strategy_config: Dict, execution_config: Dict):
        self.strategy = PAFIStrategy(strategy_config)
        self.signal_generator = SignalGenerator(create_default_config())
        self.risk_manager = RiskManager(create_default_risk_config())
        self.execution = ExecutionSimulator(execution_config)
        
        # State
        self.equity = 0.0
        self.initial_equity = 0.0
        self.current_position = None
        self.trades: List[Trade] = []
        self.equity_curve: List[Tuple[datetime, float]] = []
        
        # Data
        self.tick_data: pd.DataFrame = pd.DataFrame()
        self.price_data: pd.DataFrame = pd.DataFrame()
        
    def load_data(self, 
                  tick_data: pd.DataFrame,
                  price_data: pd.DataFrame):
        """
        Load historical data for backtesting.
        
        Args:
            tick_data: DataFrame with tick-level data
            price_data: DataFrame with OHLCV price data
        """
        self.tick_data = tick_data.copy()
        self.price_data = price_data.copy()
        
        # Ensure timestamps are datetime
        self.tick_data['timestamp'] = pd.to_datetime(self.tick_data['timestamp'])
        self.price_data['timestamp'] = pd.to_datetime(self.price_data['timestamp'])
        
        logger.info(f"Loaded {len(tick_data)} ticks and {len(price_data)} bars")
    
    def run_backtest(self, 
                    initial_equity: float = 100000.0,
                    start_date: Optional[datetime] = None,
                    end_date: Optional[datetime] = None) -> Dict:
        """
        Run the backtest.
        
        Args:
            initial_equity: Starting capital
            start_date: Backtest start date (optional)
            end_date: Backtest end date (optional)
        
        Returns:
            Backtest results dictionary
        """
        self.equity = initial_equity
        self.initial_equity = initial_equity
        self.risk_manager.initialize(initial_equity)
        
        logger.info(f"Starting backtest with ${initial_equity:,.2f}")
        
        # Filter data by date if specified
        price_data = self.price_data.copy()
        if start_date:
            price_data = price_data[price_data['timestamp'] >= start_date]
        if end_date:
            price_data = price_data[price_data['timestamp'] <= end_date]
        
        if price_data.empty:
            logger.error("No data available for backtest period")
            return {}
        
        # Process each price bar
        for idx in range(50, len(price_data)):
            current_bar = price_data.iloc[idx]
            timestamp = current_bar['timestamp']
            current_price = current_bar['close']
            
            # Get relevant tick data
            window_start = timestamp - pd.Timedelta(minutes=5)
            recent_ticks = self.tick_data[
                (self.tick_data['timestamp'] >= window_start) &
                (self.tick_data['timestamp'] <= timestamp)
            ].copy()
            
            # Get recent price data for indicators
            recent_prices = price_data.iloc[max(0, idx-50):idx+1].copy()
            
            # Check for exit if in position
            if self.strategy.position is not None:
                self._check_exit(timestamp, current_price, recent_ticks)
            
            # Generate signal
            signal = self.signal_generator.generate_signal(
                recent_ticks, recent_prices, current_position=None
            )
            
            # Enter position if signal and not already in position
            if signal is not None and self.strategy.position is None:
                self._enter_position(signal, timestamp, current_price, recent_ticks)
            
            # Record equity
            self.equity_curve.append((timestamp, self.equity))
            
            # Daily reset
            if idx > 0:
                prev_time = price_data.iloc[idx-1]['timestamp']
                if timestamp.day != prev_time.day:
                    self.risk_manager.reset_daily_stats(timestamp)
        
        # Close any open position at end
        if self.strategy.position is not None:
            final_price = price_data['close'].iloc[-1]
            final_time = price_data['timestamp'].iloc[-1]
            self._exit_position(final_time, final_price, "end_of_data")
        
        # Compile results
        return self._compile_results()
    
    def _enter_position(self, 
                       signal,
                       timestamp: datetime,
                       current_price: float,
                       recent_ticks: pd.DataFrame):
        """Enter a new position"""
        # Calculate position size
        position_size, allowed = self.risk_manager.calculate_position_size(
            signal_confidence=signal.confidence,
            signal_strength=signal.strength,
            current_volatility=0.02,  # Simplified
            stop_loss_distance=0.015
        )
        
        if not allowed or position_size <= 0:
            return
        
        # Determine direction
        if signal.type.value == 'entry_long':
            direction = 'buy'
            signal_dir = SignalDirection.LONG
        else:
            direction = 'sell'
            signal_dir = SignalDirection.SHORT
        
        # Simulate execution
        recent_volume = recent_ticks['size'].sum() if not recent_ticks.empty else 1000
        order = self.execution.simulate_market_order(
            timestamp=timestamp,
            direction=direction,
            size=position_size,
            current_price=current_price,
            recent_volume=recent_volume,
            volatility=0.02
        )
        
        # Calculate fees
        fees = self.execution.calculate_fees(
            position_size, order.fill_price, OrderType.MARKET
        )
        
        # Update equity
        self.equity -= fees
        
        # Create position in strategy
        metrics = FlowMetrics(
            timestamp=timestamp,
            passive_bid_volume=signal.passive_imbalance * 1000,
            passive_ask_volume=(1 - signal.passive_imbalance) * 1000,
            aggressive_buy_volume=signal.aggressive_imbalance * 1000,
            aggressive_sell_volume=(1 - signal.aggressive_imbalance) * 1000
        )
        
        position = self.strategy.enter_position({
            'timestamp': timestamp,
            'direction': signal_dir,
            'entry_price': order.fill_price,
            'position_size': position_size,
            'metrics': metrics,
            'regime': signal.regime
        })
        
        logger.info(f"Entered {direction} position: {position_size:.4f} @ {order.fill_price:.2f}")
    
    def _check_exit(self,
                   timestamp: datetime,
                   current_price: float,
                   recent_ticks: pd.DataFrame):
        """Check if position should be closed"""
        metrics = FlowMetrics(timestamp=timestamp)
        if not recent_ticks.empty:
            metrics.passive_bid_volume = len(recent_ticks[recent_ticks['side'] == 'buy'])
            metrics.passive_ask_volume = len(recent_ticks[recent_ticks['side'] == 'sell'])
        
        reason = self.strategy.check_exit_conditions(current_price, timestamp, metrics)
        
        if reason:
            self._exit_position(timestamp, current_price, reason)
    
    def _exit_position(self,
                      timestamp: datetime,
                      current_price: float,
                      reason: str):
        """Exit current position"""
        if self.strategy.position is None:
            return
        
        # Determine direction
        direction = 'sell' if self.strategy.position.direction == SignalDirection.LONG else 'buy'
        
        # Simulate execution
        recent_volume = 1000  # Simplified
        order = self.execution.simulate_market_order(
            timestamp=timestamp,
            direction=direction,
            size=self.strategy.position.size,
            current_price=current_price,
            recent_volume=recent_volume,
            volatility=0.02
        )
        
        # Calculate fees
        fees = self.execution.calculate_fees(
            self.strategy.position.size, order.fill_price, OrderType.MARKET
        )
        
        # Close position in strategy
        trade = self.strategy.exit_position(order.fill_price, timestamp, reason)
        
        # Update equity
        self.equity += trade.pnl - fees
        self.equity = max(0, self.equity)  # Prevent negative equity
        
        # Update risk manager
        self.risk_manager.update_equity(self.equity, timestamp)
        
        # Record trade
        self.trades.append(trade)
        
        logger.info(f"Exited position: PnL=${trade.pnl:.2f}, reason={reason}")
    
    def _compile_results(self) -> Dict:
        """Compile backtest results"""
        if not self.trades:
            return {
                'total_return': 0.0,
                'sharpe_ratio': 0.0,
                'max_drawdown': 0.0,
                'total_trades': 0,
                'win_rate': 0.0,
                'profit_factor': 0.0
            }
        
        # Calculate metrics
        total_pnl = sum(t.pnl for t in self.trades)
        total_return = total_pnl / self.initial_equity
        
        wins = [t for t in self.trades if t.pnl > 0]
        losses = [t for t in self.trades if t.pnl <= 0]
        
        win_rate = len(wins) / len(self.trades) if self.trades else 0
        
        gross_profit = sum(t.pnl for t in wins) if wins else 0
        gross_loss = abs(sum(t.pnl for t in losses)) if losses else 0
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')
        
        # Calculate max drawdown from equity curve
        equity_values = [e for _, e in self.equity_curve]
        peak = equity_values[0]
        max_dd = 0.0
        for equity in equity_values:
            if equity > peak:
                peak = equity
            dd = (peak - equity) / peak
            max_dd = max(max_dd, dd)
        
        # Calculate Sharpe ratio
        if len(equity_values) > 10:
            returns = pd.Series(equity_values).pct_change().dropna()
            if returns.std() > 0:
                sharpe = returns.mean() / returns.std() * np.sqrt(252)
            else:
                sharpe = 0.0
        else:
            sharpe = 0.0
        
        # Exit analysis
        exit_reasons = {}
        for t in self.trades:
            reason = t.exit_reason
            exit_reasons[reason] = exit_reasons.get(reason, 0) + 1
        
        return {
            'initial_equity': self.initial_equity,
            'final_equity': self.equity,
            'total_return': total_return,
            'total_pnl': total_pnl,
            'sharpe_ratio': sharpe,
            'max_drawdown': max_dd,
            'total_trades': len(self.trades),
            'winning_trades': len(wins),
            'losing_trades': len(losses),
            'win_rate': win_rate,
            'profit_factor': profit_factor,
            'avg_trade_pnl': total_pnl / len(self.trades),
            'avg_win': np.mean([t.pnl for t in wins]) if wins else 0,
            'avg_loss': np.mean([t.pnl for t in losses]) if losses else 0,
            'avg_trade_duration': np.mean([t.duration_minutes for t in self.trades]),
            'exit_reasons': exit_reasons,
            'equity_curve': self.equity_curve,
            'trades': self.trades
        }
    
    def generate_report(self, results: Dict) -> str:
        """Generate formatted backtest report"""
        report = []
        report.append("=" * 60)
        report.append("PAFI STRATEGY BACKTEST REPORT")
        report.append("=" * 60)
        report.append("")
        report.append(f"Initial Equity: ${results['initial_equity']:,.2f}")
        report.append(f"Final Equity:   ${results['final_equity']:,.2f}")
        report.append(f"Total Return:   {results['total_return']:.2%}")
        report.append(f"Total PnL:      ${results['total_pnl']:,.2f}")
        report.append("")
        report.append("-" * 60)
        report.append("PERFORMANCE METRICS")
        report.append("-" * 60)
        report.append(f"Sharpe Ratio:   {results['sharpe_ratio']:.2f}")
        report.append(f"Max Drawdown:   {results['max_drawdown']:.2%}")
        report.append("")
        report.append("-" * 60)
        report.append("TRADE STATISTICS")
        report.append("-" * 60)
        report.append(f"Total Trades:   {results['total_trades']}")
        report.append(f"Win Rate:       {results['win_rate']:.2%}")
        report.append(f"Profit Factor:  {results['profit_factor']:.2f}")
        report.append(f"Avg Trade:      ${results['avg_trade_pnl']:,.2f}")
        report.append(f"Avg Win:        ${results['avg_win']:,.2f}")
        report.append(f"Avg Loss:       ${results['avg_loss']:,.2f}")
        report.append(f"Avg Duration:   {results['avg_trade_duration']:.1f} min")
        report.append("")
        report.append("-" * 60)
        report.append("EXIT ANALYSIS")
        report.append("-" * 60)
        for reason, count in results.get('exit_reasons', {}).items():
            report.append(f"  {reason}: {count}")
        report.append("=" * 60)
        
        return "\n".join(report)


if __name__ == "__main__":
    print("Backtest module loaded successfully")
