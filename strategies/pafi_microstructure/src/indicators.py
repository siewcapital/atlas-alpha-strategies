"""
Indicators Module for PAFI Strategy

Advanced microstructure indicators for passive-aggressive flow analysis.
Includes order book pressure, flow toxicity, and absorption detection.
"""

import numpy as np
import pandas as pd
from typing import Dict, List, Tuple, Optional
from scipy import stats
from scipy.optimize import minimize
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class OrderBookPressureIndex:
    """
    Calculates order book pressure index based on passive order book depth.
    
    High positive pressure = strong bid support (bullish)
    High negative pressure = strong ask resistance (bearish)
    """
    
    def __init__(self, depth_levels: int = 10, decay_factor: float = 0.9):
        self.depth_levels = depth_levels
        self.decay_factor = decay_factor
    
    def calculate(self, 
                  bids: List[Tuple[float, float]], 
                  asks: List[Tuple[float, float]],
                  mid_price: float) -> float:
        """
        Calculate order book pressure index.
        
        Args:
            bids: List of (price, volume) tuples for bids
            asks: List of (price, volume) tuples for asks
            mid_price: Current mid price
        
        Returns:
            Pressure index in range [-1, 1]
        """
        bid_pressure = 0.0
        ask_pressure = 0.0
        
        # Weight by distance from mid price (closer = higher weight)
        for i, (price, volume) in enumerate(bids[:self.depth_levels]):
            distance = abs(price - mid_price) / mid_price
            weight = np.exp(-distance * 100) * (self.decay_factor ** i)
            bid_pressure += volume * weight
        
        for i, (price, volume) in enumerate(asks[:self.depth_levels]):
            distance = abs(price - mid_price) / mid_price
            weight = np.exp(-distance * 100) * (self.decay_factor ** i)
            ask_pressure += volume * weight
        
        total_pressure = bid_pressure + ask_pressure
        if total_pressure == 0:
            return 0.0
        
        return (bid_pressure - ask_pressure) / total_pressure


class FlowImbalanceIndicator:
    """
    Calculates various flow imbalance metrics from tick data.
    """
    
    def __init__(self, lookback_periods: int = 20):
        self.lookback_periods = lookback_periods
    
    def calculate_volume_imbalance(self, 
                                   tick_data: pd.DataFrame,
                                   window_ms: int = 60000) -> Dict:
        """
        Calculate volume imbalance between buy and sell flow.
        
        Returns:
            Dictionary with imbalance metrics
        """
        if tick_data.empty:
            return {'imbalance': 0.0, 'buy_volume': 0.0, 'sell_volume': 0.0}
        
        latest_time = tick_data['timestamp'].max()
        window_start = latest_time - pd.Timedelta(milliseconds=window_ms)
        recent = tick_data[tick_data['timestamp'] >= window_start]
        
        buy_volume = recent[recent['side'] == 'buy']['size'].sum()
        sell_volume = recent[recent['side'] == 'sell']['size'].sum()
        total = buy_volume + sell_volume
        
        if total == 0:
            imbalance = 0.0
        else:
            imbalance = (buy_volume - sell_volume) / total
        
        return {
            'imbalance': imbalance,
            'buy_volume': buy_volume,
            'sell_volume': sell_volume,
            'total_volume': total
        }
    
    def calculate_passive_aggressive_ratio(self,
                                          tick_data: pd.DataFrame,
                                          window_ms: int = 60000) -> Dict:
        """
        Calculate ratio of passive (limit) to aggressive (market) volume.
        
        Returns:
            Dictionary with PAR metrics
        """
        if tick_data.empty:
            return {'par_ratio': 1.0, 'passive_volume': 0.0, 'aggressive_volume': 0.0}
        
        latest_time = tick_data['timestamp'].max()
        window_start = latest_time - pd.Timedelta(milliseconds=window_ms)
        recent = tick_data[tick_data['timestamp'] >= window_start]
        
        passive = recent[recent['order_type'] == 'limit']['size'].sum()
        aggressive = recent[recent['order_type'] == 'market']['size'].sum()
        
        par_ratio = passive / aggressive if aggressive > 0 else 1.0
        
        return {
            'par_ratio': par_ratio,
            'passive_volume': passive,
            'aggressive_volume': aggressive
        }
    
    def calculate_trade_intensity(self,
                                 tick_data: pd.DataFrame,
                                 window_ms: int = 60000) -> float:
        """
        Calculate trade intensity (trades per second).
        """
        if tick_data.empty:
            return 0.0
        
        latest_time = tick_data['timestamp'].max()
        window_start = latest_time - pd.Timedelta(milliseconds=window_ms)
        recent = tick_data[tick_data['timestamp'] >= window_start]
        
        if recent.empty:
            return 0.0
        
        duration_sec = (recent['timestamp'].max() - recent['timestamp'].min()).total_seconds()
        if duration_sec == 0:
            return 0.0
        
        return len(recent) / duration_sec


class AbsorptionDetector:
    """
    Detects absorption patterns in tick data.
    
    Absorption occurs when large aggressive orders are matched by
    passive liquidity without significant price movement.
    """
    
    def __init__(self, 
                 volume_threshold: float = 1000.0,
                 price_impact_threshold: float = 0.001):
        self.volume_threshold = volume_threshold
        self.price_impact_threshold = price_impact_threshold
    
    def detect(self,
               tick_data: pd.DataFrame,
               price_data: pd.DataFrame) -> Optional[Dict]:
        """
        Detect absorption patterns.
        
        Returns:
            Dictionary with absorption details or None
        """
        if tick_data.empty or len(price_data) < 2:
            return None
        
        # Group by direction
        buy_ticks = tick_data[tick_data['side'] == 'buy']
        sell_ticks = tick_data[tick_data['side'] == 'sell']
        
        buy_volume = buy_ticks['size'].sum()
        sell_volume = sell_ticks['size'].sum()
        
        # Calculate price impact
        price_change = abs(price_data['close'].iloc[-1] - price_data['close'].iloc[0]) / price_data['close'].iloc[0]
        
        # Check for absorption patterns
        if buy_volume > self.volume_threshold and price_change < self.price_impact_threshold:
            # Large buying with limited price move = ask absorption
            if buy_volume > sell_volume * 1.5:
                return {
                    'type': 'ask_absorption',
                    'volume': buy_volume,
                    'price_impact': price_change,
                    'intensity': buy_volume / (price_change * 1000 + 0.001)
                }
        
        if sell_volume > self.volume_threshold and price_change < self.price_impact_threshold:
            # Large selling with limited price move = bid absorption
            if sell_volume > buy_volume * 1.5:
                return {
                    'type': 'bid_absorption',
                    'volume': sell_volume,
                    'price_impact': price_change,
                    'intensity': sell_volume / (price_change * 1000 + 0.001)
                }
        
        return None


class MicrostructureRegimeDetector:
    """
    Detects market microstructure regimes based on flow characteristics.
    """
    
    def __init__(self, 
                 lookback_window: int = 50,
                 volatility_threshold: float = 0.02):
        self.lookback_window = lookback_window
        self.volatility_threshold = volatility_threshold
    
    def detect_regime(self,
                     tick_data: pd.DataFrame,
                     price_data: pd.DataFrame) -> str:
        """
        Detect current microstructure regime.
        
        Returns:
            Regime name: 'high_toxicity', 'passive_dominant', 
                        'aggressive_dominant', 'normal'
        """
        if len(price_data) < self.lookback_window:
            return 'insufficient_data'
        
        # Calculate metrics
        returns = price_data['close'].pct_change().dropna()
        volatility = returns.std() * np.sqrt(len(returns))
        
        if not tick_data.empty:
            # Calculate order flow toxicity proxy
            buy_ticks = tick_data[tick_data['side'] == 'buy']
            sell_ticks = tick_data[tick_data['side'] == 'sell']
            
            buy_vol = buy_ticks['size'].sum()
            sell_vol = sell_ticks['size'].sum()
            total_vol = buy_vol + sell_vol
            
            if total_vol > 0:
                flow_imbalance = abs(buy_vol - sell_vol) / total_vol
            else:
                flow_imbalance = 0
            
            # Classify regime
            if volatility > self.volatility_threshold and flow_imbalance > 0.6:
                return 'high_toxicity'
            elif flow_imbalance < 0.3:
                return 'passive_dominant'
            elif flow_imbalance > 0.7:
                return 'aggressive_dominant'
        
        return 'normal'
    
    def calculate_regime_persistence(self,
                                     regimes: List[str]) -> Dict:
        """
        Calculate how long each regime persists on average.
        
        Returns:
            Dictionary with persistence statistics
        """
        if not regimes:
            return {}
        
        regime_periods = {}
        current_regime = regimes[0]
        current_count = 1
        
        for regime in regimes[1:]:
            if regime == current_regime:
                current_count += 1
            else:
                if current_regime not in regime_periods:
                    regime_periods[current_regime] = []
                regime_periods[current_regime].append(current_count)
                current_regime = regime
                current_count = 1
        
        # Add last period
        if current_regime not in regime_periods:
            regime_periods[current_regime] = []
        regime_periods[current_regime].append(current_count)
        
        # Calculate averages
        persistence = {}
        for regime, periods in regime_periods.items():
            persistence[regime] = {
                'avg_duration': np.mean(periods),
                'max_duration': max(periods),
                'occurrences': len(periods)
            }
        
        return persistence


class VWAPCalculator:
    """Volume-Weighted Average Price calculator with anchored options."""
    
    def __init__(self):
        self.cumulative_pv = 0.0
        self.cumulative_volume = 0.0
    
    def reset(self):
        """Reset VWAP calculation"""
        self.cumulative_pv = 0.0
        self.cumulative_volume = 0.0
    
    def update(self, price: float, volume: float):
        """Update VWAP with new trade"""
        self.cumulative_pv += price * volume
        self.cumulative_volume += volume
    
    @property
    def vwap(self) -> float:
        """Current VWAP value"""
        if self.cumulative_volume == 0:
            return 0.0
        return self.cumulative_pv / self.cumulative_volume
    
    def calculate_historical(self, 
                            price_data: pd.DataFrame,
                            volume_col: str = 'volume') -> pd.Series:
        """
        Calculate historical VWAP from OHLCV data.
        
        Args:
            price_data: DataFrame with OHLCV data
            volume_col: Name of volume column
        
        Returns:
            Series of VWAP values
        """
        typical_price = (price_data['high'] + price_data['low'] + price_data['close']) / 3
        pv = typical_price * price_data[volume_col]
        cumulative_pv = pv.cumsum()
        cumulative_vol = price_data[volume_col].cumsum()
        
        return cumulative_pv / cumulative_vol
    
    def calculate_anchored(self,
                          price_data: pd.DataFrame,
                          anchor_point: int,
                          volume_col: str = 'volume') -> float:
        """
        Calculate VWAP anchored to a specific point.
        
        Args:
            price_data: DataFrame with OHLCV data
            anchor_point: Index to start calculation from
            volume_col: Name of volume column
        
        Returns:
            Anchored VWAP value
        """
        data = price_data.iloc[anchor_point:]
        typical_price = (data['high'] + data['low'] + data['close']) / 3
        total_pv = (typical_price * data[volume_col]).sum()
        total_vol = data[volume_col].sum()
        
        return total_pv / total_vol if total_vol > 0 else data['close'].iloc[-1]


class OrderFlowToxicity:
    """
    Calculates VPIN-like order flow toxicity metrics.
    
    Based on Easley, Lopez de Prado, and O'Hara (2012) VPIN paper.
    """
    
    def __init__(self, volume_bucket_size: float = 1000.0):
        self.volume_bucket_size = volume_bucket_size
        self.buckets = []
        self.current_bucket_buy_vol = 0.0
        self.current_bucket_sell_vol = 0.0
        self.current_bucket_total = 0.0
    
    def classify_trade(self, 
                      trade_price: float,
                      bid: float,
                      ask: float) -> str:
        """
        Classify trade as buyer or seller initiated using tick rule.
        """
        mid = (bid + ask) / 2
        if trade_price >= mid:
            return 'buy'
        else:
            return 'sell'
    
    def add_trade(self, 
                 size: float,
                 side: str):
        """Add trade to current bucket"""
        if side == 'buy':
            self.current_bucket_buy_vol += size
        else:
            self.current_bucket_sell_vol += size
        
        self.current_bucket_total += size
        
        # Check if bucket is full
        if self.current_bucket_total >= self.volume_bucket_size:
            self._finalize_bucket()
    
    def _finalize_bucket(self):
        """Finalize current bucket and start new one"""
        if self.current_bucket_total > 0:
            vpin = abs(self.current_bucket_buy_vol - self.current_bucket_sell_vol) / self.current_bucket_total
            self.buckets.append({
                'buy_vol': self.current_bucket_buy_vol,
                'sell_vol': self.current_bucket_sell_vol,
                'total': self.current_bucket_total,
                'vpin': vpin
            })
            
            # Keep only recent buckets
            if len(self.buckets) > 50:
                self.buckets = self.buckets[-50:]
        
        # Reset current bucket
        self.current_bucket_buy_vol = 0.0
        self.current_bucket_sell_vol = 0.0
        self.current_bucket_total = 0.0
    
    def get_vpin(self, lookback: int = 20) -> float:
        """
        Calculate VPIN over recent buckets.
        
        Args:
            lookback: Number of buckets to use
        
        Returns:
            VPIN value [0, 1]
        """
        if len(self.buckets) < lookback:
            return 0.5
        
        recent = self.buckets[-lookback:]
        total_vol = sum(b['total'] for b in recent)
        
        if total_vol == 0:
            return 0.5
        
        weighted_vpin = sum(b['vpin'] * b['total'] for b in recent) / total_vol
        return weighted_vpin


class StatisticalIndicators:
    """
    Statistical analysis tools for microstructure data.
    """
    
    @staticmethod
    def calculate_autocorrelation(series: pd.Series, 
                                   lags: int = 5) -> Dict:
        """
        Calculate autocorrelation at various lags.
        
        Returns:
            Dictionary with autocorrelation values
        """
        autocorr = {}
        for lag in range(1, lags + 1):
            autocorr[f'lag_{lag}'] = series.autocorr(lag=lag)
        return autocorr
    
    @staticmethod
    def calculate_hurst_exponent(prices: pd.Series,
                                  max_lag: int = 100) -> float:
        """
        Calculate Hurst exponent for mean reversion/trend detection.
        
        H < 0.5: Mean reverting
        H = 0.5: Random walk
        H > 0.5: Trending
        
        Returns:
            Hurst exponent value
        """
        lags = range(2, min(max_lag, len(prices) // 4))
        tau = [np.std(np.subtract(prices[lag:], prices[:-lag])) for lag in lags]
        
        if len(tau) < 2 or any(t == 0 for t in tau):
            return 0.5
        
        reg = np.polyfit(np.log(lags), np.log(tau), 1)
        return reg[0]
    
    @staticmethod
    def calculate_realized_volatility(returns: pd.Series,
                                       window: int = 20) -> float:
        """
        Calculate annualized realized volatility.
        """
        if len(returns) < window:
            return 0.0
        
        recent = returns.iloc[-window:]
        return recent.std() * np.sqrt(252 * 24 * 60)  # Annualized for minute data
    
    @staticmethod
    def calculate_variance_ratio(prices: pd.Series,
                                  q: int = 2) -> float:
        """
        Calculate variance ratio test statistic.
        
        VR < 1: Mean reverting
        VR = 1: Random walk
        VR > 1: Momentum
        """
        log_returns = np.log(prices / prices.shift(1)).dropna()
        
        if len(log_returns) < q * 2:
            return 1.0
        
        var_1 = log_returns.var()
        
        # q-period returns
        q_returns = log_returns.rolling(q).sum().dropna()
        var_q = q_returns.var() / q
        
        return var_q / var_1 if var_1 > 0 else 1.0


def calculate_all_indicators(tick_data: pd.DataFrame,
                            price_data: pd.DataFrame,
                            order_book: Optional[Dict] = None) -> Dict:
    """
    Calculate all available indicators in one call.
    
    Args:
        tick_data: Tick-level trade data
        price_data: OHLCV price data
        order_book: Optional order book data
    
    Returns:
        Dictionary with all indicator values
    """
    indicators = {}
    
    # Flow imbalance
    flow_ind = FlowImbalanceIndicator()
    indicators['volume_imbalance'] = flow_ind.calculate_volume_imbalance(tick_data)
    indicators['par_ratio'] = flow_ind.calculate_passive_aggressive_ratio(tick_data)
    indicators['trade_intensity'] = flow_ind.calculate_trade_intensity(tick_data)
    
    # Absorption detection
    abs_detector = AbsorptionDetector()
    indicators['absorption'] = abs_detector.detect(tick_data, price_data)
    
    # Regime detection
    regime_detector = MicrostructureRegimeDetector()
    indicators['regime'] = regime_detector.detect_regime(tick_data, price_data)
    
    # Statistical indicators
    if len(price_data) > 20:
        returns = price_data['close'].pct_change().dropna()
        indicators['autocorrelation'] = StatisticalIndicators.calculate_autocorrelation(returns)
        indicators['hurst_exponent'] = StatisticalIndicators.calculate_hurst_exponent(price_data['close'])
        indicators['realized_volatility'] = StatisticalIndicators.calculate_realized_volatility(returns)
        indicators['variance_ratio'] = StatisticalIndicators.calculate_variance_ratio(price_data['close'])
    
    # Order book pressure
    if order_book:
        ob_pressure = OrderBookPressureIndex()
        indicators['order_book_pressure'] = ob_pressure.calculate(
            order_book.get('bids', []),
            order_book.get('asks', []),
            price_data['close'].iloc[-1]
        )
    
    return indicators


if __name__ == "__main__":
    # Test indicators
    print("Indicators module loaded successfully")
    
    # Create sample data
    np.random.seed(42)
    n = 1000
    
    tick_data = pd.DataFrame({
        'timestamp': pd.date_range('2024-01-01', periods=n, freq='s'),
        'price': 100 + np.cumsum(np.random.randn(n) * 0.01),
        'size': np.random.exponential(1, n),
        'side': np.random.choice(['buy', 'sell'], n),
        'order_type': np.random.choice(['limit', 'market'], n, p=[0.7, 0.3])
    })
    
    price_data = pd.DataFrame({
        'open': tick_data['price'].iloc[::60].values[:-1],
        'high': tick_data['price'].rolling(60).max().iloc[::60].values[1:],
        'low': tick_data['price'].rolling(60).min().iloc[::60].values[1:],
        'close': tick_data['price'].iloc[::60].values[1:],
        'volume': tick_data['size'].rolling(60).sum().iloc[::60].values[1:]
    })
    
    # Calculate indicators
    indicators = calculate_all_indicators(tick_data, price_data)
    print(f"Calculated {len(indicators)} indicators")
    for key, value in indicators.items():
        print(f"  {key}: {value}")
