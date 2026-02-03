"""
Validation Module: Ensuring Data Quality

This module validates financial data for accuracy, consistency, and completeness.
"""

from typing import Dict, Any, List, Optional


class ValidationError(Exception):
    """Custom exception for validation errors."""
    pass


def validate_data(normalized_data: Dict[str, Any]) -> List[str]:
    """
    Validate normalized financial data for quality and consistency.
    
    Args:
        normalized_data: Dictionary with normalized financial metrics
    
    Returns:
        List of validation issues (empty if data is valid)
    """
    issues = []
    
    # Check for missing critical data
    critical_metrics = ["Revenue", "NetIncome"]
    
    for metric in critical_metrics:
        if metric not in normalized_data:
            issues.append(f"{metric} is missing")
        elif normalized_data[metric] is None:
            issues.append(f"{metric} is null")
    
    # Check for data type consistency
    for key, value in normalized_data.items():
        if value is not None:
            # Financial metrics should be numeric
            if not isinstance(value, (int, float)):
                try:
                    float(value)
                except (ValueError, TypeError):
                    issues.append(f"{key} has invalid data type: {type(value)}")
    
    # Cross-check revenue vs. net income
    revenue = normalized_data.get("Revenue")
    net_income = normalized_data.get("NetIncome")
    
    if revenue is not None and net_income is not None:
        if isinstance(revenue, (int, float)) and isinstance(net_income, (int, float)):
            # Net Income should not be greater than Revenue (in absolute terms)
            # Note: Net Income can be negative, so we check absolute values
            if abs(net_income) > abs(revenue) * 2:
                issues.append("Net Income magnitude seems unusually large compared to Revenue")
    
    # Validate balance sheet equation: Assets = Liabilities + Equity
    assets = normalized_data.get("TotalAssets")
    liabilities = normalized_data.get("TotalLiabilities")
    equity = normalized_data.get("TotalEquity")
    
    if assets is not None and liabilities is not None and equity is not None:
        if all(isinstance(x, (int, float)) for x in [assets, liabilities, equity]):
            # Allow small rounding differences (0.1% tolerance for XBRL extraction issues)
            balance = liabilities + equity
            difference = abs(assets - balance)
            tolerance = max(abs(assets), abs(balance)) * 0.001  # 0.1% tolerance
            
            # Check if values are suspiciously similar (might indicate extraction error)
            if assets == liabilities and assets > 0:
                issues.append(
                    f"⚠️ Warning: Assets and Liabilities have identical values ({assets:,.0f}). "
                    f"This may indicate an XBRL extraction issue. Please re-run the pipeline to fetch fresh data."
                )
            elif difference > tolerance:
                # Check for unit mismatch: if values differ by orders of magnitude
                max_val = max(abs(assets), abs(liabilities), abs(equity))
                min_val = min(abs(assets), abs(liabilities), abs(equity))
                if max_val > 0 and min_val > 0:
                    unit_ratio = max_val / min_val
                    if unit_ratio > 100:  # Values differ by >100x, likely unit mismatch
                        issues.append(
                            f"⚠️ Unit mismatch detected in balance sheet items. Values differ by {unit_ratio:.0f}x. "
                            f"This indicates inconsistent units (likely from old data). Please re-run the pipeline to fetch fresh data."
                        )
                    elif difference > max(abs(assets), abs(balance)) * 0.05:  # More than 5% difference
                        issues.append(
                            f"⚠️ Balance sheet does not balance: Assets ({assets:,.0f}) != "
                            f"Liabilities + Equity ({balance:,.0f}), difference: {difference:,.0f}. "
                            f"This may be due to XBRL extraction matching different reporting contexts."
                        )
    
    # Check for negative values where they shouldn't exist
    non_negative_metrics = ["TotalAssets", "TotalEquity", "Revenue"]
    
    for metric in non_negative_metrics:
        value = normalized_data.get(metric)
        if value is not None and isinstance(value, (int, float)):
            if value < 0:
                issues.append(f"{metric} is negative: {value}")
    
    # Check for unrealistic values (e.g., extremely large numbers)
    for key, value in normalized_data.items():
        if isinstance(value, (int, float)):
            # Check for extremely large values (potential data errors)
            if abs(value) > 1e15:  # 1 quadrillion
                issues.append(f"{key} has an extremely large value: {value}")
            
            # Check for zero values in critical metrics (might indicate missing data)
            if value == 0 and key in critical_metrics:
                issues.append(f"{key} is zero - may indicate missing data")
    
    return issues


def validate_consistency(normalized_data: Dict[str, Any]) -> List[str]:
    """
    Check for logical consistency between related metrics.
    
    Args:
        normalized_data: Dictionary with normalized financial data
    
    Returns:
        List of consistency issues
    """
    issues = []
    
    # Check Operating Income vs Net Income
    operating_income = normalized_data.get("OperatingIncome")
    net_income = normalized_data.get("NetIncome")
    
    if operating_income is not None and net_income is not None:
        if isinstance(operating_income, (int, float)) and isinstance(net_income, (int, float)):
            # Detect unit mismatch: if values differ by orders of magnitude, likely unit issue
            if operating_income > 0 and net_income > 0:
                ratio = max(operating_income, net_income) / min(operating_income, net_income)
                # If ratio is > 100, likely a unit mismatch (e.g., one in thousands, one in millions)
                if ratio > 100:
                    issues.append(
                        f"⚠️ Unit mismatch detected: Operating Income ({operating_income:,.0f}) and "
                        f"Net Income ({net_income:,.0f}) differ by {ratio:.0f}x. "
                        f"This indicates inconsistent units (likely from old data). Please re-run the pipeline to fetch fresh data."
                    )
                # Operating Income should generally be >= Net Income
                # (since Net Income = Operating Income - Interest - Taxes - Other)
                elif operating_income < net_income:
                    # Check if the difference is reasonable (could be due to non-operating income)
                    if ratio > 1.5:  # Net Income is more than 50% larger than Operating Income
                        issues.append(
                            f"⚠️ Operating Income ({operating_income:,.0f}) is less than Net Income ({net_income:,.0f}). "
                            f"This may indicate significant non-operating gains."
                        )
    
    # Check Revenue vs Gross Profit
    revenue = normalized_data.get("Revenue")
    gross_profit = normalized_data.get("GrossProfit")
    
    if revenue is not None and gross_profit is not None:
        if isinstance(revenue, (int, float)) and isinstance(gross_profit, (int, float)):
            if gross_profit > revenue:
                issues.append(
                    f"Gross Profit ({gross_profit}) cannot be greater than Revenue ({revenue})"
                )
    
    return issues


def validate_completeness(normalized_data: Dict[str, Any], 
                         required_metrics: Optional[List[str]] = None) -> List[str]:
    """
    Check if all required metrics are present.
    
    Args:
        normalized_data: Dictionary with normalized financial data
        required_metrics: List of required metric names (defaults to common metrics)
    
    Returns:
        List of missing metrics
    """
    if required_metrics is None:
        required_metrics = ["Revenue", "NetIncome"]
    
    missing = []
    
    for metric in required_metrics:
        if metric not in normalized_data or normalized_data[metric] is None:
            missing.append(metric)
    
    return missing


def full_validation(normalized_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Perform complete validation including all checks.
    
    Args:
        normalized_data: Dictionary with normalized financial data
    
    Returns:
        Dictionary with validation results:
        - valid: bool indicating if data passed all checks
        - issues: list of all validation issues
        - warnings: list of warnings (non-critical issues)
    """
    all_issues = []
    
    # Basic validation
    basic_issues = validate_data(normalized_data)
    all_issues.extend(basic_issues)
    
    # Consistency checks
    consistency_issues = validate_consistency(normalized_data)
    all_issues.extend(consistency_issues)
    
    # Completeness check
    missing_metrics = validate_completeness(normalized_data)
    if missing_metrics:
        all_issues.append(f"Missing required metrics: {', '.join(missing_metrics)}")
    
    return {
        "valid": len(all_issues) == 0,
        "issues": all_issues,
        "warnings": []  # Can be extended for non-critical warnings
    }
