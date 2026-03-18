"""
Data Loader Module for PAFI Strategy

Generates synthetic tick data with realistic passive-aggressive flow dynamics.
Models order book microstructure, absorption patterns, and flow toxicity.
"""

import numpy as np
import pandas as pd
from typing import Dict, List, Tuple, Optional
from datetime import datetime, timedelta
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class PAFIDataGenerator:
    """
    Generates synthetic tick data with realistic microstructure patterns.
    
    Models:
    1. Passive limit order flow (maker orders)
    2. Aggressive market order flow (taker orders)
    3. Absorption patterns
    4. Flow toxicity (VPIN-like dynamics)
    5. Bid-ask bounce and microstructure noise
    """
    
    def __init__(self, config: Dict):
        self.config = config
        
        # Price dynamics
        self.drift = config.get('drift', 0.0001)
        self.volatility = config.get('volatility', 0.02)
        self.mean_reversion_speed = config.get('mean_reversion_speed', 0.1)
        
        # Flow dynamics
        self.passive_ratio = config.get('passive_ratio', 0.7)
        self.aggressive_imbalance_mean = config.get('aggressive_imbalance_mean', 0.0)
        self.aggressive_imbalance_std = config.get('aggressive_imbalance_std', 0.3)
        
        # Absorption parameters
        self.absorption_frequency = config.get('absorption_frequency', 0.1)
        self.absorption_strength = config.get('absorption_strength', 2.0)
        
        # Trade size distribution
        self.trade_size_mean = config.get('trade_size_mean', 1.0)
        self.trade_size_std = config.get('trade_size_std', 0.5)
        
        # Tick parameters
        self.ticks_per_minute = config.get('ticks_per_minute', 60)
    
    def generate(self,
                start_date: datetime,
                end_date: datetime,
                initial_price: float = 50000.0) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        Generate synthetic tick and price data.
        
        Args:
            start_date: Start timestamp
            end_date: End timestamp
            initial_price: Starting price
        
        Returns:
            Tuple of (tick_data, price_data)
        """
        logger.info(f"Generating synthetic data from {start_date} to {end_date}")
        
        total_minutes = int((end_date - start_date).total_seconds() / 60)
        total_ticks = total_minutes * self.ticks_per_minute
        
        # Generate timestamps
        timestamps = pd.date_range(start=start_date, periods=total_ticks, freq='s')
        
        # Generate price path with microstructure
        prices = self._generate_price_path(total_ticks, initial_price)
        
        # Generate flow dynamics
        flows = self._generate_flow_dynamics(total_ticks)
        
        # Generate trades
        tick_data = self._generate_trades(timestamps, prices, flows)
        
        # Aggregate to OHLCV
        price_data = self._aggregate_to_ohlcv(tick_data, freq='1min')
        
        logger.info(f"Generated {len(tick_data)} ticks and {len(price_data)} bars")
        
        return tick_data, price_data
    
    def _generate_price_path(self, n: int, initial_price: float) -> np.ndarray:
        """Generate price path with mean reversion and jumps"""
        prices = np.zeros(n)
        prices[0] = initial_price
        
        # Ornstein-Uhlenbeck parameters
        theta = self.mean_reversion_speed
        mu = 0.0
        sigma = self.volatility / np.sqrt(self.ticks_per_minute)
        
        # Generate base path
        for i in range(1, n):
            # Mean reversion component
            drift = theta * (mu - 0) * (1 / self.ticks_per_minute)
            
            # Random component
            diffusion = sigma * np.random.randn()
            
            # Price change
            dp = drift + diffusion
            
            # Add occasional jumps (news events)
            if np.random.random() < 0.001:
                dp += np.random.randn() * self.volatility * 2
            
            prices[i] = prices[i-1] * (1 + dp)
        
        return prices
    
    def _generate_flow_dynamics(self, n: int) -> Dict:
        """Generate passive-aggressive flow dynamics"""
        # Generate regime switches
        regimes = np.zeros(n, dtype=int)
        current_regime = 0
        regime_duration = 0
        
        for i in range(n):
            if regime_duration <= 0:
                # Switch regime
                current_regime = np.random.choice([0, 1, 2], p=[0.6, 0.2, 0.2])
                regime_duration = np.random.randint(100, 500)
            
            regimes[i] = current_regime
            regime_duration -= 1
        
        # Generate flow imbalances based on regime
        passive_imbalance = np.zeros(n)
        aggressive_imbalance = np.zeros(n)
        
        for i in range(n):
            if regimes[i] == 0:  # Normal
                passive_imbalance[i] = np.random.randn() * 0.2
                aggressive_imbalance[i] = np.random.randn() * 0.3
            elif regimes[i] == 1:  # Passive dominant (potential absorption)
                passive_imbalance[i] = np.random.randn() * 0.3 + 0.4
                aggressive_imbalance[i] = np.random.randn() * 0.4 - 0.3
            else:  # Aggressive dominant
                passive_imbalance[i] = np.random.randn() * 0.3 - 0.4
                aggressive_imbalance[i] = np.random.randn() * 0.4 + 0.3
        
        return {
            'regimes': regimes,
            'passive_imbalance': passive_imbalance,
            'aggressive_imbalance': aggressive_imbalance
        }
    
    def _generate_trades(self,
                        timestamps: pd.DatetimeIndex,
                        prices: np.ndarray,
                        flows: Dict) -> pd.DataFrame:
        """Generate tick-level trade data"""
        n = len(timestamps)
        
        trades = []
        
        for i in range(n):
            # Determine if this is passive or aggressive
            is_passive = np.random.random() < self.passive_ratio
            
            # Determine side based on imbalances
            if flows['passive_imbalance'][i] > 0.3:
                # More passive bids = bullish
                side_bias = 0.6
            elif flows['passive_imbalance'][i] < -0.3:
                # More passive asks = bearish
                side_bias = 0.4
            else:
                side_bias = 0.5
            
            if flows['aggressive_imbalance'][i] > 0.3:
                # Aggressive buying
                side_bias += 0.2
            elif flows['aggressive_imbalance'][i] < -0.3:
                # Aggressive selling
                side_bias -= 0.2
            
            side = 'buy' if np.random.random() < side_bias else 'sell'
            order_type = 'limit' if is_passive else 'market'
            
            # Trade size (log-normal distribution)
            size = np.random.lognormal(
                mean=np.log(self.trade_size_mean),
                sigma=self.trade_size_std
            )
            
            # Price with microstructure noise
            if is_passive:
                # Limit orders have slight price improvement
                if side == 'buy':
                    price = prices[i] * (1 - np.random.exponential(0.0001))
                else:
                    price = prices[i] * (1 + np.random.exponential(0.0001))
            else:
                # Market orders have slight slippage
                if side == 'buy':
                    price = prices[i] * (1 + np.random.exponential(0.0002))
                else:
                    price = prices[i] * (1 - np.random.exponential(0.0002))
            
            trades.append({
                'timestamp': timestamps[i],
                'price': price,
                'size': size,
                'side': side,
                'order_type': order_type,
                'passive_imbalance': flows['passive_imbalance'][i],
                'aggressive_imbalance': flows['aggressive_imbalance'][i],
                'regime': flows['regimes'][i]
            })
        
        return pd.DataFrame(trades)
    
    def _aggregate_to_ohlcv(self, 
                           tick_data: pd.DataFrame,
                           freq: str = '1min') -> pd.DataFrame:
        """Aggregate tick data to OHLCV bars"""
        tick_data = tick_data.copy()
        tick_data.set_index('timestamp', inplace=True)
        
        ohlcv = tick_data['price'].resample(freq).ohlc()
        ohlcv['volume'] = tick_data['size'].resample(freq).sum()
        
        ohlcv.reset_index(inplace=True)
        ohlcv.columns = ['timestamp', 'open', 'high', 'low', 'close', 'volume']
        
        return ohlcv.dropna()


class HistoricalDataLoader:
    """
    Loads and preprocesses historical market data.
    
    Supports multiple data formats and sources.
    """
    
    def __init__(self, config: Dict):
        self.config = config
        self.data_path = config.get('data_path', './data')
    
    def load_csv(self, filepath: str) -> pd.DataFrame:
        """Load data from CSV file"""
        df = pd.read_csv(filepath)
        
        # Standardize columns
        df.columns = [col.lower() for col in df.columns]
        
        # Parse timestamps
        if 'timestamp' in df.columns:
            df['timestamp'] = pd.to_datetime(df['timestamp'])
        elif 'date' in df.columns and 'time' in df.columns:
            df['timestamp'] = pd.to_datetime(df['date'] + ' ' + df['time'])
        
        return df
    
    def load_parquet(self, filepath: str) -> pd.DataFrame:
        """Load data from Parquet file"""
        return pd.read_parquet(filepath)
    
    def preprocess_ohlcv(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Preprocess OHLCV data.
        
        Handles missing values, outliers, and format standardization.
        """
        required_cols = ['open', 'high', 'low', 'close', 'volume']
        
        # Check required columns
        for col in required_cols:
            if col not in df.columns:
                raise ValueError(f"Missing required column: {col}")
        
        # Remove rows with missing critical data
        df = df.dropna(subset=['close', 'volume'])
        
        # Handle outliers in OHLC
        for col in ['open', 'high', 'low', 'close']:
            # Remove extreme outliers (beyond 5 std)
            mean = df[col].mean()
            std = df[col].std()
            df = df[abs(df[col] - mean) < 5 * std]
        
        # Ensure logical OHLC relationships
        df['high'] = df[['open', 'high', 'low', 'close']].max(axis=1)
        df['low'] = df[['open', 'high', 'low', 'close']].min(axis=1)
        
        return df.reset_index(drop=True)
    
    def resample(self, 
                df: pd.DataFrame,
                target_freq: str) -> pd.DataFrame:
        """
        Resample data to different timeframe.
        
        Args:
            df: DataFrame with OHLCV data
            target_freq: Target frequency (e.g., '5min', '1h', '1d')
        
        Returns:
            Resampled DataFrame
        """
        df = df.copy()
        df.set_index('timestamp', inplace=True)
        
        resampled = pd.DataFrame({
            'open': df['open'].resample(target_freq).first(),
            'high': df['high'].resample(target_freq).max(),
            'low': df['low'].resample(target_freq).min(),
            'close': df['close'].resample(target_freq).last(),
            'volume': df['volume'].resample(target_freq).sum()
        })
        
        resampled.reset_index(inplace=True)
        return resampled.dropna()


def create_default_data_config() -> Dict:
    """Create default configuration for data generation"""
    return {
        'drift': 0.0001,
        'volatility': 0.02,
        'mean_reversion_speed': 0.1,
        'passive_ratio': 0.7,
        'aggressive_imbalance_mean': 0.0,
        'aggressive_imbalance_std': 0.3,
        'absorption_frequency': 0.1,
        'absorption_strength': 2.0,
        'trade_size_mean': 1.0,
        'trade_size_std': 0.5,
        'ticks_per_minute': 60
    }


if __name__ == "__main__":
    # Test data generation
    print("Data Loader module loaded successfully")
    
    config = create_default_data_config()
    generator = PAFIDataGenerator(config)
    
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 2)
    
    tick_data, price_data = generator.generate(start, end, initial_price=50000)
    
    print(f"\nGenerated {len(tick_data)} ticks")
    print(tick_data.head())
    
    print(f"\nAggregated to {len(price_data)} bars")
    print(price_data.head())
    
    # Flow statistics
    print("\nFlow Statistics:")
    print(f"Passive trades: {(tick_data['order_type'] == 'limit').sum()}")
    print(f"Aggressive trades: {(tick_data['order_type'] == 'market').sum()}")
    print(f"Buy trades: {(tick_data['side'] == 'buy').sum()}")
    print(f"Sell trades: {(tick_data['side'] == 'sell').sum()}")
