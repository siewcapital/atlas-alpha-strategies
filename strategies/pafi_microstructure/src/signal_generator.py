"""
Signal Generator Module for PAFI Strategy

Generates entry and exit signals based on flow imbalance and absorption patterns.
Implements multi-factor confirmation and confidence scoring.
"""

import numpy as np
import pandas as pd
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass
from enum import Enum
import logging

from src.indicators import (
    calculate_all_indicators,
    FlowImbalanceIndicator,
    AbsorptionDetector,
    MicrostructureRegimeDetector
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class SignalType(Enum):
    ENTRY_LONG = "entry_long"
    ENTRY_SHORT = "entry_short"
    EXIT = "exit"
    HOLD = "hold"


@dataclass
class Signal:
    """Trading signal with metadata"""
    type: SignalType
    timestamp: pd.Timestamp
    price: float
    confidence: float  # 0.0 to 1.0
    strength: float    # Signal strength (position size multiplier)
    
    # Flow metrics at signal time
    passive_imbalance: float = 0.0
    aggressive_imbalance: float = 0.0
    absorption_ratio: float = 1.0
    flow_divergence: float = 0.0
    
    # Additional context
    regime: str = "normal"
    indicators: Dict = None
    
    def __post_init__(self):
        if self.indicators is None:
            self.indicators = {}


class SignalGenerator:
    """
    Generates trading signals based on passive-aggressive flow analysis.
    
    Uses multiple confirmation factors:
    1. Flow divergence (passive vs aggressive imbalance)
    2. Absorption pattern detection
    3. Order book pressure
    4. Microstructure regime
    5. Statistical confirmation (autocorrelation, Hurst)
    """
    
    def __init__(self, config: Dict):
        self.config = config
        
        # Flow thresholds
        self.divergence_threshold = config.get('divergence_threshold', 0.5)
        self.min_absorption_ratio = config.get('min_absorption_ratio', 1.5)
        self.max_absorption_ratio = config.get('max_absorption_ratio', 5.0)
        
        # Confidence scoring weights
        self.weights = {
            'flow_divergence': 0.30,
            'absorption_pattern': 0.25,
            'regime_alignment': 0.20,
            'statistical_confirmation': 0.15,
            'order_book_pressure': 0.10
        }
        
        # Filters
        self.min_volatility = config.get('min_volatility', 0.005)
        self.max_volatility = config.get('max_volatility', 0.05)
        self.min_trade_intensity = config.get('min_trade_intensity', 0.5)
        
        # Signal history
        self.signal_history: List[Signal] = []
        self.last_signal_time: Optional[pd.Timestamp] = None
        self.signal_cooldown_seconds = config.get('signal_cooldown_seconds', 300)
        
        # Performance tracking by factor
        self.factor_performance = {factor: {'hits': 0, 'misses': 0} for factor in self.weights.keys()}
    
    def check_cooldown(self, current_time: pd.Timestamp) -> bool:
        """Check if enough time has passed since last signal"""
        if self.last_signal_time is None:
            return True
        
        elapsed = (current_time - self.last_signal_time).total_seconds()
        return elapsed >= self.signal_cooldown_seconds
    
    def calculate_flow_divergence_score(self,
                                       passive_imbalance: float,
                                       aggressive_imbalance: float) -> Tuple[float, float]:
        """
        Calculate flow divergence score.
        
        Returns:
            Tuple of (score, raw_divergence)
            score: -1.0 (strong short) to +1.0 (strong long)
        """
        divergence = passive_imbalance - aggressive_imbalance
        
        # Normalize to [-1, 1]
        if abs(divergence) < self.divergence_threshold:
            return 0.0, divergence
        
        score = np.clip(divergence, -1.0, 1.0)
        return score, divergence
    
    def calculate_absorption_score(self,
                                   absorption_ratio: float,
                                   detected_pattern: Optional[Dict]) -> Tuple[float, str]:
        """
        Calculate score based on absorption pattern.
        
        Returns:
            Tuple of (score, pattern_type)
            score: -1.0 (ask absorption = short signal) to +1.0 (bid absorption = long signal)
        """
        if detected_pattern is None:
            return 0.0, "none"
        
        pattern_type = detected_pattern.get('type', 'none')
        intensity = detected_pattern.get('intensity', 0)
        
        # Validate absorption ratio range
        if absorption_ratio < self.min_absorption_ratio:
            return 0.0, pattern_type
        
        if absorption_ratio > self.max_absorption_ratio:
            # Too much passive flow - may indicate stale orders
            return 0.0, pattern_type
        
        # Score based on pattern type and intensity
        if pattern_type == 'bid_absorption':
            # Passive buyers absorbing aggressive sellers = bullish
            score = min(intensity / 10000, 1.0)
            return score, pattern_type
        elif pattern_type == 'ask_absorption':
            # Passive sellers absorbing aggressive buyers = bearish
            score = -min(intensity / 10000, 1.0)
            return score, pattern_type
        
        return 0.0, pattern_type
    
    def calculate_regime_alignment_score(self,
                                        regime: str,
                                        flow_score: float) -> Tuple[float, bool]:
        """
        Calculate score based on regime alignment.
        
        Returns:
            Tuple of (score, is_aligned)
        """
        if regime == 'high_toxicity':
            # High toxicity regime - avoid trading
            return -0.5, False
        
        elif regime == 'passive_dominant':
            # Passive dominant regime - good for mean reversion
            if abs(flow_score) > 0.5:
                return 0.8, True
            return 0.3, True
        
        elif regime == 'aggressive_dominant':
            # Aggressive dominant regime - be careful
            if abs(flow_score) > 0.7:
                return 0.5, True
            return 0.0, False
        
        else:  # normal
            return 0.5, True
    
    def calculate_statistical_confirmation(self,
                                          indicators: Dict) -> float:
        """
        Calculate score based on statistical confirmation.
        
        Uses:
        - Autocorrelation (negative = mean reversion)
        - Hurst exponent (low = mean reversion)
        - Variance ratio (low = mean reversion)
        """
        scores = []
        
        # Autocorrelation score
        autocorr = indicators.get('autocorrelation', {})
        if autocorr:
            lag1 = autocorr.get('lag_1', 0)
            # Negative autocorrelation supports mean reversion
            if lag1 < -0.1:
                scores.append(1.0)
            elif lag1 > 0.1:
                scores.append(-0.5)
            else:
                scores.append(0.0)
        
        # Hurst exponent score
        hurst = indicators.get('hurst_exponent', 0.5)
        if hurst < 0.4:
            # Mean reverting
            scores.append(1.0)
        elif hurst > 0.6:
            # Trending
            scores.append(-1.0)
        else:
            scores.append(0.0)
        
        # Variance ratio score
        vr = indicators.get('variance_ratio', 1.0)
        if vr < 0.9:
            # Mean reverting
            scores.append(1.0)
        elif vr > 1.1:
            # Momentum
            scores.append(-1.0)
        else:
            scores.append(0.0)
        
        return np.mean(scores) if scores else 0.0
    
    def calculate_order_book_pressure_score(self,
                                           order_book_pressure: float,
                                           flow_score: float) -> float:
        """
        Calculate score based on order book pressure.
        
        Pressure should align with flow signal for confirmation.
        """
        # Normalize pressure to [-1, 1]
        pressure = np.clip(order_book_pressure, -1.0, 1.0)
        
        # Score is higher when pressure aligns with flow signal
        if flow_score > 0 and pressure > 0:
            # Long signal + positive pressure = bullish
            return pressure
        elif flow_score < 0 and pressure < 0:
            # Short signal + negative pressure = bearish
            return abs(pressure)
        else:
            # Conflict between flow and pressure
            return -abs(pressure) * 0.5
    
    def calculate_confidence(self,
                            factor_scores: Dict[str, float]) -> float:
        """
        Calculate overall confidence score from factor scores.
        
        Uses weighted average of factor scores.
        """
        weighted_sum = 0.0
        total_weight = 0.0
        
        for factor, score in factor_scores.items():
            if factor in self.weights:
                weighted_sum += score * self.weights[factor]
                total_weight += self.weights[factor]
        
        if total_weight == 0:
            return 0.0
        
        confidence = weighted_sum / total_weight
        return np.clip(confidence, 0.0, 1.0)
    
    def generate_signal(self,
                       tick_data: pd.DataFrame,
                       price_data: pd.DataFrame,
                       order_book: Optional[Dict] = None,
                       current_position: Optional[str] = None) -> Optional[Signal]:
        """
        Generate trading signal.
        
        Args:
            tick_data: Recent tick data
            price_data: Recent price data
            order_book: Current order book (optional)
            current_position: Current position direction ('long', 'short', or None)
        
        Returns:
            Signal object or None
        """
        if tick_data.empty or len(price_data) < 20:
            return None
        
        current_time = tick_data['timestamp'].max()
        current_price = price_data['close'].iloc[-1]
        
        # Check cooldown
        if not self.check_cooldown(current_time):
            return None
        
        # Calculate all indicators
        indicators = calculate_all_indicators(tick_data, price_data, order_book)
        
        # Check volatility filter
        rv = indicators.get('realized_volatility', 0)
        if rv < self.min_volatility or rv > self.max_volatility:
            logger.debug(f"Volatility filter: RV={rv:.4f} outside range [{self.min_volatility}, {self.max_volatility}]")
            return None
        
        # Calculate flow metrics
        flow_ind = FlowImbalanceIndicator()
        vol_imb = flow_ind.calculate_volume_imbalance(tick_data)
        par_data = flow_ind.calculate_passive_aggressive_ratio(tick_data)
        trade_intensity = flow_ind.calculate_trade_intensity(tick_data)
        
        # Check trade intensity filter
        if trade_intensity < self.min_trade_intensity:
            logger.debug(f"Trade intensity too low: {trade_intensity:.2f}")
            return None
        
        passive_imbalance = vol_imb['imbalance']
        aggressive_imbalance = par_data.get('par_ratio', 1.0)
        absorption_ratio = par_data['par_ratio']
        
        # Detect absorption pattern
        abs_detector = AbsorptionDetector()
        absorption_pattern = abs_detector.detect(tick_data, price_data)
        
        # Calculate factor scores
        factor_scores = {}
        
        # 1. Flow divergence score
        flow_score, divergence = self.calculate_flow_divergence_score(
            passive_imbalance, aggressive_imbalance
        )
        factor_scores['flow_divergence'] = abs(flow_score)
        
        # 2. Absorption score
        absorption_score, pattern_type = self.calculate_absorption_score(
            absorption_ratio, absorption_pattern
        )
        factor_scores['absorption_pattern'] = abs(absorption_score)
        
        # 3. Regime alignment
        regime = indicators.get('regime', 'normal')
        regime_score, regime_aligned = self.calculate_regime_alignment_score(
            regime, flow_score
        )
        factor_scores['regime_alignment'] = max(0, regime_score)
        
        # 4. Statistical confirmation
        stat_score = self.calculate_statistical_confirmation(indicators)
        factor_scores['statistical_confirmation'] = max(0, stat_score)
        
        # 5. Order book pressure
        ob_pressure = indicators.get('order_book_pressure', 0)
        pressure_score = self.calculate_order_book_pressure_score(ob_pressure, flow_score)
        factor_scores['order_book_pressure'] = max(0, pressure_score)
        
        # Determine signal direction
        # Combine flow score and absorption score
        combined_score = flow_score * 0.6 + absorption_score * 0.4
        
        # Require minimum combined score
        if abs(combined_score) < 0.3:
            return None
        
        # Determine signal type
        if combined_score > 0:
            signal_type = SignalType.ENTRY_LONG
        else:
            signal_type = SignalType.ENTRY_SHORT
        
        # Calculate confidence
        confidence = self.calculate_confidence(factor_scores)
        
        # Require minimum confidence
        if confidence < 0.5:
            return None
        
        # Calculate signal strength (for position sizing)
        strength = min(abs(combined_score) * confidence * 2, 1.0)
        
        # Create signal
        signal = Signal(
            type=signal_type,
            timestamp=current_time,
            price=current_price,
            confidence=confidence,
            strength=strength,
            passive_imbalance=passive_imbalance,
            aggressive_imbalance=aggressive_imbalance,
            absorption_ratio=absorption_ratio,
            flow_divergence=divergence,
            regime=regime,
            indicators=indicators
        )
        
        self.signal_history.append(signal)
        self.last_signal_time = current_time
        
        logger.info(f"Generated {signal_type.value} signal: "
                   f"conf={confidence:.2f}, strength={strength:.2f}, "
                   f"div={divergence:.2f}, regime={regime}")
        
        return signal
    
    def generate_exit_signal(self,
                            current_position: str,
                            entry_price: float,
                            current_price: float,
                            entry_metrics: Dict,
                            current_metrics: Dict,
                            current_time: pd.Timestamp) -> Optional[Signal]:
        """
        Generate exit signal based on flow normalization.
        
        Args:
            current_position: 'long' or 'short'
            entry_price: Entry price
            current_price: Current price
            entry_metrics: Metrics at entry
            current_metrics: Current metrics
            current_time: Current timestamp
        
        Returns:
            Exit Signal or None
        """
        # Calculate PnL
        if current_position == 'long':
            pnl_pct = (current_price - entry_price) / entry_price
        else:
            pnl_pct = (entry_price - current_price) / entry_price
        
        # Check stop loss
        stop_loss = self.config.get('stop_loss_pct', 0.015)
        if pnl_pct < -stop_loss:
            return Signal(
                type=SignalType.EXIT,
                timestamp=current_time,
                price=current_price,
                confidence=1.0,
                strength=1.0
            )
        
        # Check take profit
        take_profit = self.config.get('take_profit_pct', 0.025)
        if pnl_pct > take_profit:
            return Signal(
                type=SignalType.EXIT,
                timestamp=current_time,
                price=current_price,
                confidence=1.0,
                strength=1.0
            )
        
        # Check flow normalization
        entry_divergence = abs(entry_metrics.get('flow_divergence', 0))
        current_divergence = abs(current_metrics.get('flow_divergence', 0))
        
        # Exit when divergence normalizes (returns to near zero)
        if entry_divergence > 0.5 and current_divergence < 0.15:
            return Signal(
                type=SignalType.EXIT,
                timestamp=current_time,
                price=current_price,
                confidence=0.8,
                strength=0.8
            )
        
        # Exit if absorption pattern reverses
        if current_metrics.get('absorption_reversed', False):
            return Signal(
                type=SignalType.EXIT,
                timestamp=current_time,
                price=current_price,
                confidence=0.7,
                strength=0.7
            )
        
        return None
    
    def update_factor_performance(self,
                                  signal: Signal,
                                  trade_pnl: float):
        """Update factor performance tracking"""
        for factor in self.weights.keys():
            if trade_pnl > 0:
                self.factor_performance[factor]['hits'] += 1
            else:
                self.factor_performance[factor]['misses'] += 1
    
    def get_factor_stats(self) -> Dict:
        """Get performance statistics for each factor"""
        stats = {}
        for factor, perf in self.factor_performance.items():
            total = perf['hits'] + perf['misses']
            if total > 0:
                stats[factor] = {
                    'hit_rate': perf['hits'] / total,
                    'total_signals': total
                }
            else:
                stats[factor] = {'hit_rate': 0.0, 'total_signals': 0}
        return stats


def create_default_config() -> Dict:
    """Create default configuration for signal generator"""
    return {
        'divergence_threshold': 0.5,
        'min_absorption_ratio': 1.5,
        'max_absorption_ratio': 5.0,
        'min_volatility': 0.005,
        'max_volatility': 0.05,
        'min_trade_intensity': 0.5,
        'signal_cooldown_seconds': 300,
        'stop_loss_pct': 0.015,
        'take_profit_pct': 0.025
    }


if __name__ == "__main__":
    # Test signal generator
    print("Signal Generator module loaded successfully")
    
    config = create_default_config()
    generator = SignalGenerator(config)
    
    print(f"Initialized with config: {config}")
    print(f"Factor weights: {generator.weights}")
