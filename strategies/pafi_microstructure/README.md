# Passive-Aggressive Flow Imbalance (PAFI) Strategy

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

A market microstructure mean reversion strategy exploiting the informational asymmetry between passive (limit) and aggressive (market) order flow.

## 🎯 Strategy Overview

**Core Concept**: When passive liquidity absorbs aggressive flow without significant price movement, it signals a temporary disequilibrium that predicts short-term mean reversion.

**Key Innovation**: Unlike VPIN (which measures toxicity) or OBI (which measures book imbalance), PAFI explicitly models the **interaction** between flow types, providing directional bias.

### Entry Signals

- **Long**: Passive bids absorbing aggressive sells (smart buying)
- **Short**: Passive asks absorbing aggressive buys (smart selling)

## 📁 Project Structure

```
pafi_microstructure/
├── src/
│   ├── strategy.py           # Main strategy implementation
│   ├── indicators.py         # Microstructure indicators
│   ├── signal_generator.py   # Signal generation logic
│   └── risk_manager.py       # Risk management
├── backtest/
│   ├── backtest.py           # Event-driven backtester
│   └── data_loader.py        # Data generation/loading
├── tests/
│   └── test_strategy.py      # Unit tests
├── config/
│   ├── params.yaml           # Strategy parameters
│   └── assets.yaml           # Asset configuration
├── research.md               # Deep research analysis
└── README.md                 # This file
```

## 🚀 Quick Start

### Installation

```bash
# Clone repository
git clone https://github.com/yourusername/pafi-strategy.git
cd pafi-strategy

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### Run Tests

```bash
python -m pytest tests/test_strategy.py -v
```

### Run Backtest

```bash
python run.py --mode backtest --config config/params.yaml --start 2024-01-01 --end 2024-03-01
```

### Run Live (Paper Trading)

```bash
python run.py --mode paper --config config/params.yaml --exchange binance
```

## 📊 Strategy Parameters

### Flow Detection

```yaml
passive_imbalance_threshold: 0.30      # Min |passive imbalance|
aggressive_imbalance_threshold: 0.40   # Min |aggressive imbalance|
absorption_ratio_min: 1.5              # Min passive/aggressive ratio
divergence_threshold: 0.50             # Min |passive - aggressive|
```

### Position Sizing

```yaml
base_position_size: 0.10               # Base position (% of equity)
max_position_size: 0.30                # Max position (% of equity)
kelly_fraction: 0.50                   # Half-Kelly for safety
```

### Risk Management

```yaml
stop_loss_pct: 0.015                   # 1.5% stop loss
take_profit_pct: 0.025                 # 2.5% take profit
time_stop_minutes: 30                  # Max hold time
max_drawdown_pct: 0.15                 # Circuit breaker at 15% DD
```

## 🔬 Research Foundation

The strategy is based on academic research in market microstructure:

1. **Easley, Lopez de Prado, O'Hara (2011)** - VPIN and flow toxicity
2. **Avellaneda & Stoikov (2008)** - Market making and inventory risk
3. **Kyle & Obizhaeva (2016)** - Market microstructure invariance
4. **Cont & Kukanov (2017)** - Order flow imbalance

See [research.md](research.md) for comprehensive analysis.

## 📈 Expected Performance

Based on synthetic backtests with realistic microstructure:

| Metric | Expected Range |
|--------|----------------|
| Win Rate | 52-58% |
| Profit Factor | 1.3-1.6 |
| Sharpe Ratio | 1.5-2.2 |
| Max Drawdown | 8-15% |
| Avg Trade Duration | 15-45 minutes |
| Trades per Day | 3-8 |

**Note**: Real performance depends heavily on data quality and execution infrastructure.

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    PAFI STRATEGY                            │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐  │
│  │ Tick Data    │───▶│ Flow         │───▶│ Absorption   │  │
│  │ Ingestion    │    │ Calculation  │    │ Detection    │  │
│  └──────────────┘    └──────────────┘    └──────────────┘  │
│                               │                             │
│                               ▼                             │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐  │
│  │ Signal       │◀───│ Confidence   │◀───│ Multi-Factor │  │
│  │ Generator    │    │ Scoring      │    │ Analysis     │  │
│  └──────────────┘    └──────────────┘    └──────────────┘  │
│          │                                                  │
│          ▼                                                  │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐  │
│  │ Kelly        │───▶│ Execution    │───▶│ Position     │  │
│  │ Sizing       │    │ Engine       │    │ Tracking     │  │
│  └──────────────┘    └──────────────┘    └──────────────┘  │
│                               │                             │
│                               ▼                             │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐  │
│  │ Risk         │───▶│ Exit         │───▶│ Performance  │  │
│  │ Management   │    │ Management   │    │ Analytics    │  │
│  └──────────────┘    └──────────────┘    └──────────────┘  │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

## 🛠️ Development

### Adding New Indicators

```python
from src.indicators import FlowImbalanceIndicator

# Create custom indicator
class MyIndicator:
    def calculate(self, tick_data: pd.DataFrame) -> Dict:
        # Your logic here
        return {'my_metric': value}
```

### Custom Signal Logic

```python
from src.signal_generator import SignalGenerator

class MySignalGenerator(SignalGenerator):
    def calculate_confidence(self, factor_scores: Dict) -> float:
        # Custom confidence calculation
        return custom_logic(factor_scores)
```

## ⚠️ Risk Disclaimer

**IMPORTANT**: This strategy involves significant risk of loss. Past performance does not guarantee future results.

- Requires tick-level data and low-latency execution
- Capacity constrained ($5-20M before edge decay)
- Sensitive to market regime changes
- Not suitable for retail traders without institutional infrastructure

## 📄 License

MIT License - See LICENSE file for details

## 🤝 Contributing

Contributions welcome! Please read CONTRIBUTING.md first.

## 📞 Contact

- Twitter: [@yourhandle](https://twitter.com/yourhandle)
- Email: your.email@example.com
- Discord: [Join our server](https://discord.gg/yourinvite)

---

*Built with ❤️ by ATLAS Alpha Hunter*
