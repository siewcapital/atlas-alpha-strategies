"""
Unit Tests for PAFI Strategy

Comprehensive test suite covering:
- Flow metric calculations
- Signal generation
- Risk management
- Backtesting components
"""

import unittest
import numpy as np
import pandas as pd
from datetime import datetime, timedelta
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.strategy import PAFIStrategy, FlowMetrics, SignalDirection, Position
from src.indicators import (
    OrderBookPressureIndex,
    FlowImbalanceIndicator,
    AbsorptionDetector,
    VWAPCalculator,
    calculate_all_indicators
)
from src.signal_generator import SignalGenerator, create_default_config
from src.risk_manager import RiskManager, create_default_risk_config
from backtest.data_loader import PAFIDataGenerator, create_default_data_config


class TestFlowMetrics(unittest.TestCase):
    """Test flow metric calculations"""
    
    def test_passive_imbalance_calculation(self):
        """Test passive imbalance calculation"""
        metrics = FlowMetrics(
            timestamp=datetime.now(),
            passive_bid_volume=1000,
            passive_ask_volume=500,
            aggressive_buy_volume=300,
            aggressive_sell_volume=200
        )
        
        # Passive imbalance = (1000 - 500) / 1500 = 0.333
        self.assertAlmostEqual(metrics.passive_imbalance, 1/3, places=3)
    
    def test_aggressive_imbalance_calculation(self):
        """Test aggressive imbalance calculation"""
        metrics = FlowMetrics(
            timestamp=datetime.now(),
            passive_bid_volume=1000,
            passive_ask_volume=500,
            aggressive_buy_volume=300,
            aggressive_sell_volume=200
        )
        
        # Aggressive imbalance = (300 - 200) / 500 = 0.2
        self.assertAlmostEqual(metrics.aggressive_imbalance, 0.2, places=3)
    
    def test_flow_divergence(self):
        """Test flow divergence calculation"""
        metrics = FlowMetrics(
            timestamp=datetime.now(),
            passive_bid_volume=1000,
            passive_ask_volume=500,
            aggressive_buy_volume=300,
            aggressive_sell_volume=200
        )
        
        # Divergence = passive_imbalance - aggressive_imbalance
        expected = 1/3 - 0.2
        self.assertAlmostEqual(metrics.flow_divergence, expected, places=3)
    
    def test_absorption_ratio(self):
        """Test absorption ratio calculation"""
        metrics = FlowMetrics(
            timestamp=datetime.now(),
            passive_bid_volume=1000,
            passive_ask_volume=500,
            aggressive_buy_volume=300,
            aggressive_sell_volume=200
        )
        
        # Absorption ratio = 1500 / 500 = 3.0
        self.assertAlmostEqual(metrics.absorption_ratio, 3.0, places=3)


class TestPAFIStrategy(unittest.TestCase):
    """Test PAFI strategy logic"""
    
    def setUp(self):
        """Set up test fixtures"""
        self.config = {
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
        self.strategy = PAFIStrategy(self.config)
    
    def test_detect_absorption_long_signal(self):
        """Test absorption detection for long signal"""
        # Bid absorption: aggressive sells absorbed by passive bids
        metrics = FlowMetrics(
            timestamp=datetime.now(),
            passive_bid_volume=1000,   # High passive bids (PI = 0.67)
            passive_ask_volume=500,    
            aggressive_buy_volume=100, # Low aggressive buys
            aggressive_sell_volume=900 # High aggressive sells (AI = -0.80)
        )
        
        direction = self.strategy.detect_absorption(
            metrics, price_change=0.005, price_volatility=0.02
        )
        
        # Should detect bid absorption (passive bids absorbing aggressive sells)
        self.assertEqual(direction, SignalDirection.LONG)
    
    def test_detect_absorption_short_signal(self):
        """Test absorption detection for short signal"""
        # Ask absorption: aggressive buys absorbed by passive asks
        metrics = FlowMetrics(
            timestamp=datetime.now(),
            passive_bid_volume=500,
            passive_ask_volume=1000,   # High passive asks (PI = -0.33)
            aggressive_buy_volume=900, # High aggressive buys (AI = 0.80)
            aggressive_sell_volume=100 # Low aggressive sells
        )
        
        direction = self.strategy.detect_absorption(
            metrics, price_change=0.005, price_volatility=0.02
        )
        
        # Should detect ask absorption (passive asks absorbing aggressive buys)
        self.assertEqual(direction, SignalDirection.SHORT)
    
    def test_detect_absorption_no_signal(self):
        """Test absorption detection with no signal"""
        metrics = FlowMetrics(
            timestamp=datetime.now(),
            passive_bid_volume=500,
            passive_ask_volume=500,
            aggressive_buy_volume=500,
            aggressive_sell_volume=500
        )
        
        direction = self.strategy.detect_absorption(
            metrics, price_change=0.005, price_volatility=0.02
        )
        
        # No absorption pattern
        self.assertIsNone(direction)
    
    def test_position_size_calculation(self):
        """Test position size calculation"""
        size = self.strategy.calculate_position_size(
            signal_strength=0.8,
            current_equity=100000
        )
        
        # Should be positive and within limits
        self.assertGreater(size, 0)
        self.assertLessEqual(size, 100000 * 0.3)  # Max position size
    
    def test_kelly_criterion(self):
        """Test Kelly criterion in position sizing"""
        # Add some synthetic trade history
        for _ in range(10):
            self.strategy.trade_history.append(type('Trade', (), {
                'pnl': 100 if np.random.random() > 0.4 else -50
            })())
        
        size1 = self.strategy.calculate_position_size(
            signal_strength=0.8,
            current_equity=100000
        )
        
        # Should use Kelly-adjusted sizing
        self.assertGreater(size1, 0)


class TestIndicators(unittest.TestCase):
    """Test indicator calculations"""
    
    def setUp(self):
        """Set up test data"""
        np.random.seed(42)
        n = 1000
        
        self.tick_data = pd.DataFrame({
            'timestamp': pd.date_range('2024-01-01', periods=n, freq='s'),
            'price': 100 + np.cumsum(np.random.randn(n) * 0.01),
            'size': np.random.exponential(1, n),
            'side': np.random.choice(['buy', 'sell'], n),
            'order_type': np.random.choice(['limit', 'market'], n, p=[0.7, 0.3])
        })
        
        # Aggregate to bars
        self.price_data = pd.DataFrame({
            'timestamp': pd.date_range('2024-01-01', periods=20, freq='1min'),
            'open': np.random.randn(20) * 0.5 + 100,
            'high': np.random.randn(20) * 0.5 + 101,
            'low': np.random.randn(20) * 0.5 + 99,
            'close': np.random.randn(20) * 0.5 + 100,
            'volume': np.random.exponential(100, 20)
        })
    
    def test_order_book_pressure(self):
        """Test order book pressure calculation"""
        obp = OrderBookPressureIndex(depth_levels=5)
        
        bids = [(99.5, 100), (99.0, 200), (98.5, 300)]
        asks = [(100.5, 100), (101.0, 200), (101.5, 300)]
        
        pressure = obp.calculate(bids, asks, 100.0)
        
        # Should be between -1 and 1
        self.assertGreaterEqual(pressure, -1)
        self.assertLessEqual(pressure, 1)
    
    def test_flow_imbalance(self):
        """Test flow imbalance calculation"""
        fii = FlowImbalanceIndicator()
        
        result = fii.calculate_volume_imbalance(self.tick_data)
        
        self.assertIn('imbalance', result)
        self.assertIn('buy_volume', result)
        self.assertIn('sell_volume', result)
        
        # Imbalance should be between -1 and 1
        self.assertGreaterEqual(result['imbalance'], -1)
        self.assertLessEqual(result['imbalance'], 1)
    
    def test_vwap_calculation(self):
        """Test VWAP calculation"""
        vwap_calc = VWAPCalculator()
        
        vwap_series = vwap_calc.calculate_historical(self.price_data)
        
        self.assertEqual(len(vwap_series), len(self.price_data))
        self.assertTrue(all(vwap_series > 0))
    
    def test_absorption_detection(self):
        """Test absorption detection"""
        detector = AbsorptionDetector(
            volume_threshold=100,
            price_impact_threshold=0.01
        )
        
        pattern = detector.detect(self.tick_data, self.price_data)
        
        # Pattern may or may not be detected depending on random data
        if pattern:
            self.assertIn('type', pattern)
            self.assertIn('intensity', pattern)


class TestSignalGenerator(unittest.TestCase):
    """Test signal generation"""
    
    def setUp(self):
        """Set up test fixtures"""
        self.config = create_default_config()
        self.generator = SignalGenerator(self.config)
        
        # Create test data
        np.random.seed(42)
        n = 500
        
        self.tick_data = pd.DataFrame({
            'timestamp': pd.date_range('2024-01-01', periods=n, freq='s'),
            'price': 100 + np.cumsum(np.random.randn(n) * 0.01),
            'size': np.random.exponential(1, n),
            'side': np.random.choice(['buy', 'sell'], n),
            'order_type': np.random.choice(['limit', 'market'], n, p=[0.7, 0.3])
        })
        
        self.price_data = pd.DataFrame({
            'timestamp': pd.date_range('2024-01-01', periods=20, freq='1min'),
            'open': np.random.randn(20) * 0.5 + 100,
            'high': np.random.randn(20) * 0.5 + 101,
            'low': np.random.randn(20) * 0.5 + 99,
            'close': np.random.randn(20) * 0.5 + 100,
            'volume': np.random.exponential(100, 20)
        })
    
    def test_flow_divergence_score(self):
        """Test flow divergence score calculation"""
        score, divergence = self.generator.calculate_flow_divergence_score(
            passive_imbalance=0.5,
            aggressive_imbalance=-0.3
        )
        
        # Divergence = 0.5 - (-0.3) = 0.8
        self.assertAlmostEqual(divergence, 0.8, places=3)
        self.assertGreater(score, 0)
    
    def test_confidence_calculation(self):
        """Test confidence score calculation"""
        factor_scores = {
            'flow_divergence': 0.8,
            'absorption_pattern': 0.7,
            'regime_alignment': 0.6,
            'statistical_confirmation': 0.5,
            'order_book_pressure': 0.4
        }
        
        confidence = self.generator.calculate_confidence(factor_scores)
        
        # Should be between 0 and 1
        self.assertGreaterEqual(confidence, 0)
        self.assertLessEqual(confidence, 1)
    
    def test_signal_generation(self):
        """Test signal generation"""
        signal = self.generator.generate_signal(
            self.tick_data,
            self.price_data,
            current_position=None
        )
        
        # May or may not generate signal depending on random data
        if signal:
            self.assertGreaterEqual(signal.confidence, 0)
            self.assertLessEqual(signal.confidence, 1)
            self.assertGreaterEqual(signal.strength, 0)
            self.assertLessEqual(signal.strength, 1)


class TestRiskManager(unittest.TestCase):
    """Test risk management"""
    
    def setUp(self):
        """Set up test fixtures"""
        self.config = create_default_risk_config()
        self.rm = RiskManager(self.config)
        self.rm.initialize(100000)
    
    def test_position_size_limits(self):
        """Test position size limits"""
        size, allowed = self.rm.calculate_position_size(
            signal_confidence=0.8,
            signal_strength=1.0,
            current_volatility=0.02,
            stop_loss_distance=0.015
        )
        
        self.assertTrue(allowed)
        self.assertGreater(size, 0)
        
        # Should not exceed max risk
        max_risk = 100000 * 0.03  # max_risk_per_trade
        max_position = max_risk / 0.015  # stop loss distance
        self.assertLessEqual(size, max_position)
    
    def test_drawdown_calculation(self):
        """Test drawdown calculation"""
        self.rm.peak_equity = 100000
        self.rm.current_equity = 90000
        
        dd = self.rm.get_current_drawdown()
        
        self.assertAlmostEqual(dd, 0.10, places=4)
    
    def test_circuit_breaker(self):
        """Test circuit breaker triggers"""
        self.rm.peak_equity = 100000
        self.rm.current_equity = 84000  # 16% drawdown
        
        self.rm._check_circuit_breakers(datetime.now())
        
        # Should trigger circuit breaker (max is 15%)
        self.assertTrue(self.rm.trading_halted)
    
    def test_trading_halted_blocks_orders(self):
        """Test that halted trading blocks new orders"""
        self.rm.trading_halted = True
        
        size, allowed = self.rm.calculate_position_size(
            signal_confidence=0.8,
            signal_strength=1.0,
            current_volatility=0.02,
            stop_loss_distance=0.015
        )
        
        self.assertFalse(allowed)
        self.assertEqual(size, 0)


class TestDataGeneration(unittest.TestCase):
    """Test synthetic data generation"""
    
    def setUp(self):
        """Set up test fixtures"""
        self.config = create_default_data_config()
        self.generator = PAFIDataGenerator(self.config)
    
    def test_data_generation(self):
        """Test data generation"""
        start = datetime(2024, 1, 1)
        end = datetime(2024, 1, 2)
        
        tick_data, price_data = self.generator.generate(start, end, initial_price=50000)
        
        # Check basic properties
        self.assertGreater(len(tick_data), 0)
        self.assertGreater(len(price_data), 0)
        
        # Check required columns
        self.assertIn('timestamp', tick_data.columns)
        self.assertIn('price', tick_data.columns)
        self.assertIn('size', tick_data.columns)
        self.assertIn('side', tick_data.columns)
        self.assertIn('order_type', tick_data.columns)
    
    def test_flow_dynamics(self):
        """Test that flow dynamics are generated"""
        start = datetime(2024, 1, 1)
        end = datetime(2024, 1, 2)
        
        tick_data, _ = self.generator.generate(start, end, initial_price=50000)
        
        # Check flow columns
        self.assertIn('passive_imbalance', tick_data.columns)
        self.assertIn('aggressive_imbalance', tick_data.columns)
        self.assertIn('regime', tick_data.columns)
        
        # Check regime values
        self.assertTrue(all(tick_data['regime'].isin([0, 1, 2])))


def run_tests():
    """Run all tests"""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    # Add all test classes
    suite.addTests(loader.loadTestsFromTestCase(TestFlowMetrics))
    suite.addTests(loader.loadTestsFromTestCase(TestPAFIStrategy))
    suite.addTests(loader.loadTestsFromTestCase(TestIndicators))
    suite.addTests(loader.loadTestsFromTestCase(TestSignalGenerator))
    suite.addTests(loader.loadTestsFromTestCase(TestRiskManager))
    suite.addTests(loader.loadTestsFromTestCase(TestDataGeneration))
    
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    
    return result.wasSuccessful()


if __name__ == '__main__':
    success = run_tests()
    sys.exit(0 if success else 1)
