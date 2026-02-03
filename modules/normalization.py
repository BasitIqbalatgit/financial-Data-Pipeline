"""
Normalization Module: Standardizing Financial Metrics

This module maps company-specific financial terms to standardized metrics.
"""

from typing import Dict, Any, Optional


# Standardized financial metric names
STANDARD_METRICS = {
    "Revenue",
    "NetIncome",
    "TotalAssets",
    "TotalLiabilities",
    "TotalEquity",
    "OperatingIncome",
    "EarningsPerShare",
    "GrossProfit",
    "OperatingExpenses",
    "CashAndCashEquivalents",
    "AccountsReceivable",
    "Inventory",
    "LongTermDebt",
    "ShortTermDebt",
}


# Mapping dictionary: company-specific terms -> standardized terms
METRIC_MAPPING = {
    # Revenue variations
    "Net Sales": "Revenue",
    "Total Revenue": "Revenue",
    "Sales Revenue": "Revenue",
    "SalesRevenueNet": "Revenue",
    "RevenueFromContractWithCustomerExcludingAssessedTax": "Revenue",
    "Revenues": "Revenue",
    
    # Net Income variations
    "Income (Loss) From Continuing Operations": "NetIncome",
    "Net Income (Loss)": "NetIncome",
    "NetIncomeLoss": "NetIncome",
    "ProfitLoss": "NetIncome",
    "Net Earnings": "NetIncome",
    
    # Assets variations
    "Total Assets": "TotalAssets",
    "Assets": "TotalAssets",
    
    # Liabilities variations
    "Total Liabilities": "TotalLiabilities",
    "Liabilities": "TotalLiabilities",
    
    # Equity variations
    "Total Equity": "TotalEquity",
    "Stockholders' Equity": "TotalEquity",
    "StockholdersEquity": "TotalEquity",
    "Equity": "TotalEquity",
    "Shareholders' Equity": "TotalEquity",
    
    # Operating Income variations
    "Operating Income (Loss)": "OperatingIncome",
    "OperatingIncomeLoss": "OperatingIncome",
    "Income from Operations": "OperatingIncome",
    
    # Earnings Per Share variations
    "Earnings Per Share - Basic": "EarningsPerShare",
    "EarningsPerShareBasic": "EarningsPerShare",
    "EPS": "EarningsPerShare",
    
    # Gross Profit variations
    "Gross Profit": "GrossProfit",
    "GrossProfit": "GrossProfit",
    
    # Operating Expenses variations
    "Operating Expenses": "OperatingExpenses",
    "OperatingExpenses": "OperatingExpenses",
    "Total Operating Expenses": "OperatingExpenses",
    
    # Cash variations
    "Cash and Cash Equivalents": "CashAndCashEquivalents",
    "CashAndCashEquivalents": "CashAndCashEquivalents",
    "Cash": "CashAndCashEquivalents",
    
    # Accounts Receivable variations
    "Accounts Receivable": "AccountsReceivable",
    "AccountsReceivable": "AccountsReceivable",
    "Trade Receivables": "AccountsReceivable",
    
    # Inventory variations
    "Inventory": "Inventory",
    "Inventories": "Inventory",
    
    # Long-term Debt variations
    "Long-term Debt": "LongTermDebt",
    "LongTermDebt": "LongTermDebt",
    "Long Term Debt": "LongTermDebt",
    
    # Short-term Debt variations
    "Short-term Debt": "ShortTermDebt",
    "ShortTermDebt": "ShortTermDebt",
    "Short Term Debt": "ShortTermDebt",
}


def normalize_data(company_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalize company-specific financial terms to standardized metrics.
    
    Args:
        company_data: Dictionary with company-specific metric names and values
    
    Returns:
        Dictionary with standardized metric names
    """
    normalized_data = {}
    
    for key, value in company_data.items():
        # Check if the key matches a known mapping
        if key in METRIC_MAPPING:
            standardized_key = METRIC_MAPPING[key]
            normalized_data[standardized_key] = value
        elif key in STANDARD_METRICS:
            # Already standardized
            normalized_data[key] = value
        else:
            # Unknown metric - keep as is but log for review
            normalized_data[key] = value
            print(f"Warning: Unknown metric '{key}' - kept as-is")
    
    return normalized_data


def calculate_derived_metrics(normalized_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calculate derived metrics that may not be directly available.
    
    Args:
        normalized_data: Dictionary with normalized financial data
    
    Returns:
        Dictionary with additional calculated metrics
    """
    calculated = {}
    
    # Calculate Net Income if Revenue and Expenses are available
    if "Revenue" in normalized_data and "OperatingExpenses" in normalized_data:
        revenue = normalized_data.get("Revenue", 0)
        operating_expenses = normalized_data.get("OperatingExpenses", 0)
        
        # Simple calculation (simplified - actual accounting is more complex)
        if "NetIncome" not in normalized_data:
            calculated["NetIncome"] = revenue - operating_expenses
    
    # Calculate Total Equity if Assets and Liabilities are available
    if "TotalAssets" in normalized_data and "TotalLiabilities" in normalized_data:
        assets = normalized_data.get("TotalAssets", 0)
        liabilities = normalized_data.get("TotalLiabilities", 0)
        
        # Balance sheet equation: Assets = Liabilities + Equity
        if "TotalEquity" not in normalized_data:
            calculated["TotalEquity"] = assets - liabilities
    
    # Calculate Gross Profit if Revenue and Cost of Goods Sold available
    # (This would require COGS in the data, which we don't have in basic mapping)
    
    # Merge calculated metrics into normalized data
    normalized_data.update(calculated)
    
    return normalized_data


def normalize_and_calculate(company_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Complete normalization workflow: normalize terms and calculate derived metrics.
    
    Args:
        company_data: Dictionary with company-specific financial data
    
    Returns:
        Fully normalized and enriched financial data
    """
    # Step 1: Normalize metric names
    normalized = normalize_data(company_data)
    
    # Step 2: Calculate derived metrics
    enriched = calculate_derived_metrics(normalized)
    
    return enriched
