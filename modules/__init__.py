"""
Financial Data Pipeline Modules

This package contains all modules for the financial data pipeline:
- ingestion: Fetch and parse SEC XBRL filings
- normalization: Standardize financial metrics
- validation: Ensure data quality
- database: Store time-series data
- automation: Orchestrate the pipeline
"""

from modules.ingestion import fetch_and_parse_filing, parse_xbrl_file, extract_data_from_xbrl
from modules.normalization import normalize_data, normalize_and_calculate, calculate_derived_metrics
from modules.validation import validate_data, full_validation, validate_consistency
from modules.database import FinancialDatabase

# Optional imports (may require schedule package)
try:
    from modules.automation import PipelineOrchestrator, run_manual_pipeline
except ImportError:
    PipelineOrchestrator = None
    run_manual_pipeline = None

__all__ = [
    'fetch_and_parse_filing',
    'parse_xbrl_file',
    'extract_data_from_xbrl',
    'normalize_data',
    'normalize_and_calculate',
    'calculate_derived_metrics',
    'validate_data',
    'full_validation',
    'validate_consistency',
    'FinancialDatabase',
    'PipelineOrchestrator',
    'run_manual_pipeline',
]
