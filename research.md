# Strategy Research: Polymarket-Binance Probability Arbitrage (PBPA)

## Source Analysis
- **Primary Source:** Quantitative Research Alpha - Polymarket vs. Binance Perp Arbitrage
- **Author:** Compiled from various quant research notes (Medium, Flashbots, Deribit Insights)
- **Date Published:** 2024-2025
- **Your Analysis Date:** 2026-03-18

## Core Strategy Logic
The strategy exploits the pricing inefficiency between decentralized prediction markets (Polymarket) and high-frequency perpetual futures exchanges (Binance). Specifically, it targets the "Binary Option" nature of Polymarket YES/NO tokens by comparing their market prices to the theoretical probability of expiration derived from the Black-Scholes model using Binance's real-time price and volatility.

### Entry Rules
1. **Target Market:** Highly liquid "Price of [Asset] at [Time]" markets on Polymarket.
2. **Calculate Theoretical Probability ($P_{theo}$):**
   - Use Black-Scholes Binary Call formula: $P_{theo} = N(d_2)$
   - Parameters: $S$ (Binance Perp Price), $K$ (Polymarket Strike), $T$ (Time to Expiry), $\sigma$ (Implied Volatility from Deribit/Binance Options).
3. **Signal Generation:**
   - **Long YES:** If $P_{theo} > P_{YES} + \text{Spread\_Buffer}$ (e.g., 0.05).
   - **Long NO:** If $(1 - P_{theo}) > P_{NO} + \text{Spread\_Buffer}$.
4. **Execution:** Execute on Polymarket via CLOB or AMM.

### Exit Rules
1. **Settlement:** Hold until market resolution (Expiry $T=0$).
2. **Convergence:** Close the position if $P_{theo}$ and $P_{poly}$ converge within a minimal spread.
3. **Delta Hedge Exit:** If the directional hedge on Binance reaches a stop-loss or profit-take (if not doing pure delta-neutral).

### Risk Management
- **Delta Neutrality:** Simultaneously short/long the equivalent delta on Binance Perps to hedge directional risk. For binary options, $\Delta = \frac{e^{-rT} n(d_2)}{S\sigma\sqrt{T}}$.
- **Position Size:** Scaled based on the magnitude of the divergence (Z-Score of the spread) and available liquidity.
- **Liquidity Filter:** Only trade markets with >$100k volume to avoid massive slippage.
- **Oracle Risk:** Avoid markets with ambiguous resolution criteria.

## Why It Should Work
1. **Latency:** Prediction markets often lag behind the tick-by-tick movements of the underlying perp price due to slower settlement and fewer high-frequency participants.
2. **Behavioral Bias:** Polymarket traders often exhibit "sticky" beliefs, failing to update their probabilities as quickly as the math dictates during high-momentum moves.
3. **Model Mispricing:** Retail traders on prediction markets often ignore implied volatility dynamics, leading to mispricing of out-of-the-money (OTM) outcomes.

## Potential Issues
- **Execution Latency:** If bots on Polymarket are faster, the spread will be captured before execution.
- **Transaction Costs:** Polymarket fees + Binance fees + Funding rates can eat the arbitrage margin.
- **Slippage:** Binary outcomes are highly sensitive to price impact as they approach $0 or $1.
- **Volatility Spikes:** Rapid changes in $\sigma$ can flip the $P_{theo}$ significantly.

## Similar Strategies Already Built
- **LST-ETH Premium Arbitrage (LEPA):** Similar "pegged asset" arb but focused on staking tokens.
- **Options Max Pain Pinning:** Related to options expiration mechanics.
- **Cross-Exchange Funding Arb:** Focuses on yield differentials, whereas this focuses on probability differentials.
