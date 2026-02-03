"""
Validation Module: Ensuring Data Quality

This module validates financial data for accuracy, consistency, and completeness.

Production-grade features:
- Lineage-aware validation with confidence scoring
- Context consistency checks across metrics
- Version comparison validation
"""

from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

from modules.lineage import DataLineage, ConfidenceLevel


class ValidationError(Exception):
    """Custom exception for validation errors."""
    pass


@dataclass
class ValidationIssue:
    """Detailed validation issue with metadata."""
    severity: str  # 'error', 'warning', 'info'
    message: str
    metric: Optional[str] = None
    confidence_impact: float = 0.0
    suggested_action: Optional[str] = None


@dataclass
class ValidationResult:
    """Comprehensive validation result."""
    valid: bool
    issues: List[ValidationIssue] = field(default_factory=list)
    warnings: List[ValidationIssue] = field(default_factory=list)
    info: List[ValidationIssue] = field(default_factory=list)
    overall_confidence: float = 1.0
    
    def add_issue(self, issue: ValidationIssue):
        """Add an issue based on its severity."""
        if issue.severity == 'error':
            self.issues.append(issue)
            self.valid = False
        elif issue.severity == 'warning':
            self.warnings.append(issue)
        else:
            self.info.append(issue)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for backward compatibility."""
        return {
            "valid": self.valid,
            "issues": [i.message for i in self.issues],
            "warnings": [w.message for w in self.warnings],
            "overall_confidence": self.overall_confidence
        }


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


def validate_with_lineage(normalized_data: Dict[str, Any],
                         lineage_data: Dict[str, DataLineage]) -> ValidationResult:
    """
    Perform validation with lineage awareness.
    
    Checks confidence scores, context consistency, and extraction quality
    based on lineage information.
    
    Args:
        normalized_data: Dictionary with normalized financial metrics
        lineage_data: Dictionary mapping metric names to lineage objects
    
    Returns:
        ValidationResult with detailed issues and warnings
    """
    result = ValidationResult(valid=True)
    confidence_sum = 0.0
    confidence_count = 0
    
    # Check confidence scores
    for metric, lineage in lineage_data.items():
        confidence_sum += lineage.confidence_score
        confidence_count += 1
        
        confidence_level = lineage.get_confidence_level()
        
        if confidence_level == ConfidenceLevel.VERY_LOW:
            result.add_issue(ValidationIssue(
                severity='warning',
                message=f"{metric} has very low confidence ({lineage.confidence_score:.2f}). "
                        f"Extracted via {lineage.extraction_method} with {lineage.match_type} match.",
                metric=metric,
                confidence_impact=-0.25,
                suggested_action="Verify against original filing document"
            ))
        elif confidence_level == ConfidenceLevel.LOW:
            result.add_issue(ValidationIssue(
                severity='info',
                message=f"{metric} has low confidence ({lineage.confidence_score:.2f})",
                metric=metric,
                confidence_impact=-0.1
            ))
        
        # Check for extension usage
        if lineage.is_extension:
            result.add_issue(ValidationIssue(
                severity='info',
                message=f"{metric} extracted from company extension tag: {lineage.source_tag}",
                metric=metric,
                confidence_impact=-0.05
            ))
        
        # Check for warnings in lineage
        for warning in lineage.warnings:
            result.add_issue(ValidationIssue(
                severity='warning',
                message=f"{metric}: {warning}",
                metric=metric
            ))
    
    # Check context consistency
    contexts = {}
    for metric, lineage in lineage_data.items():
        if lineage.source_context:
            if lineage.source_context not in contexts:
                contexts[lineage.source_context] = []
            contexts[lineage.source_context].append(metric)
    
    # Warn if balance sheet items have different contexts
    balance_sheet_items = ['TotalAssets', 'TotalLiabilities', 'TotalEquity']
    bs_contexts = set()
    for metric in balance_sheet_items:
        if metric in lineage_data and lineage_data[metric].source_context:
            bs_contexts.add(lineage_data[metric].source_context)
    
    if len(bs_contexts) > 1:
        result.add_issue(ValidationIssue(
            severity='warning',
            message=f"Balance sheet items have different XBRL contexts ({len(bs_contexts)} different contexts). "
                    f"Values may be from different reporting periods.",
            suggested_action="Verify all values are from the same reporting period"
        ))
    
    # Check scale consistency
    scales = {}
    for metric, lineage in lineage_data.items():
        if lineage.scale_applied not in scales:
            scales[lineage.scale_applied] = []
        scales[lineage.scale_applied].append(metric)
    
    if len(scales) > 1:
        # Check if all financial amounts (not EPS) have same scale
        financial_metrics = [m for m in lineage_data.keys() if m != 'EarningsPerShare']
        financial_scales = set()
        for metric in financial_metrics:
            if metric in lineage_data:
                financial_scales.add(lineage_data[metric].scale_applied)
        
        if len(financial_scales) > 1:
            result.add_issue(ValidationIssue(
                severity='warning',
                message=f"Different scale factors detected across metrics: {scales}. "
                        f"This may indicate unit inconsistencies.",
                suggested_action="Verify unit consistency in the original filing"
            ))
    
    # Calculate overall confidence
    if confidence_count > 0:
        result.overall_confidence = confidence_sum / confidence_count
    
    # Run standard validations
    basic_issues = validate_data(normalized_data)
    for issue in basic_issues:
        result.add_issue(ValidationIssue(
            severity='error' if 'missing' in issue.lower() else 'warning',
            message=issue
        ))
    
    consistency_issues = validate_consistency(normalized_data)
    for issue in consistency_issues:
        result.add_issue(ValidationIssue(
            severity='warning',
            message=issue
        ))
    
    return result


def validate_across_versions(current_data: Dict[str, Any],
                            previous_data: Dict[str, Any],
                            tolerance: float = 0.5) -> List[ValidationIssue]:
    """
    Validate current data against previous version for reasonableness.
    
    Useful for detecting potential errors when comparing against
    restated or amended filings.
    
    Args:
        current_data: Current period's financial data
        previous_data: Previous period's financial data
        tolerance: Maximum allowed percentage change (default 50%)
    
    Returns:
        List of validation issues
    """
    issues = []
    
    # Metrics that should be checked for reasonableness
    check_metrics = [
        ("TotalAssets", 0.5),
        ("TotalLiabilities", 0.5),
        ("TotalEquity", 0.5),
        ("Revenue", 0.5),
    ]
    
    for metric, max_change in check_metrics:
        current = current_data.get(metric)
        previous = previous_data.get(metric)
        
        if current is not None and previous is not None:
            if isinstance(current, (int, float)) and isinstance(previous, (int, float)):
                if previous != 0:
                    change = abs(current - previous) / abs(previous)
                    
                    if change > max_change:
                        issues.append(ValidationIssue(
                            severity='warning',
                            message=f"{metric} changed by {change*100:.1f}% "
                                    f"(from {previous:,.0f} to {current:,.0f}). "
                                    f"Large changes may indicate data quality issues.",
                            metric=metric,
                            suggested_action="Verify if change reflects actual business change or data issue"
                        ))
    
    return issues


def validate_amendment_consistency(original_data: Dict[str, Any],
                                  amended_data: Dict[str, Any]) -> List[ValidationIssue]:
    """
    Validate consistency between original and amended filing data.
    
    Identifies which values changed and validates the changes make sense.
    
    Args:
        original_data: Data from original filing
        amended_data: Data from amended filing
    
    Returns:
        List of validation issues
    """
    issues = []
    changed_metrics = []
    
    all_metrics = set(original_data.keys()) | set(amended_data.keys())
    
    for metric in all_metrics:
        original = original_data.get(metric)
        amended = amended_data.get(metric)
        
        if original != amended:
            changed_metrics.append(metric)
            
            # Calculate change magnitude
            if original is not None and amended is not None:
                if isinstance(original, (int, float)) and isinstance(amended, (int, float)):
                    if original != 0:
                        change_pct = (amended - original) / abs(original) * 100
                        issues.append(ValidationIssue(
                            severity='info',
                            message=f"Amendment changed {metric}: {original:,.0f} -> {amended:,.0f} "
                                    f"({change_pct:+.1f}%)",
                            metric=metric
                        ))
    
    if changed_metrics:
        issues.append(ValidationIssue(
            severity='info',
            message=f"Amendment modified {len(changed_metrics)} metrics: {', '.join(changed_metrics)}"
        ))
    
    return issues


def full_validation(normalized_data: Dict[str, Any],
                   lineage_data: Optional[Dict[str, DataLineage]] = None) -> Dict[str, Any]:
    """
    Perform complete validation including all checks.
    
    Args:
        normalized_data: Dictionary with normalized financial data
        lineage_data: Optional lineage data for enhanced validation
    
    Returns:
        Dictionary with validation results:
        - valid: bool indicating if data passed all checks
        - issues: list of all validation issues
        - warnings: list of warnings (non-critical issues)
        - overall_confidence: confidence score if lineage provided
    """
    # Use lineage-aware validation if lineage is provided
    if lineage_data:
        result = validate_with_lineage(normalized_data, lineage_data)
        return result.to_dict()
    
    # Fall back to standard validation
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
