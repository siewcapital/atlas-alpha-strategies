import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from typing import Dict, Any, List
from src.strategy import PBPA_Strategy
import os

class BacktestEngine:
    """
    Backtest engine for the Polymarket-Binance Probability Arbitrage (PBPA) strategy.
    Simulates price dynamics and strategy execution.
    """
    
    def __init__(self, config: Dict[str, Any]):
        """
        Initialize the backtest engine with a configuration dictionary.
        
        Args:
            config (Dict[str, Any]): Strategy parameters from params.yaml.
        """
        self.config = config
        self.strategy = PBPA_Strategy(config)
        self.results_dir = "strategies/pbpa_arbitrage/results"
        os.makedirs(self.results_dir, exist_ok=True)

    def generate_synthetic_data(self, periods: int = 2000, strike: float = 65000.0, 
                                 expiry_years: float = 0.05, lag: int = 15) -> pd.DataFrame:
        """
        Generates realistic synthetic data for backtesting.
        Binance price follows a random walk with drift.
        Polymarket price lags Binance and follows a sticky belief model.
        
        Args:
            periods (int): Number of time periods to simulate.
            strike (float): Strike price (K) for the prediction market.
            expiry_years (float): Initial time to expiry.
            lag (int): Number of periods the prediction market lags.
            
        Returns:
            pd.DataFrame: Simulation data.
        """
        # Binance Price (S)
        S = np.zeros(periods)
        S[0] = strike * 0.98  # Start slightly below strike
        dt = 1 / (365 * 24 * 60) # 1-minute steps
        mu = 0.01  # 1% drift
        sigma = 0.65 # 65% annualized volatility
        
        for i in range(1, periods):
            z = np.random.normal(0, 1)
            S[i] = S[i-1] * np.exp((mu - 0.5 * sigma**2) * dt + sigma * np.sqrt(dt) * z)
            
        # Theoretical Probability (P_theo)
        p_theo = np.zeros(periods)
        for i in range(periods):
            T = max(0, expiry_years - i * dt)
            p_theo[i] = self.strategy.prob_engine.calculate_binary_call_probability(S[i], strike, T, sigma)
            
        # Polymarket Price (P_poly) - Lagged and Sticky
        p_poly = np.zeros(periods)
        p_poly[:lag] = p_theo[0]
        
        for i in range(lag, periods):
            # Polymarket price lags by 'lag' periods and updates slowly
            p_poly[i] = 0.8 * p_poly[i-1] + 0.2 * p_theo[i-lag]
            
        # Time to Expiry (T)
        T = np.linspace(expiry_years, 0, periods)
        
        df = pd.DataFrame({
            "timestamp": pd.date_range(start="2026-03-18", periods=periods, freq="1min"),
            "S": S,
            "K": strike,
            "T": T,
            "sigma": sigma,
            "p_theo": p_theo,
            "p_poly": p_poly
        })
        
        return df

    def run(self, df: pd.DataFrame):
        """
        Runs the backtest on the provided data.
        
        Args:
            df (pd.DataFrame): Simulation data from generate_synthetic_data.
        """
        print(f"Starting Backtest (PBPA) - {len(df)} periods...")
        
        # Performance tracking
        equity_curve = []
        drawdown_curve = []
        
        for i in range(len(df)):
            row = df.iloc[i]
            
            # 1. Process Tick
            signal = self.strategy.process_tick(
                row["S"], row["K"], row["T"], row["sigma"], row["p_poly"], row["timestamp"]
            )
            
            # 2. Execute Entry if signal exists and no open positions
            if signal and not self.strategy.positions:
                self.strategy.execute_trade(signal)
            
            # 3. Process Open Positions & Exits
            if self.strategy.positions:
                pos = self.strategy.positions[0] # Single-position strategy for simplicity
                
                # Exit logic: Convergence or Pin Risk Management (exiting before expiry)
                # T < 0.0005 is approx 4 hours before expiry for a 1-day market
                # In practice, binary arbs close when spreads narrow, not just at expiry.
                spread = abs(row["p_theo"] - row["p_poly"])
                if spread < 0.01 or row["T"] <= 0.0005:
                    # Calculate PnL based on current market price (not settlement)
                    # This simulates a more realistic exit in the market before expiry
                    # where the trader exits when the arb opportunity is gone.
                    
                    # Exit price on Polymarket
                    exit_p = row["p_poly"]
                    
                    # Prediction Leg PnL: (Exit Price - Entry Price) * Position Size
                    pos_pnl = pos["pos_size_usd"] * (exit_p - pos["p_poly"])
                    
                    # Hedge Leg PnL (Short Delta on Binance Perp)
                    # Hedge PnL = HedgeAmount * (S_entry - S_exit)
                    hedge_pnl = pos["hedge_amount"] * (pos["S"] - row["S"])
                    
                    total_pnl = pos_pnl + hedge_pnl
                    
                    self.strategy.close_position(pos, row["S"], exit_p, total_pnl)
                    self.strategy.positions.pop(0)
            
            # 4. Record Daily Performance
            equity_curve.append(self.strategy.equity)
            drawdown_curve.append(self.strategy.risk_manager.current_drawdown)
            
        # 5. Final Report
        df["equity"] = equity_curve
        df["drawdown"] = drawdown_curve
        self.generate_plots(df)
        self.print_summary()

    def generate_plots(self, df: pd.DataFrame):
        """Generates performance plots."""
        sns.set_style("darkgrid")
        fig, axes = plt.subplots(3, 1, figsize=(12, 18))
        
        # Plot 1: Prices & Probabilities
        ax1 = axes[0]
        ax1.plot(df["timestamp"], df["p_theo"], label="Theoretical Probability", color="blue", alpha=0.7)
        ax1.plot(df["timestamp"], df["p_poly"], label="Polymarket Price", color="red", alpha=0.7)
        ax1.set_title("Probability Convergence (Theoretical vs Market)")
        ax1.legend()
        
        # Plot 2: Equity Curve
        ax2 = axes[1]
        ax2.plot(df["timestamp"], df["equity"], label="Equity Curve", color="green")
        ax2.set_title("Strategy Equity Curve (USD)")
        ax2.set_ylabel("Account Balance")
        ax2.legend()
        
        # Plot 3: Drawdown Analysis
        ax3 = axes[2]
        ax3.fill_between(df["timestamp"], 0, -df["drawdown"], label="Drawdown (%)", color="red", alpha=0.3)
        ax3.set_title("Drawdown Analysis")
        ax3.set_ylabel("Drawdown (%)")
        ax3.legend()
        
        plt.tight_layout()
        plt.savefig(f"{self.results_dir}/performance_plots.png")
        print(f"Saved performance plots to {self.results_dir}/performance_plots.png")

    def print_summary(self):
        """Prints a final performance summary."""
        summary = self.strategy.get_performance_summary()
        print("\n" + "="*40)
        print("📊 STRATEGY PERFORMANCE SUMMARY")
        print("="*40)
        for k, v in summary.items():
            print(f"{k.replace('_', ' ').title()}: {v if isinstance(v, str) else round(v, 4)}")
        print("="*40 + "\n")

if __name__ == "__main__":
    import yaml
    with open("strategies/pbpa_arbitrage/config/params.yaml", "r") as f:
        config = yaml.safe_load(f)
        
    engine = BacktestEngine(config)
    data = engine.generate_synthetic_data(periods=5000, lag=30)
    engine.run(data)
