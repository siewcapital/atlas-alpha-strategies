import os
import sys
import yaml
import pandas as pd
from strategies.pbpa_arbitrage.backtest.backtest import BacktestEngine

def main():
    """
    Main entry point for running the PBPA strategy backtest.
    """
    # 1. Load configuration
    config_path = "strategies/pbpa_arbitrage/config/params.yaml"
    if not os.path.exists(config_path):
        print(f"Error: Config file not found at {config_path}")
        return
        
    with open(config_path, "r") as f:
        config = yaml.safe_load(f)
        
    # 2. Initialize Backtest Engine
    engine = BacktestEngine(config)
    
    # 3. Generate Synthetic Data
    # 5000 periods (approx 3.5 days at 1-min intervals)
    # Lag of 30 mins to simulate market inefficiency
    print("Generating simulation data (Lag=30)...")
    data = engine.generate_synthetic_data(periods=5000, strike=65000.0, expiry_years=0.01, lag=30)
    
    # 4. Run Backtest
    print("Executing strategy simulation...")
    engine.run(data)
    
    # 5. Output Results to JSON
    summary = engine.strategy.get_performance_summary()
    results_path = "strategies/pbpa_arbitrage/results/metrics.json"
    import json
    with open(results_path, "w") as f:
        json.dump(summary, f, indent=4)
        
    print(f"Backtest complete. Results saved to {results_path}")

if __name__ == "__main__":
    # Add current directory to PYTHONPATH to allow relative imports
    sys.path.append(os.getcwd())
    main()
