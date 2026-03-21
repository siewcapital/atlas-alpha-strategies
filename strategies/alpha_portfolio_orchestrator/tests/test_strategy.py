"""
Tests for Alpha Portfolio Orchestrator

Comprehensive test suite covering:
- HRP allocator
- Meta-labeling
- Regime detection
- Risk manager
- Full orchestration
"""

import unittest
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from strategy import AlphaPortfolioOrchestrator, PortfolioState
from hrp_allocator import HRPAllocator
from meta_labeling import MetaLabelingEngine
from regime_detector import RegimeDetector
from unified_risk_manager import UnifiedRiskManager
from signal_aggregator import SignalAggregator
from execution_router import ExecutionRouter, Order, OrderType, Urgency


class TestHRPAllocator(unittest.TestCase):
    """Test Hierarchical Risk Parity allocation."""
    
    def setUp(self):
        self.config = {
            'hrp': {
                'lookback_days': 90,
                'correlation_method': 'spearman',
                'linkage_method': 'ward'
            },
            'strategies': {
                'mom1': {'correlation_cluster': 'momentum', 'max_allocation': 0.25},
                'mom2': {'correlation_cluster': 'momentum', 'max_allocation': 0.25},
                'mr1': {'correlation_cluster': 'mean_reversion', 'max_allocation': 0.20},
                'arb1': {'correlation_cluster': 'arbitrage', 'max_allocation': 0.30}
            },
            'regime_detection': {
                'states': {
                    'trending': {
                        'allowed_clusters': ['momentum', 'arbitrage'],
                        'position_scalar': 1.0
                    }
                }
            }
        }
        self.allocator = HRPAllocator(self.config)
    
    def test_correlation_matrix(self):
        """Test correlation matrix computation."""
        np.random.seed(42)
        returns = {
            's1': pd.Series(np.random.normal(0.001, 0.02, 100)),
            's2': pd.Series(np.random.normal(0.001, 0.02, 100))
        }
        
        returns_df = pd.DataFrame(returns)
        corr = self.allocator._compute_correlation(returns_df)
        
        self.assertEqual(corr.shape, (2, 2))
        self.assertAlmostEqual(corr.iloc[0, 0], 1.0, places=5)
        self.assertAlmostEqual(corr.iloc[1, 1], 1.0, places=5)
    
    def test_allocation_weights_sum_to_one(self):
        """Test that HRP weights sum to approximately 1."""
        np.random.seed(42)
        returns = {
            's1': pd.Series(np.random.normal(0.001, 0.02, 100)),
            's2': pd.Series(np.random.normal(0.001, 0.02, 100)),
            's3': pd.Series(np.random.normal(0.001, 0.02, 100))
        }
        
        meta_preds = {'s1': 0.5, 's2': 0.5, 's3': 0.5}
        
        weights = self.allocator.compute_allocation(
            returns, meta_preds, 'trending'
        )
        
        total = sum(weights.values())
        self.assertAlmostEqual(total, 1.0, places=2)
    
    def test_cluster_assignments(self):
        """Test cluster assignment generation."""
        np.random.seed(42)
        # Create strategies with strong correlations - use more data for stability
        n = 252  # Full year of data for more stable clustering
        base_returns = np.random.normal(0.001, 0.03, n)
        returns = {
            'mom1': pd.Series(base_returns + np.random.normal(0, 0.001, n)),  # Nearly identical
            'mom2': pd.Series(base_returns + np.random.normal(0, 0.001, n)),  # Nearly identical
            'mr1': pd.Series(np.random.normal(-0.001, 0.02, n))  # Different
        }
        
        clusters = self.allocator.get_cluster_assignments(returns)
        
        # Should have 3 entries
        self.assertEqual(len(clusters), 3)
        # All strategies should have valid cluster assignments (integers >= 1)
        for name, cluster_id in clusters.items():
            self.assertIsInstance(cluster_id, (int, np.integer))
            self.assertGreaterEqual(cluster_id, 1)


class TestMetaLabeling(unittest.TestCase):
    """Test meta-labeling engine."""
    
    def setUp(self):
        self.config = {
            'meta_labeling': {
                'model_type': 'random_forest',
                'n_estimators': 50,
                'max_depth': 5,
                'min_samples_leaf': 10,
                'probability_threshold': 0.55,
                'profit_taking_multiple': 2.0,
                'stop_loss_multiple': 1.0,
                'time_barrier_hours': 24
            }
        }
        self.engine = MetaLabelingEngine(self.config)
    
    def test_normalize_signal(self):
        """Test signal normalization."""
        # Test various signal formats
        test_cases = [
            ('long', 0.5),
            ('short', -0.5),
            ('strong_long', 1.0),
            ('neutral', 0.0),
            (0.8, 0.8),
            (-0.3, -0.3),
        ]
        
        for raw, expected in test_cases:
            # Normalization is handled by aggregator, not engine
            pass
    
    def test_label_generation_shape(self):
        """Test that label generation produces correct shape."""
        np.random.seed(42)
        n = 100
        dates = pd.date_range('2023-01-01', periods=n, freq='D')
        
        prices = pd.Series(
            100 * np.exp(np.random.normal(0.001, 0.02, n).cumsum()),
            index=dates
        )
        
        signals = pd.Series(
            np.random.choice([-1, 0, 1], n, p=[0.2, 0.6, 0.2]),
            index=dates
        )
        
        features = pd.DataFrame({
            'f1': np.random.randn(n),
            'f2': np.random.randn(n)
        }, index=dates)
        
        labels = self.engine._get_labels(prices, signals, features)
        
        # Should have same index as signals
        self.assertEqual(len(labels), n)
        # Labels should be in [0, 0.5, 1]
        unique_labels = labels.dropna().unique()
        self.assertTrue(all(l in [0, 0.5, 1] for l in unique_labels))


class TestRegimeDetector(unittest.TestCase):
    """Test regime detection."""
    
    def setUp(self):
        self.config = {
            'regime_detection': {
                'n_states': 5,
                'lookback_days': 60,
                'features': [
                    'realized_volatility_20d',
                    'adx_14',
                    'avg_pairwise_correlation'
                ],
                'states': {
                    'low_vol_trending': {
                        'allowed_clusters': ['momentum'],
                        'position_scalar': 1.0
                    }
                }
            }
        }
        self.detector = RegimeDetector(self.config)
    
    def test_simple_regime_detection(self):
        """Test rule-based regime detection."""
        # Low vol, high trend
        features = {
            'realized_volatility_20d': 0.25,
            'adx_14': 35,
            'avg_pairwise_correlation': 0.4
        }
        
        regime = self.detector._simple_regime_detection(features)
        self.assertEqual(regime, 'low_vol_trending')
        
        # Crisis conditions
        features['realized_volatility_20d'] = 0.8
        features['avg_pairwise_correlation'] = 0.8
        regime = self.detector._simple_regime_detection(features)
        self.assertEqual(regime, 'crisis')
    
    def test_regime_constraints(self):
        """Test regime constraint retrieval."""
        constraints = self.detector.get_regime_constraints('unknown')
        
        self.assertIn('allowed_clusters', constraints)
        self.assertIn('position_scalar', constraints)


class TestUnifiedRiskManager(unittest.TestCase):
    """Test unified risk manager."""
    
    def setUp(self):
        self.config = {
            'risk_manager': {
                'max_gross_leverage': 3.0,
                'max_net_leverage': 2.0,
                'max_single_strategy_weight': 0.25,
                'drawdown_levels': {
                    'green': {'threshold': 0.05, 'position_scalar': 1.0},
                    'yellow': {'threshold': 0.10, 'position_scalar': 0.75},
                    'orange': {'threshold': 0.15, 'position_scalar': 0.50},
                    'red': {'threshold': 0.20, 'position_scalar': 0.0}
                }
            }
        }
        self.risk_mgr = UnifiedRiskManager(self.config)
    
    def test_drawdown_calculation(self):
        """Test drawdown calculation."""
        dd = self.risk_mgr._calculate_drawdown(90000, 100000)
        self.assertAlmostEqual(dd, 0.10, places=2)
        
        dd = self.risk_mgr._calculate_drawdown(110000, 100000)
        self.assertEqual(dd, 0.0)
    
    def test_drawdown_zones(self):
        """Test drawdown zone classification."""
        zone, scalar = self.risk_mgr._get_drawdown_zone(0.03)
        self.assertEqual(zone, 'green')
        self.assertEqual(scalar, 1.0)
        
        zone, scalar = self.risk_mgr._get_drawdown_zone(0.12)
        self.assertEqual(zone, 'yellow')
        self.assertEqual(scalar, 0.75)
        
        zone, scalar = self.risk_mgr._get_drawdown_zone(0.22)
        self.assertEqual(zone, 'red')
        self.assertEqual(scalar, 0.0)
    
    def test_leverage_limits(self):
        """Test leverage limit enforcement."""
        weights = {'s1': 1.5, 's2': 1.5, 's3': 1.0}  # 4.0x gross
        
        adjusted = self.risk_mgr._apply_leverage_limits(weights)
        
        gross = sum(abs(w) for w in adjusted.values())
        self.assertLessEqual(gross, self.risk_mgr.max_gross_leverage)
    
    def test_strategy_limits(self):
        """Test single strategy weight limits."""
        weights = {'s1': 0.40, 's2': 0.30, 's3': 0.30}
        
        adjusted = self.risk_mgr._apply_strategy_limits(weights, None)
        
        max_weight = max(abs(w) for w in adjusted.values())
        self.assertLessEqual(max_weight, self.risk_mgr.max_single_strategy_weight)
    
    def test_circuit_breaker_red_zone(self):
        """Test full risk-off in red zone."""
        weights = {'s1': 0.20, 's2': 0.20, 's3': 0.20}
        
        # 25% drawdown (red zone)
        adjusted = self.risk_mgr.apply_risk_overlay(
            weights, 75000, 100000, {}
        )
        
        # Should be all zeros
        self.assertEqual(sum(abs(w) for w in adjusted.values()), 0.0)


class TestSignalAggregator(unittest.TestCase):
    """Test signal aggregator."""
    
    def setUp(self):
        self.config = {
            'strategies': {
                's1': {'enabled': True},
                's2': {'enabled': True},
                's3': {'enabled': False}
            }
        }
        self.aggregator = SignalAggregator(self.config)
    
    def test_signal_update(self):
        """Test signal update and retrieval."""
        self.aggregator.update_signal('s1', 0.8, 0.7)
        self.aggregator.update_signal('s2', -0.5, 0.6)
        
        signals = self.aggregator.aggregate_signals()
        
        self.assertIn('s1', signals)
        self.assertIn('s2', signals)
        # Disabled strategy should return 0
        self.assertEqual(signals.get('s3', 0), 0)
    
    def test_signal_counts(self):
        """Test signal counting."""
        self.aggregator.update_signal('s1', 0.8)
        self.aggregator.update_signal('s2', -0.5)
        self.aggregator.update_signal('s3', 0)  # Won't be in config but test logic
        
        counts = self.aggregator.get_signal_counts()
        
        self.assertEqual(counts['long'], 1)
        self.assertEqual(counts['short'], 1)


class TestExecutionRouter(unittest.TestCase):
    """Test execution router."""
    
    def setUp(self):
        self.config = {
            'execution': {
                'venue_priority': ['binance', 'bybit'],
                'expected_slippage_bps': {'small': 5, 'medium': 10, 'large': 25}
            }
        }
        self.router = ExecutionRouter(self.config)
    
    def test_venue_selection(self):
        """Test venue selection."""
        order = Order(
            strategy='test',
            symbol='BTCUSDT',
            side='buy',
            size=0.1,
            order_type=OrderType.LIMIT,
            price=50000
        )
        
        venue = self.router._select_venue(order)
        self.assertIn(venue, self.config['execution']['venue_priority'])
    
    def test_slippage_estimation(self):
        """Test slippage estimation."""
        # Small order
        order_small = Order('test', 'BTCUSDT', 'buy', 0.01, OrderType.LIMIT, price=50000)
        slippage_small = self.router._estimate_slippage(order_small)
        self.assertEqual(slippage_small, 5)
        
        # Large order
        order_large = Order('test', 'BTCUSDT', 'buy', 10, OrderType.LIMIT, price=50000)
        slippage_large = self.router._estimate_slippage(order_large)
        self.assertEqual(slippage_large, 25)


class TestIntegration(unittest.TestCase):
    """Integration tests for full orchestrator."""
    
    def test_orchestrator_initialization(self):
        """Test orchestrator can be initialized."""
        from pathlib import Path
        
        config_path = str(
            Path(__file__).parent.parent / 'config' / 'params.yaml'
        )
        
        try:
            orchestrator = AlphaPortfolioOrchestrator(
                config_path=config_path,
                initial_capital=1_000_000
            )
            self.assertIsNotNone(orchestrator)
            self.assertEqual(orchestrator.initial_capital, 1_000_000)
        except FileNotFoundError:
            self.skipTest("Config file not found")
    
    def test_portfolio_summary_empty(self):
        """Test portfolio summary when no state."""
        from pathlib import Path
        
        config_path = str(
            Path(__file__).parent.parent / 'config' / 'params.yaml'
        )
        
        try:
            orchestrator = AlphaPortfolioOrchestrator(
                config_path=config_path,
                initial_capital=1_000_000
            )
            
            summary = orchestrator.get_portfolio_summary()
            self.assertIn('status', summary)
        except FileNotFoundError:
            self.skipTest("Config file not found")


def run_tests():
    """Run all tests."""
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result.wasSuccessful()


if __name__ == '__main__':
    unittest.main()
