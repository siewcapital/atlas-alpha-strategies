"""
Passive-Aggressive Flow Imbalance (PAFI) Microstructure Strategy

Research Foundation:
- Academic microstructure theory on passive vs aggressive order flow
- "Absorption" patterns where passive liquidity absorbs aggressive flow
- Market maker inventory dynamics and quote adjustments

Core Concept:
This strategy exploits the imbalance between passive (limit order) flow and aggressive 
(market order) flow. When aggressive buying is absorbed by passive sellers (or vice versa),
it creates a temporary disequilibrium that predicts short-term mean reversion.

Edge Sources:
1. Passive limit orders represent "smart" liquidity that often has better information
2. Aggressive market orders often represent retail/emotional flow
3. When passive liquidity absorbs aggressive flow without price movement, reversal likely
4. Market makers adjust quotes based on inventory, creating predictable patterns

Author: ATLAS Alpha Hunter
Date: 2026-03-18
"""

import numpy as np
import pandas as pd
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime, timedelta
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class SignalDirection(Enum):
    LONG = 1
    SHORT = -1
    NEUTRAL = 0


class MarketRegime(Enum):
    PASSIVE_DOMINANT = "passive_dominant"  # Limit orders control price
    AGGRESSIVE_DOMINANT = "aggressive_dominant"  # Market orders drive price
    BALANCED = "balanced"  # Equilibrium state
    ABSORPTION = "absorption"  # Passive absorbing aggressive


@dataclass
class FlowMetrics:
    """Container for flow imbalance metrics"""
    timestamp: datetime
    passive_bid_volume: float = 0.0
    passive_ask_volume: float = 0.0
    aggressive_buy_volume: float = 0.0
    aggressive_sell_volume: float = 0.0
    
    # Calculated metrics
    @property
    def passive_imbalance(self) -> float:
        """Normalized passive flow imbalance [-1, 1]"""
        total = self.passive_bid_volume + self.passive_ask_volume
        if total == 0:
            return 0.0
        return (self.passive_bid_volume - self.passive_ask_volume) / total
    
    @property
    def aggressive_imbalance(self) -> float:
        """Normalized aggressive flow imbalance [-1, 1]"""
        total = self.aggressive_buy_volume + self.aggressive_sell_volume
        if total == 0:
            return 0.0
        return (self.aggressive_buy_volume - self.aggressive_sell_volume) / total
    
    @property
    def flow_divergence(self) -> float:
        """Divergence between passive and aggressive flow"""
        return self.passive_imbalance - self.aggressive_imbalance
    
    @property
    def absorption_ratio(self) -> float:
        """Ratio of passive to aggressive volume"""
        passive_total = self.passive_bid_volume + self.passive_ask_volume
        aggressive_total = self.aggressive_buy_volume + self.aggressive_sell_volume
        if aggressive_total == 0:
            return 1.0
        return passive_total / aggressive_total


@dataclass
class Position:
    """Position tracking"""
    direction: SignalDirection
    entry_price: float
    entry_time: datetime
    size: float
    entry_metrics: FlowMetrics = field(default_factory=lambda: FlowMetrics(datetime.now()))
    
    # Exit tracking
    exit_price: Optional[float] = None
    exit_time: Optional[datetime] = None
    exit_reason: Optional[str] = None
    pnl: float = 0.0
    
    def close(self, price: float, time: datetime, reason: str):
        """Close the position"""
        self.exit_price = price
        self.exit_time = time
        self.exit_reason = reason
        if self.direction == SignalDirection.LONG:
            self.pnl = (price - self.entry_price) * self.size
        else:
            self.pnl = (self.entry_price - price) * self.size


@dataclass
class Trade:
    """Completed trade record"""
    entry_time: datetime
    exit_time: datetime
    direction: str
    entry_price: float
    exit_price: float
    size: float
    pnl: float
    pnl_pct: float
    exit_reason: str
    duration_minutes: float
    entry_passive_imbalance: float
    entry_aggressive_imbalance: float
    entry_absorption_ratio: float


class PAFIStrategy:
    """
    Passive-Aggressive Flow Imbalance Strategy
    
    Detects microstructure patterns where passive liquidity absorbs aggressive flow,
    predicting short-term mean reversion.
    """
    
    def __init__(self, config: Dict):
        self.config = config
        self.name = "PAFI_Microstructure"
        
        # Flow thresholds
        self.passive_imbalance_threshold = config.get('passive_imbalance_threshold', 0.3)
        self.aggressive_imbalance_threshold = config.get('aggressive_imbalance_threshold', 0.4)
        self.absorption_ratio_min = config.get('absorption_ratio_min', 1.5)
        self.divergence_threshold = config.get('divergence_threshold', 0.5)
        
        # Position sizing
        self.base_position_size = config.get('base_position_size', 0.1)
        self.max_position_size = config.get('max_position_size', 0.3)
        self.kelly_fraction = config.get('kelly_fraction', 0.5)
        
        # Risk parameters
        self.stop_loss_pct = config.get('stop_loss_pct', 0.015)
        self.take_profit_pct = config.get('take_profit_pct', 0.025)
        self.time_stop_minutes = config.get('time_stop_minutes', 30)
        self.max_trades_per_hour = config.get('max_trades_per_hour', 6)
        
        # Market regime filter
        self.min_volatility = config.get('min_volatility', 0.005)
        self.max_volatility = config.get('max_volatility', 0.05)
        
        # State
        self.position: Optional[Position] = None
        self.trade_history: List[Trade] = []
        self.metrics_history: List[FlowMetrics] = []
        self.current_regime: MarketRegime = MarketRegime.BALANCED
        self.hourly_trade_count: Dict[int, int] = {}
        
        # Performance tracking
        self.total_pnl = 0.0
        self.win_count = 0
        self.loss_count = 0
        
    def calculate_flow_metrics(self, 
                               tick_data: pd.DataFrame,
                               window_ms: int = 60000) -> FlowMetrics:
        """
        Calculate passive-aggressive flow metrics from tick data.
        
        Args:
            tick_data: DataFrame with columns [timestamp, price, size, side, order_type]
                      side: 'buy' or 'sell'
                      order_type: 'market' or 'limit'
            window_ms: Time window in milliseconds for flow calculation
        
        Returns:
            FlowMetrics object with calculated metrics
        """
        if tick_data.empty:
            return FlowMetrics(timestamp=datetime.now())
        
        # Filter to recent window
        latest_time = tick_data['timestamp'].max()
        window_start = latest_time - pd.Timedelta(milliseconds=window_ms)
        recent = tick_data[tick_data['timestamp'] >= window_start]
        
        if recent.empty:
            return FlowMetrics(timestamp=latest_time)
        
        # Passive flow (limit orders)
        passive_buys = recent[(recent['side'] == 'buy') & (recent['order_type'] == 'limit')]
        passive_sells = recent[(recent['side'] == 'sell') & (recent['order_type'] == 'limit')]
        
        # Aggressive flow (market orders)
        aggressive_buys = recent[(recent['side'] == 'buy') & (recent['order_type'] == 'market')]
        aggressive_sells = recent[(recent['side'] == 'sell') & (recent['order_type'] == 'market')]
        
        metrics = FlowMetrics(
            timestamp=latest_time,
            passive_bid_volume=passive_buys['size'].sum(),
            passive_ask_volume=passive_sells['size'].sum(),
            aggressive_buy_volume=aggressive_buys['size'].sum(),
            aggressive_sell_volume=aggressive_sells['size'].sum()
        )
        
        self.metrics_history.append(metrics)
        if len(self.metrics_history) > 1000:
            self.metrics_history = self.metrics_history[-1000:]
        
        return metrics
    
    def detect_absorption(self, 
                          metrics: FlowMetrics,
                          price_change: float,
                          price_volatility: float) -> Optional[SignalDirection]:
        """
        Detect absorption patterns where passive liquidity absorbs aggressive flow.
        
        Absorption signals:
        1. High aggressive buy volume + High passive ask volume + Small/no price change
           = Passive sellers absorbing aggressive buyers (BEARISH - expect reversal down)
        
        2. High aggressive sell volume + High passive bid volume + Small/no price change  
           = Passive buyers absorbing aggressive sellers (BULLISH - expect reversal up)
        
        Args:
            metrics: Current flow metrics
            price_change: Recent price change (%)
            price_volatility: Current price volatility
        
        Returns:
            SignalDirection if absorption detected, None otherwise
        """
        # Check volatility filter
        if price_volatility < self.min_volatility or price_volatility > self.max_volatility:
            return None
        
        # Check absorption ratio
        if metrics.absorption_ratio < self.absorption_ratio_min:
            return None
        
        # Check divergence threshold
        if abs(metrics.flow_divergence) < self.divergence_threshold:
            return None
        
        # Absorption pattern 1: Aggressive buying absorbed by passive selling
        # High aggressive buy + High passive ask + Limited price movement = Supply zone
        if (metrics.aggressive_imbalance > self.aggressive_imbalance_threshold and
            metrics.passive_imbalance < -self.passive_imbalance_threshold and
            abs(price_change) < price_volatility * 0.5):
            logger.info(f"Detected SELL absorption: AggBuy={metrics.aggressive_imbalance:.2f}, "
                       f"PassiveAsk={metrics.passive_imbalance:.2f}, Divergence={metrics.flow_divergence:.2f}")
            return SignalDirection.SHORT
        
        # Absorption pattern 2: Aggressive selling absorbed by passive buying
        # High aggressive sell + High passive bid + Limited price movement = Demand zone
        if (metrics.aggressive_imbalance < -self.aggressive_imbalance_threshold and
            metrics.passive_imbalance > self.passive_imbalance_threshold and
            abs(price_change) < price_volatility * 0.5):
            logger.info(f"Detected BUY absorption: AggSell={metrics.aggressive_imbalance:.2f}, "
                       f"PassiveBid={metrics.passive_imbalance:.2f}, Divergence={metrics.flow_divergence:.2f}")
            return SignalDirection.LONG
        
        return None
    
    def calculate_position_size(self, 
                                signal_strength: float,
                                current_equity: float) -> float:
        """
        Calculate position size using Kelly Criterion with safety factor.
        
        Args:
            signal_strength: 0-1 measure of signal confidence
            current_equity: Current portfolio equity
        
        Returns:
            Position size in base currency
        """
        # Win rate estimate from historical performance or default
        win_rate = 0.55 if not self.trade_history else self._calculate_win_rate()
        
        # Average win/loss from history
        if self.trade_history:
            wins = [t.pnl for t in self.trade_history if t.pnl > 0]
            losses = [t.pnl for t in self.trade_history if t.pnl <= 0]
            avg_win = np.mean(wins) if wins else self.take_profit_pct * current_equity
            avg_loss = abs(np.mean(losses)) if losses else self.stop_loss_pct * current_equity
        else:
            avg_win = self.take_profit_pct * current_equity
            avg_loss = self.stop_loss_pct * current_equity
        
        # Kelly fraction: (p*b - q) / b where p=win_rate, q=loss_rate, b=avg_win/avg_loss
        if avg_loss == 0:
            kelly = 0.1  # Conservative default
        else:
            b = avg_win / avg_loss
            q = 1 - win_rate
            kelly = (win_rate * b - q) / b if b > 0 else 0
        
        kelly = max(0, min(kelly, 0.5))  # Cap Kelly at 50%
        
        # Apply safety factor and signal strength
        position_size = current_equity * self.base_position_size * kelly * self.kelly_fraction * signal_strength
        
        # Cap at max position
        max_size = current_equity * self.max_position_size
        return min(position_size, max_size)
    
    def _calculate_win_rate(self) -> float:
        """Calculate win rate from trade history"""
        if not self.trade_history:
            return 0.5
        wins = sum(1 for t in self.trade_history if t.pnl > 0)
        return wins / len(self.trade_history)
    
    def check_hourly_limit(self, current_time: datetime) -> bool:
        """Check if we've exceeded hourly trade limit"""
        hour_key = current_time.hour
        count = self.hourly_trade_count.get(hour_key, 0)
        return count < self.max_trades_per_hour
    
    def increment_hourly_count(self, current_time: datetime):
        """Increment hourly trade count"""
        hour_key = current_time.hour
        self.hourly_trade_count[hour_key] = self.hourly_trade_count.get(hour_key, 0) + 1
    
    def generate_signal(self,
                       tick_data: pd.DataFrame,
                       price_data: pd.DataFrame,
                       current_equity: float) -> Optional[Dict]:
        """
        Generate trading signal based on flow imbalance.
        
        Args:
            tick_data: Recent tick data with order type info
            price_data: Recent price data (OHLCV)
            current_equity: Current portfolio equity
        
        Returns:
            Signal dict if entry triggered, None otherwise
        """
        current_time = datetime.now()
        
        # Check hourly trade limit
        if not self.check_hourly_limit(current_time):
            return None
        
        # Calculate flow metrics
        metrics = self.calculate_flow_metrics(tick_data)
        
        # Calculate recent price stats
        if len(price_data) < 20:
            return None
        
        price_change = (price_data['close'].iloc[-1] - price_data['close'].iloc[-5]) / price_data['close'].iloc[-5]
        price_volatility = price_data['close'].pct_change().std() * np.sqrt(20)
        
        # Detect absorption pattern
        direction = self.detect_absorption(metrics, price_change, price_volatility)
        
        if direction is None or direction == SignalDirection.NEUTRAL:
            return None
        
        # Calculate signal strength based on divergence magnitude
        signal_strength = min(abs(metrics.flow_divergence) / 1.0, 1.0)
        
        # Calculate position size
        position_size = self.calculate_position_size(signal_strength, current_equity)
        
        # Update regime
        if abs(metrics.flow_divergence) > 0.7:
            self.current_regime = MarketRegime.ABSORPTION
        elif metrics.absorption_ratio > 2.0:
            self.current_regime = MarketRegime.PASSIVE_DOMINANT
        elif metrics.absorption_ratio < 0.8:
            self.current_regime = MarketRegime.AGGRESSIVE_DOMINANT
        else:
            self.current_regime = MarketRegime.BALANCED
        
        signal = {
            'timestamp': current_time,
            'direction': direction,
            'strength': signal_strength,
            'position_size': position_size,
            'entry_price': price_data['close'].iloc[-1],
            'metrics': metrics,
            'regime': self.current_regime.value,
            'stop_loss': price_data['close'].iloc[-1] * (1 - self.stop_loss_pct) if direction == SignalDirection.LONG 
                        else price_data['close'].iloc[-1] * (1 + self.stop_loss_pct),
            'take_profit': price_data['close'].iloc[-1] * (1 + self.take_profit_pct) if direction == SignalDirection.LONG 
                          else price_data['close'].iloc[-1] * (1 - self.take_profit_pct)
        }
        
        return signal
    
    def enter_position(self, signal: Dict) -> Position:
        """Enter a new position based on signal"""
        position = Position(
            direction=signal['direction'],
            entry_price=signal['entry_price'],
            entry_time=signal['timestamp'],
            size=signal['position_size'],
            entry_metrics=signal['metrics']
        )
        
        self.position = position
        self.increment_hourly_count(signal['timestamp'])
        
        logger.info(f"Entered {signal['direction'].name} position at {signal['entry_price']:.2f}, "
                   f"size={signal['position_size']:.4f}, regime={signal['regime']}")
        
        return position
    
    def check_exit_conditions(self, 
                              current_price: float,
                              current_time: datetime,
                              current_metrics: FlowMetrics) -> Optional[str]:
        """
        Check if position should be closed.
        
        Returns:
            Exit reason string if should exit, None otherwise
        """
        if self.position is None:
            return None
        
        # Stop loss
        if self.position.direction == SignalDirection.LONG:
            if current_price <= self.position.entry_price * (1 - self.stop_loss_pct):
                return "stop_loss"
            if current_price >= self.position.entry_price * (1 + self.take_profit_pct):
                return "take_profit"
        else:  # SHORT
            if current_price >= self.position.entry_price * (1 + self.stop_loss_pct):
                return "stop_loss"
            if current_price <= self.position.entry_price * (1 - self.take_profit_pct):
                return "take_profit"
        
        # Time stop
        elapsed = (current_time - self.position.entry_time).total_seconds() / 60
        if elapsed >= self.time_stop_minutes:
            return "time_stop"
        
        # Flow normalization exit - when imbalance returns to neutral
        if abs(current_metrics.flow_divergence) < 0.1:
            return "flow_normalization"
        
        # Regime change exit
        if self.current_regime == MarketRegime.BALANCED:
            return "regime_change"
        
        return None
    
    def exit_position(self, 
                      current_price: float,
                      current_time: datetime,
                      reason: str) -> Trade:
        """Close current position and record trade"""
        if self.position is None:
            raise ValueError("No position to exit")
        
        self.position.close(current_price, current_time, reason)
        
        # Create trade record
        duration = (current_time - self.position.entry_time).total_seconds() / 60
        pnl_pct = self.position.pnl / (self.position.entry_price * self.position.size) if self.position.size > 0 else 0
        
        trade = Trade(
            entry_time=self.position.entry_time,
            exit_time=current_time,
            direction=self.position.direction.name,
            entry_price=self.position.entry_price,
            exit_price=current_price,
            size=self.position.size,
            pnl=self.position.pnl,
            pnl_pct=pnl_pct,
            exit_reason=reason,
            duration_minutes=duration,
            entry_passive_imbalance=self.position.entry_metrics.passive_imbalance,
            entry_aggressive_imbalance=self.position.entry_metrics.aggressive_imbalance,
            entry_absorption_ratio=self.position.entry_metrics.absorption_ratio
        )
        
        self.trade_history.append(trade)
        self.total_pnl += trade.pnl
        
        if trade.pnl > 0:
            self.win_count += 1
        else:
            self.loss_count += 1
        
        logger.info(f"Closed {trade.direction} position at {current_price:.2f}, "
                   f"PnL=${trade.pnl:.2f}, reason={reason}")
        
        self.position = None
        return trade
    
    def get_performance_stats(self) -> Dict:
        """Get strategy performance statistics"""
        if not self.trade_history:
            return {
                'total_trades': 0,
                'win_rate': 0.0,
                'total_pnl': 0.0,
                'avg_trade_pnl': 0.0,
                'profit_factor': 0.0
            }
        
        wins = [t.pnl for t in self.trade_history if t.pnl > 0]
        losses = [abs(t.pnl) for t in self.trade_history if t.pnl <= 0]
        
        profit_factor = sum(wins) / sum(losses) if losses and sum(losses) > 0 else float('inf')
        
        return {
            'total_trades': len(self.trade_history),
            'win_rate': self.win_count / len(self.trade_history),
            'total_pnl': self.total_pnl,
            'avg_trade_pnl': self.total_pnl / len(self.trade_history),
            'profit_factor': profit_factor,
            'avg_win': np.mean(wins) if wins else 0,
            'avg_loss': np.mean(losses) if losses else 0,
            'avg_duration_min': np.mean([t.duration_minutes for t in self.trade_history]),
            'current_regime': self.current_regime.value
        }


if __name__ == "__main__":
    # Quick test
    config = {
        'passive_imbalance_threshold': 0.3,
        'aggressive_imbalance_threshold': 0.4,
        'absorption_ratio_min': 1.5,
        'divergence_threshold': 0.5,
        'base_position_size': 0.1,
        'max_position_size': 0.3,
        'kelly_fraction': 0.5,
        'stop_loss_pct': 0.015,
        'take_profit_pct': 0.025,
        'time_stop_minutes': 30
    }
    
    strategy = PAFIStrategy(config)
    print(f"Strategy initialized: {strategy.name}")
    print(f"Config: {config}")
