"""
Hierarchical Risk Parity (HRP) Allocator

Implements Lopez de Prado's HRP algorithm for stable portfolio allocation.
HRP uses hierarchical clustering and recursive bisection instead of 
covariance matrix inversion, providing more stable out-of-sample performance.

Reference: Lopez de Prado (2016) "Building Diversified Portfolios that 
Outperform Out-of-Sample"
"""

import logging
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import linkage, leaves_list
from scipy.spatial.distance import squareform

logger = logging.getLogger(__name__)


class HRPAllocator:
    """
    Hierarchical Risk Parity portfolio allocator.
    
    HRP addresses the instability of Markowitz optimization by:
    1. Using hierarchical clustering to group similar assets
    2. Allocating top-down via recursive bisection
    3. Never inverting the covariance matrix
    
    This produces more stable allocations that perform better out-of-sample.
    """
    
    def __init__(self, config: Dict[str, Any]):
        """
        Initialize HRP allocator.
        
        Args:
            config: Configuration dictionary containing HRP parameters
        """
        self.config = config.get('hrp', {})
        self.lookback_days = self.config.get('lookback_days', 90)
        self.correlation_method = self.config.get('correlation_method', 'spearman')
        self.linkage_method = self.config.get('linkage_method', 'ward')
        self.allocation_method = self.config.get('allocation_method', 'inverse_variance')
        
        logger.info(f"HRP Allocator initialized: lookback={self.lookback_days}d, "
                   f"method={self.correlation_method}, linkage={self.linkage_method}")
    
    def compute_allocation(
        self,
        returns: Dict[str, pd.Series],
        meta_predictions: Dict[str, float],
        current_regime: str,
        min_observations: int = 30
    ) -> Dict[str, float]:
        """
        Compute HRP allocation weights for all strategies.
        
        Args:
            returns: Dictionary of strategy return series
            meta_predictions: Meta-labeling confidence scores
            current_regime: Current market regime
            min_observations: Minimum observations required
            
        Returns:
            Dictionary mapping strategy names to target weights
        """
        if len(returns) < 2:
            logger.warning("Insufficient strategies for HRP allocation")
            return {name: 1.0 / len(returns) if returns else 0.0 
                    for name in returns.keys()}
        
        # Build returns DataFrame
        returns_df = pd.DataFrame(returns)
        
        # Filter to recent lookback
        if len(returns_df) > self.lookback_days:
            returns_df = returns_df.tail(self.lookback_days)
        
        # Remove strategies with insufficient data
        valid_strategies = returns_df.columns[
            returns_df.count() >= min_observations
        ].tolist()
        
        if len(valid_strategies) < 2:
            logger.warning("Insufficient valid strategies for HRP")
            return {name: 1.0 / len(valid_strategies) for name in valid_strategies}
        
        returns_df = returns_df[valid_strategies].fillna(0)
        
        # Step 1: Compute correlation and distance matrices
        corr_matrix = self._compute_correlation(returns_df)
        dist_matrix = self._correlation_to_distance(corr_matrix)
        
        # Step 2: Hierarchical clustering
        linkage_matrix = self._compute_linkage(dist_matrix)
        
        # Step 3: Get quasi-diagonal ordering
        sorted_indices = leaves_list(linkage_matrix)
        sorted_strategies = [returns_df.columns[i] for i in sorted_indices]
        
        # Step 4: Recursive bisection allocation
        weights = self._recursive_bisection(
            returns_df[sorted_strategies],
            sorted_strategies,
            meta_predictions
        )
        
        # Apply regime constraints
        weights = self._apply_regime_constraints(weights, current_regime)
        
        # Apply capacity constraints
        weights = self._apply_capacity_constraints(weights)
        
        # Normalize to sum to 1
        total_weight = sum(weights.values())
        if total_weight > 0:
            weights = {k: v / total_weight for k, v in weights.items()}
        
        logger.info(f"HRP allocation complete: {len(weights)} strategies, "
                   f"max weight={max(weights.values()):.2%}")
        
        return weights
    
    def _compute_correlation(self, returns_df: pd.DataFrame) -> pd.DataFrame:
        """
        Compute correlation matrix using specified method.
        
        Args:
            returns_df: DataFrame of returns
            
        Returns:
            Correlation matrix
        """
        if self.correlation_method == 'spearman':
            # Spearman rank correlation (more robust to outliers)
            corr = returns_df.corr(method='spearman')
        elif self.correlation_method == 'pearson':
            # Pearson linear correlation
            corr = returns_df.corr(method='pearson')
        else:
            logger.warning(f"Unknown correlation method: {self.correlation_method}, "
                          "defaulting to spearman")
            corr = returns_df.corr(method='spearman')
        
        # Handle NaN correlations
        corr = corr.fillna(0)
        
        return corr
    
    def _correlation_to_distance(self, corr_matrix: pd.DataFrame) -> np.ndarray:
        """
        Convert correlation matrix to distance matrix.
        
        Distance = sqrt(0.5 * (1 - correlation))
        
        Args:
            corr_matrix: Correlation matrix
            
        Returns:
            Distance matrix (condensed form for scipy)
        """
        # Convert correlation to distance
        dist = np.sqrt(0.5 * (1 - corr_matrix))
        
        # Ensure diagonal is zero (work with numpy array, not DataFrame)
        dist_array = np.array(dist.values if hasattr(dist, 'values') else dist, copy=True)
        np.fill_diagonal(dist_array, 0)
        
        # Convert to condensed form (upper triangular, excluding diagonal)
        # This is what scipy.cluster.hierarchy.linkage expects
        condensed_dist = squareform(dist_array, checks=False)
        
        return condensed_dist
    
    def _compute_linkage(self, dist_matrix: np.ndarray) -> np.ndarray:
        """
        Compute hierarchical linkage from distance matrix.
        
        Args:
            dist_matrix: Condensed distance matrix
            
        Returns:
            Linkage matrix
        """
        linkage_matrix = linkage(dist_matrix, method=self.linkage_method)
        return linkage_matrix
    
    def _recursive_bisection(
        self,
        returns_df: pd.DataFrame,
        sorted_strategies: List[str],
        meta_predictions: Dict[str, float],
        cluster_items: Optional[List[str]] = None
    ) -> Dict[str, float]:
        """
        Recursively bisect clusters and allocate using inverse variance.
        
        This is the core HRP algorithm from Lopez de Prado (2016).
        
        Args:
            returns_df: DataFrame of returns
            sorted_strategies: List of strategies in quasi-diagonal order
            meta_predictions: Meta-labeling confidence scores
            cluster_items: Current cluster being processed (None for root)
            
        Returns:
            Dictionary of weights
        """
        if cluster_items is None:
            cluster_items = sorted_strategies
        
        # Base case: single item
        if len(cluster_items) == 1:
            return {cluster_items[0]: 1.0}
        
        # Split cluster in half
        split_idx = len(cluster_items) // 2
        left_items = cluster_items[:split_idx]
        right_items = cluster_items[split_idx:]
        
        # Calculate cluster variances
        left_var = self._get_cluster_variance(returns_df, left_items)
        right_var = self._get_cluster_variance(returns_df, right_items)
        
        # Inverse variance allocation between clusters
        left_weight = 1.0 / left_var if left_var > 0 else 0.5
        right_weight = 1.0 / right_var if right_var > 0 else 0.5
        
        # Normalize
        total_weight = left_weight + right_weight
        left_alloc = left_weight / total_weight
        right_alloc = right_weight / total_weight
        
        # Recursively allocate within each cluster
        left_weights = self._recursive_bisection(
            returns_df, sorted_strategies, meta_predictions, left_items
        )
        right_weights = self._recursive_bisection(
            returns_df, sorted_strategies, meta_predictions, right_items
        )
        
        # Scale by cluster allocation
        weights = {}
        for strategy, weight in left_weights.items():
            meta_conf = meta_predictions.get(strategy, 0.5)
            # Apply meta-labeling confidence as scalar
            weights[strategy] = weight * left_alloc * (0.5 + meta_conf)
        
        for strategy, weight in right_weights.items():
            meta_conf = meta_predictions.get(strategy, 0.5)
            weights[strategy] = weight * right_alloc * (0.5 + meta_conf)
        
        return weights
    
    def _get_cluster_variance(
        self,
        returns_df: pd.DataFrame,
        cluster_items: List[str]
    ) -> float:
        """
        Calculate variance of a cluster (equal-weighted).
        
        Args:
            returns_df: DataFrame of returns
            cluster_items: List of strategies in cluster
            
        Returns:
            Cluster variance
        """
        if len(cluster_items) == 0:
            return 1.0
        
        if len(cluster_items) == 1:
            item = cluster_items[0]
            if item in returns_df.columns:
                return returns_df[item].var()
            return 1.0
        
        # Equal-weighted cluster return
        cluster_returns = returns_df[cluster_items].mean(axis=1)
        return cluster_returns.var()
    
    def _apply_regime_constraints(
        self,
        weights: Dict[str, float],
        current_regime: str
    ) -> Dict[str, float]:
        """
        Apply regime-based constraints to allocations.
        
        Args:
            weights: Proposed weights
            current_regime: Current market regime
            
        Returns:
            Adjusted weights
        """
        regime_config = self.config.get('regime_detection', {}).get('states', {}).get(
            current_regime, {}
        )
        allowed_clusters = regime_config.get('allowed_clusters', [])
        position_scalar = regime_config.get('position_scalar', 1.0)
        
        strategies_config = self.config.get('strategies', {})
        
        adjusted_weights = {}
        for strategy, weight in weights.items():
            strategy_config = strategies_config.get(strategy, {})
            cluster = strategy_config.get('correlation_cluster', 'unknown')
            
            if cluster in allowed_clusters or not allowed_clusters:
                adjusted_weights[strategy] = weight * position_scalar
            else:
                # Strategy not suitable for current regime
                adjusted_weights[strategy] = 0.0
                logger.debug(f"Zeroing {strategy} - not suitable for {current_regime}")
        
        return adjusted_weights
    
    def _apply_capacity_constraints(
        self,
        weights: Dict[str, float]
    ) -> Dict[str, float]:
        """
        Apply capacity limits to strategy allocations.
        
        Args:
            weights: Proposed weights
            
        Returns:
            Adjusted weights
        """
        strategies_config = self.config.get('strategies', {})
        
        adjusted_weights = {}
        for strategy, weight in weights.items():
            strategy_config = strategies_config.get(strategy, {})
            max_alloc = strategy_config.get('max_allocation', 1.0)
            min_alloc = strategy_config.get('min_allocation', 0.0)
            
            # Clip to min/max allocation
            adjusted_weights[strategy] = np.clip(weight, min_alloc, max_alloc)
        
        return adjusted_weights
    
    def get_cluster_assignments(
        self,
        returns: Dict[str, pd.Series]
    ) -> Dict[str, int]:
        """
        Get cluster assignments for all strategies.
        
        Useful for visualization and understanding allocation logic.
        
        Args:
            returns: Dictionary of strategy returns
            
        Returns:
            Dictionary mapping strategy names to cluster IDs
        """
        if len(returns) < 2:
            return {name: 0 for name in returns.keys()}
        
        returns_df = pd.DataFrame(returns)
        if len(returns_df) > self.lookback_days:
            returns_df = returns_df.tail(self.lookback_days)
        
        returns_df = returns_df.fillna(0)
        
        corr_matrix = self._compute_correlation(returns_df)
        dist_matrix = self._correlation_to_distance(corr_matrix)
        linkage_matrix = self._compute_linkage(dist_matrix)
        
        # Cut tree into clusters (using 5 clusters as default)
        from scipy.cluster.hierarchy import fcluster
        clusters = fcluster(linkage_matrix, t=5, criterion='maxclust')
        
        return {returns_df.columns[i]: clusters[i] for i in range(len(clusters))}


def example_usage():
    """Example usage of HRP allocator."""
    # Create sample returns data
    np.random.seed(42)
    n_days = 252
    
    # Generate correlated returns
    strategies = ['mom1', 'mom2', 'mr1', 'mr2', 'arb1']
    
    returns = {}
    for strategy in strategies:
        # Different volatilities for different strategies
        vol = 0.02 if 'arb' in strategy else 0.05
        returns[strategy] = pd.Series(
            np.random.normal(0.001, vol, n_days),
            index=pd.date_range('2023-01-01', periods=n_days, freq='D')
        )
    
    # Add correlation between similar strategies
    returns['mom2'] = 0.7 * returns['mom1'] + 0.3 * np.random.normal(0.001, 0.05, n_days)
    returns['mr2'] = 0.6 * returns['mr1'] + 0.4 * np.random.normal(0.001, 0.03, n_days)
    
    # Configuration
    config = {
        'hrp': {
            'lookback_days': 90,
            'correlation_method': 'spearman',
            'linkage_method': 'ward'
        },
        'strategies': {
            'mom1': {'correlation_cluster': 'momentum', 'max_allocation': 0.25},
            'mom2': {'correlation_cluster': 'momentum', 'max_allocation': 0.25},
            'mr1': {'correlation_cluster': 'mean_reversion', 'max_allocation': 0.20},
            'mr2': {'correlation_cluster': 'mean_reversion', 'max_allocation': 0.20},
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
    
    # Initialize allocator
    allocator = HRPAllocator(config)
    
    # Meta predictions (all neutral)
    meta_predictions = {s: 0.5 for s in strategies}
    
    # Compute allocation
    weights = allocator.compute_allocation(
        returns,
        meta_predictions,
        'trending'
    )
    
    print("\nHRP Allocation Results:")
    print("-" * 40)
    for strategy, weight in sorted(weights.items(), key=lambda x: -x[1]):
        print(f"{strategy:12s}: {weight:6.2%}")
    print("-" * 40)
    print(f"{'Total':12s}: {sum(weights.values()):6.2%}")
    
    # Get cluster assignments
    clusters = allocator.get_cluster_assignments(returns)
    print("\nCluster Assignments:")
    for strategy, cluster in clusters.items():
        print(f"{strategy:12s}: Cluster {cluster}")


if __name__ == "__main__":
    example_usage()
