"""
Risk Manager Module for PAFI Strategy

Implements comprehensive risk management including:
- Position sizing with Kelly Criterion
- Drawdown controls and circuit breakers
- Correlation filters for multi-asset portfolios
- Volatility-based exposure scaling
"""

import numpy as np
import pandas as pd
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class RiskLevel(Enum):
    NORMAL = "normal"
    ELEVATED = "elevated"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class RiskState:
    """Current risk state of the strategy"""
    timestamp: datetime
    level: RiskLevel
    current_drawdown: float
    daily_pnl: float
    consecutive_losses: int
    open_positions: int
    total_exposure: float
    
    # Limits
    max_drawdown_limit: float = 0.15
    daily_loss_limit: float = 0.03
    max_consecutive_losses: int = 3


class RiskManager:
    """
    Comprehensive risk manager for PAFI strategy.
    
    Implements multiple layers of risk control:
    1. Position-level: Stop losses, take profits
    2. Strategy-level: Kelly sizing, volatility scaling
    3. Portfolio-level: Exposure limits, correlation filters
    4. Circuit breakers: Drawdown halts, loss limits
    """
    
    def __init__(self, config: Dict):
        self.config = config
        
        # Position sizing
        self.base_risk_per_trade = config.get('base_risk_per_trade', 0.01)
        self.max_risk_per_trade = config.get('max_risk_per_trade', 0.03)
        self.kelly_fraction = config.get('kelly_fraction', 0.5)
        
        # Drawdown controls
        self.max_drawdown_pct = config.get('max_drawdown_pct', 0.15)
        self.daily_loss_limit_pct = config.get('daily_loss_limit_pct', 0.03)
        self.consecutive_loss_limit = config.get('consecutive_loss_limit', 3)
        
        # Exposure limits
        self.max_total_exposure = config.get('max_total_exposure', 1.0)
        self.max_single_asset_exposure = config.get('max_single_asset_exposure', 0.3)
        
        # Volatility scaling
        self.volatility_lookback = config.get('volatility_lookback', 20)
        self.target_volatility = config.get('target_volatility', 0.02)
        
        # Circuit breakers
        self.enable_circuit_breakers = config.get('enable_circuit_breakers', True)
        self.circuit_breaker_cooldown_hours = config.get('circuit_breaker_cooldown_hours', 24)
        
        # State tracking
        self.peak_equity = 0.0
        self.current_equity = 0.0
        self.daily_pnl = 0.0
        self.daily_start_equity = 0.0
        self.consecutive_losses = 0
        self.last_trade_pnl = 0.0
        
        # Circuit breaker state
        self.circuit_breaker_triggered = False
        self.circuit_breaker_time: Optional[datetime] = None
        self.trading_halted = False
        
        # Performance history
        self.equity_curve: List[Tuple[datetime, float]] = []
        self.daily_pnls: List[Tuple[datetime, float]] = []
        
    def initialize(self, starting_equity: float):
        """Initialize risk manager with starting capital"""
        self.current_equity = starting_equity
        self.peak_equity = starting_equity
        self.daily_start_equity = starting_equity
        self.equity_curve.append((datetime.now(), starting_equity))
        logger.info(f"Risk manager initialized with ${starting_equity:,.2f}")
    
    def update_equity(self, new_equity: float, timestamp: datetime):
        """Update current equity and check risk limits"""
        old_equity = self.current_equity
        self.current_equity = new_equity
        
        # Update peak equity
        if new_equity > self.peak_equity:
            self.peak_equity = new_equity
        
        # Update daily PnL
        trade_pnl = new_equity - old_equity
        self.daily_pnl += trade_pnl
        
        # Track consecutive losses
        if trade_pnl < 0:
            if self.last_trade_pnl < 0:
                self.consecutive_losses += 1
            else:
                self.consecutive_losses = 1
        else:
            self.consecutive_losses = 0
        
        self.last_trade_pnl = trade_pnl
        
        # Record equity
        self.equity_curve.append((timestamp, new_equity))
        
        # Check circuit breakers
        if self.enable_circuit_breakers:
            self._check_circuit_breakers(timestamp)
    
    def _check_circuit_breakers(self, timestamp: datetime):
        """Check if circuit breakers should be triggered"""
        # Check if already in cooldown
        if self.trading_halted and self.circuit_breaker_time:
            elapsed = (timestamp - self.circuit_breaker_time).total_seconds() / 3600
            if elapsed >= self.circuit_breaker_cooldown_hours:
                logger.info(f"Circuit breaker cooldown expired. Resuming trading.")
                self.trading_halted = False
                self.circuit_breaker_triggered = False
                self.circuit_breaker_time = None
                return
            else:
                return
        
        # Calculate current drawdown
        current_drawdown = (self.peak_equity - self.current_equity) / self.peak_equity
        
        # Check max drawdown
        if current_drawdown >= self.max_drawdown_pct:
            self._trigger_circuit_breaker(
                timestamp, 
                f"Max drawdown exceeded: {current_drawdown:.2%} >= {self.max_drawdown_pct:.2%}"
            )
            return
        
        # Check daily loss limit
        daily_loss_pct = -self.daily_pnl / self.daily_start_equity if self.daily_start_equity > 0 else 0
        if daily_loss_pct >= self.daily_loss_limit_pct:
            self._trigger_circuit_breaker(
                timestamp,
                f"Daily loss limit exceeded: {daily_loss_pct:.2%} >= {self.daily_loss_limit_pct:.2%}"
            )
            return
        
        # Check consecutive losses
        if self.consecutive_losses >= self.consecutive_loss_limit:
            self._trigger_circuit_breaker(
                timestamp,
                f"Consecutive loss limit reached: {self.consecutive_losses} >= {self.consecutive_loss_limit}"
            )
            return
    
    def _trigger_circuit_breaker(self, timestamp: datetime, reason: str):
        """Trigger circuit breaker and halt trading"""
        self.circuit_breaker_triggered = True
        self.circuit_breaker_time = timestamp
        self.trading_halted = True
        logger.critical(f"CIRCUIT BREAKER TRIGGERED: {reason}")
        logger.critical(f"Trading halted for {self.circuit_breaker_cooldown_hours} hours")
    
    def reset_daily_stats(self, timestamp: datetime):
        """Reset daily statistics (call at market open or midnight)"""
        self.daily_pnls.append((timestamp, self.daily_pnl))
        self.daily_pnl = 0.0
        self.daily_start_equity = self.current_equity
        logger.info(f"Daily stats reset. Starting equity: ${self.daily_start_equity:,.2f}")
    
    def calculate_position_size(self,
                               signal_confidence: float,
                               signal_strength: float,
                               current_volatility: float,
                               stop_loss_distance: float) -> Tuple[float, bool]:
        """
        Calculate position size using Kelly Criterion with safety adjustments.
        
        Args:
            signal_confidence: Signal confidence [0, 1]
            signal_strength: Signal strength [0, 1]
            current_volatility: Current market volatility
            stop_loss_distance: Stop loss distance as decimal
        
        Returns:
            Tuple of (position_size, is_allowed)
        """
        # Check if trading is halted
        if self.trading_halted:
            return 0.0, False
        
        # Calculate win rate and payoff ratio from history
        win_rate = self._estimate_win_rate()
        avg_win = self._estimate_avg_win()
        avg_loss = self._estimate_avg_loss()
        
        # Kelly Criterion: f* = (p*b - q) / b
        # where p = win rate, q = loss rate, b = avg_win/avg_loss
        if avg_loss > 0 and win_rate > 0:
            b = avg_win / avg_loss
            q = 1 - win_rate
            kelly = (win_rate * b - q) / b
        else:
            kelly = 0.25  # Conservative default
        
        # Apply safety fraction
        kelly = max(0, min(kelly * self.kelly_fraction, 0.5))
        
        # Adjust for volatility
        vol_scalar = self.target_volatility / max(current_volatility, 0.001)
        vol_scalar = np.clip(vol_scalar, 0.5, 2.0)
        
        # Calculate position size
        risk_amount = self.current_equity * self.base_risk_per_trade * kelly
        risk_amount *= signal_confidence * signal_strength * vol_scalar
        
        # Cap at max risk
        max_risk = self.current_equity * self.max_risk_per_trade
        risk_amount = min(risk_amount, max_risk)
        
        # Convert to position size
        if stop_loss_distance > 0:
            position_size = risk_amount / stop_loss_distance
        else:
            position_size = 0.0
        
        # Check exposure limits
        max_position = self.current_equity * self.max_single_asset_exposure
        position_size = min(position_size, max_position)
        
        return position_size, True
    
    def _estimate_win_rate(self) -> float:
        """Estimate win rate from recent performance"""
        if len(self.daily_pnls) < 10:
            return 0.55  # Default assumption
        
        recent = [pnl for _, pnl in self.daily_pnls[-30:]]
        wins = sum(1 for pnl in recent if pnl > 0)
        return wins / len(recent) if recent else 0.55
    
    def _estimate_avg_win(self) -> float:
        """Estimate average win size"""
        if len(self.daily_pnls) < 5:
            return self.current_equity * 0.02
        
        wins = [pnl for _, pnl in self.daily_pnls if pnl > 0]
        return np.mean(wins) if wins else self.current_equity * 0.02
    
    def _estimate_avg_loss(self) -> float:
        """Estimate average loss size"""
        if len(self.daily_pnls) < 5:
            return self.current_equity * 0.015
        
        losses = [abs(pnl) for _, pnl in self.daily_pnls if pnl < 0]
        return np.mean(losses) if losses else self.current_equity * 0.015
    
    def get_current_drawdown(self) -> float:
        """Calculate current drawdown from peak"""
        if self.peak_equity <= 0:
            return 0.0
        return (self.peak_equity - self.current_equity) / self.peak_equity
    
    def get_risk_state(self) -> RiskState:
        """Get current risk state"""
        drawdown = self.get_current_drawdown()
        
        # Determine risk level
        if drawdown > self.max_drawdown_pct * 0.8:
            level = RiskLevel.CRITICAL
        elif drawdown > self.max_drawdown_pct * 0.5:
            level = RiskLevel.HIGH
        elif drawdown > self.max_drawdown_pct * 0.25:
            level = RiskLevel.ELEVATED
        else:
            level = RiskLevel.NORMAL
        
        return RiskState(
            timestamp=datetime.now(),
            level=level,
            current_drawdown=drawdown,
            daily_pnl=self.daily_pnl,
            consecutive_losses=self.consecutive_losses,
            open_positions=1 if not self.trading_halted else 0,
            total_exposure=0.0,  # Updated by strategy
            max_drawdown_limit=self.max_drawdown_pct,
            daily_loss_limit=self.daily_loss_limit_pct,
            max_consecutive_losses=self.consecutive_loss_limit
        )
    
    def get_performance_summary(self) -> Dict:
        """Get performance summary"""
        if not self.equity_curve:
            return {}
        
        # Calculate metrics
        equity_values = [e for _, e in self.equity_curve]
        returns = pd.Series(equity_values).pct_change().dropna()
        
        total_return = (equity_values[-1] - equity_values[0]) / equity_values[0]
        
        # Calculate max drawdown
        peak = equity_values[0]
        max_dd = 0.0
        for equity in equity_values:
            if equity > peak:
                peak = equity
            dd = (peak - equity) / peak
            max_dd = max(max_dd, dd)
        
        # Sharpe ratio (if enough data)
        if len(returns) > 10:
            sharpe = returns.mean() / returns.std() * np.sqrt(252 * 24) if returns.std() > 0 else 0
        else:
            sharpe = 0.0
        
        return {
            'total_return': total_return,
            'max_drawdown': max_dd,
            'current_drawdown': self.get_current_drawdown(),
            'sharpe_ratio': sharpe,
            'total_trades': len(self.daily_pnls),
            'win_rate': self._estimate_win_rate(),
            'consecutive_losses': self.consecutive_losses,
            'trading_halted': self.trading_halted,
            'circuit_breaker_triggered': self.circuit_breaker_triggered
        }


class PortfolioRiskManager:
    """
    Manages risk across multiple assets/strategies.
    
    Implements:
    - Cross-asset correlation limits
    - Portfolio heat management
    - Sector exposure limits
    """
    
    def __init__(self, config: Dict):
        self.config = config
        
        # Correlation limits
        self.max_correlation = config.get('max_correlation', 0.7)
        self.correlation_lookback = config.get('correlation_lookback', 50)
        
        # Portfolio limits
        self.max_portfolio_heat = config.get('max_portfolio_heat', 0.5)
        self.max_sector_exposure = config.get('max_sector_exposure', 0.4)
        
        # Tracking
        self.positions: Dict[str, Dict] = {}
        self.returns_history: Dict[str, pd.Series] = {}
        
    def add_position(self, 
                    asset: str,
                    direction: str,
                    size: float,
                    sector: str = "crypto"):
        """Add a position to portfolio tracking"""
        self.positions[asset] = {
            'direction': direction,
            'size': size,
            'sector': sector,
            'entry_time': datetime.now()
        }
    
    def remove_position(self, asset: str):
        """Remove a position from tracking"""
        if asset in self.positions:
            del self.positions[asset]
    
    def check_correlation_limits(self, 
                                 new_asset: str,
                                 price_history: pd.Series) -> bool:
        """
        Check if new position violates correlation limits.
        
        Returns:
            True if allowed, False if correlation too high
        """
        if new_asset not in self.returns_history:
            return True
        
        new_returns = price_history.pct_change().dropna()
        
        for asset, position in self.positions.items():
            if asset not in self.returns_history:
                continue
            
            existing_returns = self.returns_history[asset]
            
            # Align lengths
            min_len = min(len(new_returns), len(existing_returns))
            if min_len < self.correlation_lookback // 2:
                continue
            
            corr = new_returns.iloc[-min_len:].corr(existing_returns.iloc[-min_len:])
            
            if abs(corr) > self.max_correlation:
                logger.warning(f"Correlation limit violated: {new_asset} vs {asset} = {corr:.2f}")
                return False
        
        return True
    
    def check_portfolio_heat(self, new_position_size: float) -> bool:
        """
        Check if adding position would exceed portfolio heat limit.
        
        Portfolio heat = sum of (position size * stop loss %)
        """
        current_heat = sum(
            pos['size'] * 0.015 for pos in self.positions.values()
        )
        
        new_heat = current_heat + (new_position_size * 0.015)
        
        return new_heat <= self.max_portfolio_heat
    
    def get_portfolio_summary(self) -> Dict:
        """Get summary of portfolio risk"""
        total_exposure = sum(pos['size'] for pos in self.positions.values())
        
        # Sector breakdown
        sectors = {}
        for pos in self.positions.values():
            sector = pos.get('sector', 'unknown')
            sectors[sector] = sectors.get(sector, 0) + pos['size']
        
        # Check sector limits
        sector_violations = [
            sector for sector, exposure in sectors.items()
            if exposure > self.max_sector_exposure
        ]
        
        return {
            'total_positions': len(self.positions),
            'total_exposure': total_exposure,
            'sector_exposure': sectors,
            'sector_violations': sector_violations,
            'portfolio_heat': sum(pos['size'] * 0.015 for pos in self.positions.values())
        }


def create_default_risk_config() -> Dict:
    """Create default risk configuration"""
    return {
        'base_risk_per_trade': 0.01,
        'max_risk_per_trade': 0.03,
        'kelly_fraction': 0.5,
        'max_drawdown_pct': 0.15,
        'daily_loss_limit_pct': 0.03,
        'consecutive_loss_limit': 3,
        'max_total_exposure': 1.0,
        'max_single_asset_exposure': 0.3,
        'volatility_lookback': 20,
        'target_volatility': 0.02,
        'enable_circuit_breakers': True,
        'circuit_breaker_cooldown_hours': 24
    }


if __name__ == "__main__":
    # Test risk manager
    print("Risk Manager module loaded successfully")
    
    config = create_default_risk_config()
    rm = RiskManager(config)
    rm.initialize(100000)
    
    print(f"Risk manager initialized with ${rm.current_equity:,.2f}")
    print(f"Position sizing allowed: {not rm.trading_halted}")
