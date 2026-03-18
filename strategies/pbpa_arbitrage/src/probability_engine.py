import numpy as np
from scipy.stats import norm
from typing import Dict, Any

class ProbabilityEngine:
    """
    Calculates the theoretical probability of binary option outcomes 
    using the Black-Scholes model for cash-or-nothing binary calls.
    """
    
    def __init__(self, risk_free_rate: float = 0.05):
        """
        Initialize the probability engine with a risk-free rate.
        
        Args:
            risk_free_rate (float): The annualized risk-free interest rate (e.g., 0.05 for 5%).
        """
        self.r = risk_free_rate

    def calculate_d2(self, S: float, K: float, T: float, sigma: float) -> float:
        """
        Calculates d2 from the Black-Scholes formula.
        
        Args:
            S (float): Current price of the underlying asset.
            K (float): Strike price of the binary option.
            T (float): Time to expiration in years (e.g., 1 day = 1/365).
            sigma (float): Annualized implied volatility of the underlying asset.
            
        Returns:
            float: The d2 parameter for the normal distribution calculation.
        """
        if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
            return 0.0
            
        term1 = np.log(S / K)
        term2 = (self.r - 0.5 * sigma**2) * T
        term3 = sigma * np.sqrt(T)
        
        return (term1 + term2) / term3

    def calculate_binary_call_probability(self, S: float, K: float, T: float, sigma: float) -> float:
        """
        Calculates the theoretical probability that S > K at time T.
        Formula: P = e^(-rT) * N(d2)
        Note: The actual probability is N(d2), but e^(-rT) * N(d2) is the value of 
        a cash-or-nothing binary call that pays $1 if S > K. 
        On Polymarket, the YES token is priced as the present value of that $1 payout.
        
        Args:
            S (float): Current price of the underlying asset.
            K (float): Strike price of the binary option.
            T (float): Time to expiration in years.
            sigma (float): Annualized implied volatility.
            
        Returns:
            float: The fair price (probability) of the binary call (0.0 to 1.0).
        """
        if T <= 0:
            return 1.0 if S > K else 0.0
            
        d2 = self.calculate_d2(S, K, T, sigma)
        p_theo = np.exp(-self.r * T) * norm.cdf(d2)
        
        return float(np.clip(p_theo, 0.0, 1.0))

    def calculate_binary_put_probability(self, S: float, K: float, T: float, sigma: float) -> float:
        """
        Calculates the theoretical probability that S < K at time T.
        Equivalent to a binary put option (NO token on an 'Above' market).
        
        Returns:
            float: The fair price (probability) of the binary put (0.0 to 1.0).
        """
        if T <= 0:
            return 1.0 if S < K else 0.0
            
        d2 = self.calculate_d2(S, K, T, sigma)
        p_theo = np.exp(-self.r * T) * norm.cdf(-d2)
        
        return float(np.clip(p_theo, 0.0, 1.0))

    def calculate_binary_delta(self, S: float, K: float, T: float, sigma: float) -> float:
        """
        Calculates the delta (hedge ratio) for a binary call option.
        Formula: Delta = e^(-rT) * n(d2) / (S * sigma * sqrt(T))
        where n(d2) is the normal probability density function.
        
        Args:
            S, K, T, sigma: Black-Scholes parameters.
            
        Returns:
            float: The delta of the binary call.
        """
        if T < 0.0001 or sigma <= 0 or S <= 0:
            return 0.0
            
        d2 = self.calculate_d2(S, K, T, sigma)
        n_d2 = norm.pdf(d2)
        
        delta = (np.exp(-self.r * T) * n_d2) / (S * sigma * np.sqrt(T))
        
        # Cap delta to avoid extreme hedging near expiry (Pin Risk management)
        # In practice, traders often cap delta or stop hedging near expiry.
        max_delta = 1.0 / (S * 0.01) # Cap at 1% of S
        return float(np.clip(delta, -max_delta, max_delta))

    def estimate_implied_volatility(self, S: float, K: float, T: float, market_price: float, 
                                     precision: float = 0.0001, max_iter: int = 100) -> float:
        """
        Estimates implied volatility from a given binary option price using Newton-Raphson.
        
        Args:
            market_price (float): The current market price (0.0 to 1.0).
            
        Returns:
            float: The estimated implied volatility.
        """
        # Initial guess (e.g., 60%)
        sigma = 0.6
        
        for i in range(max_iter):
            p_theo = self.calculate_binary_call_probability(S, K, T, sigma)
            diff = p_theo - market_price
            
            if abs(diff) < precision:
                return sigma
            
            # Binary Vega calculation: Vega = S * e^(-rT) * n(d2) * [sqrt(T) * (d1/sigma - d2/sigma)]
            # For simplicity, we'll use a numerical gradient here if the analytical one is too complex.
            # But let's use the analytical one for the binary call:
            d2 = self.calculate_d2(S, K, T, sigma)
            d1 = d2 + sigma * np.sqrt(T)
            vega = (np.exp(-self.r * T) * norm.pdf(d2) * (d1/sigma)) # Simplified
            
            if abs(vega) < 1e-10:
                break
                
            sigma = sigma - diff / vega
            
            if sigma <= 0:
                sigma = 1e-5
                
        return sigma
