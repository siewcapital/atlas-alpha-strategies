import numpy as np
from typing import Dict, Any

class RiskManager:
    """
    Manages risk for the Polymarket-Binance Probability Arbitrage (PBPA) strategy.
    Handles position sizing, delta-neutrality, and stop-loss/take-profit logic.
    """
    
    def __init__(self, config: Dict[str, Any]):
        """
        Initialize the risk manager with a configuration dictionary.
        
        Args:
            config (Dict[str, Any]): Strategy parameters from params.yaml.
        """
        self.config = config
        self.max_pos_usd = config.get("parameters", {}).get("max_position_size_usd", 10000)
        self.kelly_fraction = config.get("parameters", {}).get("kelly_fraction", 0.5)
        self.max_drawdown = config.get("risk_management", {}).get("max_drawdown", 0.10)
        self.daily_loss_limit = config.get("risk_management", {}).get("daily_loss_limit", 0.02)
        
        # State variables
        self.current_drawdown = 0.0
        self.daily_pnl = 0.0
        self.consecutive_losses = 0
        self.is_halted = False

    def calculate_position_size(self, p_theo: float, p_poly: float, account_equity: float) -> float:
        """
        Calculates the position size based on the edge and Kelly Criterion.
        Kelly = (Edge / Odds) * Fraction
        For a binary option paying $1, Odds = 1 / p_poly - 1.
        Edge = p_theo / p_poly - 1.
        Simplified Kelly = (p_theo - p_poly) / (1 - p_poly)
        
        Args:
            p_theo (float): Theoretical probability.
            p_poly (float): Polymarket price.
            account_equity (float): Total portfolio equity.
            
        Returns:
            float: Recommended position size in USD.
        """
        if self.is_halted:
            return 0.0
            
        edge = p_theo - p_poly
        
        if edge <= 0:
            return 0.0
            
        # Standard Kelly for binary outcomes
        kelly_size = (p_theo - p_poly) / (1 - p_poly)
        
        # Apply fractional Kelly for safety
        safe_size = kelly_size * self.kelly_fraction
        
        # Cap by maximum position size
        recommended_usd = min(safe_size * account_equity, self.max_pos_usd)
        
        return float(max(0.0, recommended_usd))

    def get_hedge_ratio(self, delta: float, p_theo: float, p_poly: float) -> float:
        """
        Calculates the amount of the underlying perp to hedge.
        Delta measures sensitivity to price changes. 
        If we long a binary call, we need to short delta units of the underlying.
        
        Args:
            delta (float): Binary option delta (from ProbabilityEngine).
            p_theo (float): Theoretical probability.
            p_poly (float): Polymarket price.
            
        Returns:
            float: Hedge amount in underlying units.
        """
        if not self.config.get("risk_management", {}).get("delta_neutral", True):
            return 0.0
            
        # We short the delta to be neutral.
        return -delta

    def check_risk_limits(self, equity: float, peak_equity: float, pnl: float) -> bool:
        """
        Checks if any risk limits have been breached.
        
        Args:
            equity (float): Current equity.
            peak_equity (float): Peak equity since inception.
            pnl (float): Realized/unrealized profit/loss.
            
        Returns:
            bool: True if safe to continue, False if halted.
        """
        # Calculate drawdown
        if peak_equity > 0:
            self.current_drawdown = (peak_equity - equity) / peak_equity
        
        if self.current_drawdown >= self.max_drawdown:
            self.is_halted = True
            return False
            
        if pnl <= -self.daily_loss_limit * equity:
            self.is_halted = True
            return False
            
        return not self.is_halted

    def update_performance(self, pnl: float):
        """
        Updates performance metrics after a trade or period.
        
        Args:
            pnl (float): Realized profit or loss.
        """
        self.daily_pnl += pnl
        
        if pnl < 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0
            
        if self.consecutive_losses >= 3:
            # Maybe implement a cooling period here?
            pass

    def reset_daily_limits(self):
        """Resets daily limits at the start of a new day."""
        self.daily_pnl = 0.0
        self.is_halted = False
