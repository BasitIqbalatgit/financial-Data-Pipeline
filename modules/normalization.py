"""
Normalization Module: Standardizing Financial Metrics

This module maps company-specific financial terms to standardized metrics.

Production-grade features:
- Taxonomy-aware normalization with version-specific mappings
- Tracking of all normalization steps for data lineage
- Extension handling with confidence adjustments
"""

from typing import Dict, Any, Optional, List, Tuple
from dataclasses import dataclass, field

from modules.lineage import DataLineage
from modules.taxonomy import (
    TaxonomyNormalizer,
    resolve_deprecated_concept,
    find_equivalence_class,
    CONCEPT_EQUIVALENCE_CLASSES
)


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
    "AssetsTotal": "TotalAssets",
    
    # Liabilities variations
    "Total Liabilities": "TotalLiabilities",
    "Liabilities": "TotalLiabilities",
    "LiabilitiesTotal": "TotalLiabilities",
    
    # Equity variations
    "Total Equity": "TotalEquity",
    "Stockholders' Equity": "TotalEquity",
    "StockholdersEquity": "TotalEquity",
    "Equity": "TotalEquity",
    "Shareholders' Equity": "TotalEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": "TotalEquity",
    
    # Operating Income variations
    "Operating Income (Loss)": "OperatingIncome",
    "OperatingIncomeLoss": "OperatingIncome",
    "Income from Operations": "OperatingIncome",
    "IncomeLossFromOperations": "OperatingIncome",
    
    # Earnings Per Share variations
    "Earnings Per Share - Basic": "EarningsPerShare",
    "EarningsPerShareBasic": "EarningsPerShare",
    "EarningsPerShareDiluted": "EarningsPerShare",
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
    "CashAndCashEquivalentsAtCarryingValue": "CashAndCashEquivalents",
    "Cash": "CashAndCashEquivalents",
    
    # Accounts Receivable variations
    "Accounts Receivable": "AccountsReceivable",
    "AccountsReceivable": "AccountsReceivable",
    "Trade Receivables": "AccountsReceivable",
    "AccountsReceivableNetCurrent": "AccountsReceivable",
    
    # Inventory variations
    "Inventory": "Inventory",
    "Inventories": "Inventory",
    "InventoryNet": "Inventory",
    
    # Long-term Debt variations
    "Long-term Debt": "LongTermDebt",
    "LongTermDebt": "LongTermDebt",
    "Long Term Debt": "LongTermDebt",
    "LongTermDebtNoncurrent": "LongTermDebt",
    
    # Short-term Debt variations
    "Short-term Debt": "ShortTermDebt",
    "ShortTermDebt": "ShortTermDebt",
    "Short Term Debt": "ShortTermDebt",
    "ShortTermBorrowings": "ShortTermDebt",
}


@dataclass
class NormalizationResult:
    """Result of normalization with lineage tracking."""
    normalized_data: Dict[str, Any]
    lineage_updates: Dict[str, List[str]]  # metric -> list of normalization steps
    warnings: List[str] = field(default_factory=list)


def normalize_data(company_data: Dict[str, Any],
                  taxonomy_version: Optional[str] = None,
                  track_lineage: bool = True) -> Tuple[Dict[str, Any], Dict[str, List[str]]]:
    """
    Normalize company-specific financial terms to standardized metrics.
    
    Args:
        company_data: Dictionary with company-specific metric names and values
        taxonomy_version: Optional taxonomy version for version-specific mappings
        track_lineage: Whether to track normalization steps
    
    Returns:
        Tuple of (normalized_data, lineage_updates)
    """
    normalized_data = {}
    lineage_updates: Dict[str, List[str]] = {}
    
    # Initialize taxonomy normalizer if version provided
    taxonomy_normalizer = TaxonomyNormalizer(taxonomy_version) if taxonomy_version else None
    
    for key, value in company_data.items():
        steps = []
        current_key = key
        
        # Step 1: Apply taxonomy-specific transformations
        if taxonomy_normalizer:
            # Extract namespace prefix if present
            namespace_prefix = None
            local_name = key
            if ':' in key:
                parts = key.split(':')
                namespace_prefix = parts[0]
                local_name = parts[1]
            
            resolved, transformations = taxonomy_normalizer.normalize_concept(
                local_name, namespace_prefix
            )
            
            if resolved and resolved != local_name:
                steps.extend(transformations)
                current_key = resolved
            elif transformations:
                steps.extend(transformations)
        
        # Step 2: Check for deprecated concepts
        if taxonomy_version:
            resolved, was_deprecated = resolve_deprecated_concept(current_key, taxonomy_version)
            if was_deprecated:
                steps.append(f"deprecated:{current_key}->{resolved}")
                current_key = resolved
        
        # Step 3: Apply standard metric mapping
        if current_key in METRIC_MAPPING:
            standardized_key = METRIC_MAPPING[current_key]
            if current_key != standardized_key:
                steps.append(f"mapped:{current_key}->{standardized_key}")
            normalized_data[standardized_key] = value
            
            if track_lineage:
                if standardized_key not in lineage_updates:
                    lineage_updates[standardized_key] = []
                lineage_updates[standardized_key].extend(steps)
                
        elif current_key in STANDARD_METRICS:
            # Already standardized
            normalized_data[current_key] = value
            if track_lineage and steps:
                lineage_updates[current_key] = steps
        else:
            # Check equivalence classes
            equiv_class = find_equivalence_class(current_key)
            if equiv_class:
                steps.append(f"equivalence:{current_key}->{equiv_class}")
                normalized_data[equiv_class] = value
                if track_lineage:
                    if equiv_class not in lineage_updates:
                        lineage_updates[equiv_class] = []
                    lineage_updates[equiv_class].extend(steps)
            else:
                # Unknown metric - keep as is but log for review
                normalized_data[current_key] = value
                if track_lineage:
                    steps.append(f"unmapped:{current_key}")
                    lineage_updates[current_key] = steps
                print(f"Warning: Unknown metric '{current_key}' - kept as-is")
    
    return normalized_data, lineage_updates


def calculate_derived_metrics(normalized_data: Dict[str, Any],
                             track_lineage: bool = True) -> Tuple[Dict[str, Any], Dict[str, List[str]]]:
    """
    Calculate derived metrics that may not be directly available.
    
    Args:
        normalized_data: Dictionary with normalized financial data
        track_lineage: Whether to track calculation steps
    
    Returns:
        Tuple of (enriched_data, lineage_updates)
    """
    calculated = {}
    lineage_updates: Dict[str, List[str]] = {}
    
    # Calculate Net Income if Revenue and Expenses are available
    if "Revenue" in normalized_data and "OperatingExpenses" in normalized_data:
        revenue = normalized_data.get("Revenue", 0)
        operating_expenses = normalized_data.get("OperatingExpenses", 0)
        
        # Simple calculation (simplified - actual accounting is more complex)
        if "NetIncome" not in normalized_data:
            calculated["NetIncome"] = revenue - operating_expenses
            if track_lineage:
                lineage_updates["NetIncome"] = [
                    "calculated:Revenue-OperatingExpenses",
                    f"formula:NetIncome={revenue}-{operating_expenses}"
                ]
    
    # Calculate Total Equity if Assets and Liabilities are available
    if "TotalAssets" in normalized_data and "TotalLiabilities" in normalized_data:
        assets = normalized_data.get("TotalAssets", 0)
        liabilities = normalized_data.get("TotalLiabilities", 0)
        
        # Balance sheet equation: Assets = Liabilities + Equity
        if "TotalEquity" not in normalized_data:
            calculated["TotalEquity"] = assets - liabilities
            if track_lineage:
                lineage_updates["TotalEquity"] = [
                    "calculated:TotalAssets-TotalLiabilities",
                    f"formula:TotalEquity={assets}-{liabilities}"
                ]
    
    # Calculate Gross Margin if available
    if "Revenue" in normalized_data and "GrossProfit" in normalized_data:
        revenue = normalized_data.get("Revenue", 0)
        gross_profit = normalized_data.get("GrossProfit", 0)
        
        if revenue > 0 and "GrossMargin" not in normalized_data:
            calculated["GrossMargin"] = gross_profit / revenue
            if track_lineage:
                lineage_updates["GrossMargin"] = [
                    "calculated:GrossProfit/Revenue",
                    f"formula:GrossMargin={gross_profit}/{revenue}"
                ]
    
    # Merge calculated metrics into normalized data
    normalized_data.update(calculated)
    
    return normalized_data, lineage_updates


def normalize_and_calculate(company_data: Dict[str, Any],
                           taxonomy_version: Optional[str] = None,
                           track_lineage: bool = True) -> NormalizationResult:
    """
    Complete normalization workflow: normalize terms and calculate derived metrics.
    
    Args:
        company_data: Dictionary with company-specific financial data
        taxonomy_version: Optional taxonomy version for version-specific handling
        track_lineage: Whether to track all transformation steps
    
    Returns:
        NormalizationResult with normalized data and lineage updates
    """
    warnings = []
    all_lineage_updates: Dict[str, List[str]] = {}
    
    # Step 1: Normalize metric names with taxonomy awareness
    normalized, norm_lineage = normalize_data(
        company_data, 
        taxonomy_version=taxonomy_version,
        track_lineage=track_lineage
    )
    all_lineage_updates.update(norm_lineage)
    
    # Step 2: Calculate derived metrics
    enriched, calc_lineage = calculate_derived_metrics(normalized, track_lineage=track_lineage)
    
    # Merge lineage updates
    for metric, steps in calc_lineage.items():
        if metric in all_lineage_updates:
            all_lineage_updates[metric].extend(steps)
        else:
            all_lineage_updates[metric] = steps
    
    return NormalizationResult(
        normalized_data=enriched,
        lineage_updates=all_lineage_updates,
        warnings=warnings
    )


def update_lineage_with_normalization(lineage: DataLineage,
                                      normalization_steps: List[str]) -> DataLineage:
    """
    Update a DataLineage object with normalization steps.
    
    Args:
        lineage: Existing lineage object
        normalization_steps: List of normalization steps to add
    
    Returns:
        Updated lineage object
    """
    lineage.normalization_steps.extend(normalization_steps)
    return lineage


def get_equivalent_metrics(metric_name: str) -> List[str]:
    """
    Get all XBRL concepts that map to a standard metric.
    
    Useful for understanding which source terms map to a given output.
    
    Args:
        metric_name: Standard metric name
    
    Returns:
        List of equivalent XBRL concept names
    """
    equivalents = []
    
    # From direct mapping
    for source, target in METRIC_MAPPING.items():
        if target == metric_name:
            equivalents.append(source)
    
    # From equivalence classes
    if metric_name in CONCEPT_EQUIVALENCE_CLASSES:
        equivalents.extend(CONCEPT_EQUIVALENCE_CLASSES[metric_name])
    
    return list(set(equivalents))


# Legacy function for backward compatibility
def normalize_and_calculate_legacy(company_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Legacy normalization function for backward compatibility.
    
    Args:
        company_data: Dictionary with company-specific financial data
    
    Returns:
        Fully normalized and enriched financial data
    """
    result = normalize_and_calculate(company_data, track_lineage=False)
    return result.normalized_data
