"""
Automation Module: Triggering the Pipeline

This module handles automation and orchestration of the financial data pipeline.

Production-grade features:
- Enhanced filing metadata tracking
- Data lineage preservation
- Filing versioning support
- Amendment handling
"""

import schedule
import time
import threading
from typing import List, Optional, Dict, Any, Tuple
from datetime import datetime
import logging

from modules.ingestion import (
    fetch_and_parse_filing,
    fetch_xbrl_data_with_metadata,
    get_filing_metadata,
    fetch_all_filing_versions,
    EnhancedFilingInfo
)
from modules.normalization import normalize_and_calculate, NormalizationResult
from modules.validation import full_validation
from modules.database import FinancialDatabase
from modules.lineage import DataLineage


# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('pipeline.log'),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)


class PipelineOrchestrator:
    """Orchestrates the financial data pipeline (thread-safe) with production-grade features."""
    
    def __init__(self, db_path: str = "financial_data.db"):
        """
        Initialize the pipeline orchestrator.
        
        Args:
            db_path: Path to the database file
        """
        self.db = FinancialDatabase(db_path)
        self.companies = []  # List of companies to process: [(cik, ticker, name), ...]
        self._lock = threading.Lock()  # Lock for companies list
    
    def add_company(self, cik_number: str, ticker: str, company_name: str):
        """
        Add a company to the processing list (thread-safe).
        
        Args:
            cik_number: SEC CIK number
            ticker: Stock ticker symbol
            company_name: Company name
        """
        with self._lock:
            self.companies.append((cik_number, ticker, company_name))
        self.db.insert_company(ticker, company_name, cik_number, ticker)
    
    def process_company(self, cik_number: str, ticker: str, company_name: str,
                       filing_type: str = "10-K") -> bool:
        """
        Process a single company's filing through the entire pipeline.
        Now includes lineage tracking and version management.
        
        Args:
            cik_number: SEC CIK number
            ticker: Stock ticker symbol
            company_name: Company name
            filing_type: Type of filing to process
        
        Returns:
            True if processing succeeded, False otherwise
        """
        try:
            logger.info(f"Processing {company_name} ({ticker}) - CIK: {cik_number}")
            
            # Step 1: Ingestion - Try enhanced fetch first, fall back to basic
            logger.info("Step 1: Fetching and parsing XBRL data...")
            
            filing_info = None
            raw_data = None
            taxonomy_version = None
            
            # Try enhanced fetch with metadata
            try:
                result = fetch_xbrl_data_with_metadata(cik_number, filing_type)
                if result:
                    raw_data, filing_info = result
                    logger.info(f"Got enhanced metadata: accession={filing_info.accession_number}")
            except Exception as e:
                logger.warning(f"Enhanced fetch failed, falling back to basic: {e}")
            
            # Fall back to basic fetch if enhanced failed
            if not raw_data:
                raw_data = fetch_and_parse_filing(cik_number, filing_type)
            
            if not raw_data:
                logger.error(f"Failed to fetch data for {ticker}")
                return False
            
            # Step 2: Normalization - Standardize metrics with lineage tracking
            logger.info("Step 2: Normalizing financial metrics...")
            
            norm_result = normalize_and_calculate(raw_data, taxonomy_version=taxonomy_version, track_lineage=True)
            normalized_data = norm_result.normalized_data
            lineage_updates = norm_result.lineage_updates
            
            if not normalized_data:
                logger.error(f"No data to normalize for {ticker}")
                return False
            
            # Step 3: Validation - Check data quality
            logger.info("Step 3: Validating data quality...")
            validation_result = full_validation(normalized_data)
            
            if not validation_result["valid"]:
                logger.warning(f"Validation issues for {ticker}: {validation_result['issues']}")
            
            # Step 4: Database - Store the data with lineage and versioning
            logger.info("Step 4: Storing data in database...")
            
            # Determine filing metadata
            if filing_info:
                filing_date = filing_info.filing_date or datetime.now().strftime('%Y-%m-%d')
                period_date = filing_info.period_end_date or datetime.now().strftime('%Y-%m-%d')
                accession_number = filing_info.accession_number
                filing_reference = f"{ticker}_{accession_number}"
                fiscal_year = filing_info.fiscal_year
                fiscal_quarter = filing_info.fiscal_quarter
                is_amended = filing_info.is_amended
            else:
                filing_date = datetime.now().strftime('%Y-%m-%d')
                period_date = datetime.now().strftime('%Y-Q1')
                accession_number = None
                filing_reference = f"{ticker}_{filing_type}_{datetime.now().strftime('%Y%m%d')}"
                fiscal_year = datetime.now().year
                fiscal_quarter = None
                is_amended = False
            
            period_type = "quarter" if filing_type == "10-Q" else "annual"
            
            # Insert filing version for tracking
            version_id = None
            try:
                existing_version = self.db.get_current_version(ticker, period_date, filing_type)
                supersedes_id = existing_version['version_id'] if existing_version else None
                reason = "restatement" if is_amended else ("update" if existing_version else "original")
                
                version_id = self.db.insert_filing_version(
                    company_id=ticker,
                    period_end_date=period_date,
                    filing_type=filing_type,
                    accession_number=accession_number or filing_reference,
                    filing_date=filing_date,
                    reason=reason,
                    supersedes_version_id=supersedes_id
                )
                logger.info(f"Created filing version {version_id}")
            except Exception as e:
                logger.warning(f"Could not create filing version: {e}")
            
            # Insert filing metadata with enhanced fields
            filing_id = self.db.insert_filing(
                company_id=ticker,
                filing_type=filing_type,
                filing_date=filing_date,
                filing_reference=filing_reference,
                filing_url=filing_info.xbrl_url if filing_info else None,
                accession_number=accession_number,
                period_end_date=period_date,
                taxonomy_version=taxonomy_version,
                fiscal_year=fiscal_year,
                fiscal_quarter=fiscal_quarter,
                is_amended=is_amended
            )
            
            # Insert financial data with version reference
            inserted_data = self.db.insert_batch_financial_data(
                company_id=ticker,
                financial_data=normalized_data,
                period_date=period_date,
                period_type=period_type,
                filing_reference=filing_reference,
                filing_date=filing_date,
                company_name=company_name,
                version_id=version_id,
                is_restated=is_amended
            )
            
            # Insert lineage records for each metric
            logger.info("Step 5: Recording data lineage...")
            for metric_name, data_id in inserted_data:
                try:
                    norm_steps = lineage_updates.get(metric_name, [])
                    self.db.insert_data_lineage(
                        financial_data_id=data_id,
                        extraction_method='ixbrl',
                        taxonomy_version=taxonomy_version,
                        original_tag=metric_name,
                        normalization_applied=norm_steps if norm_steps else None,
                        confidence_score=0.9
                    )
                except Exception as e:
                    logger.warning(f"Could not insert lineage for {metric_name}: {e}")
            
            logger.info(f"Successfully processed {ticker} with lineage tracking")
            return True
            
        except Exception as e:
            logger.error(f"Error processing {ticker}: {str(e)}", exc_info=True)
            return False
    
    def process_company_enhanced(self, cik_number: str, ticker: str, company_name: str,
                                 filing_type: str = "10-K",
                                 include_amendments: bool = False) -> bool:
        """
        Process a company with enhanced metadata and lineage tracking.
        
        Args:
            cik_number: SEC CIK number
            ticker: Stock ticker symbol
            company_name: Company name
            filing_type: Type of filing to process
            include_amendments: Whether to include amended filings
        
        Returns:
            True if processing succeeded, False otherwise
        """
        try:
            logger.info(f"Processing (enhanced) {company_name} ({ticker}) - CIK: {cik_number}")
            
            # Step 1: Fetch with enhanced metadata
            logger.info("Step 1: Fetching XBRL data with enhanced metadata...")
            result = fetch_xbrl_data_with_metadata(cik_number, filing_type, include_amendments)
            
            if not result:
                logger.error(f"Failed to fetch data for {ticker}")
                return False
            
            raw_data, filing_info = result
            
            # Step 2: Normalize with lineage tracking
            logger.info("Step 2: Normalizing with lineage tracking...")
            norm_result = normalize_and_calculate(
                raw_data,
                taxonomy_version=None,  # Would come from extraction
                track_lineage=True
            )
            
            normalized_data = norm_result.normalized_data
            lineage_updates = norm_result.lineage_updates
            
            if not normalized_data:
                logger.error(f"No data to normalize for {ticker}")
                return False
            
            # Step 3: Validation
            logger.info("Step 3: Validating data quality...")
            validation_result = full_validation(normalized_data)
            
            if not validation_result["valid"]:
                logger.warning(f"Validation issues for {ticker}: {validation_result['issues']}")
            
            # Step 4: Store with version tracking
            logger.info("Step 4: Storing data with versioning...")
            
            # Determine period info
            period_date = filing_info.period_end_date or datetime.now().strftime('%Y-%m-%d')
            period_type = "quarter" if filing_type == "10-Q" else "annual"
            
            # Check for existing version
            existing_version = self.db.get_current_version(
                ticker, period_date, filing_type
            )
            
            supersedes_version_id = None
            reason = "original"
            
            if existing_version:
                supersedes_version_id = existing_version['version_id']
                reason = "restatement" if filing_info.is_amended else "update"
            
            # Insert filing version
            version_id = self.db.insert_filing_version(
                company_id=ticker,
                period_end_date=period_date,
                filing_type=filing_type,
                accession_number=filing_info.accession_number,
                filing_date=filing_info.filing_date,
                reason=reason,
                supersedes_version_id=supersedes_version_id
            )
            
            # Insert filing with enhanced metadata
            filing_id = self.db.insert_filing(
                company_id=ticker,
                filing_type=filing_type,
                filing_date=filing_info.filing_date,
                filing_reference=f"{ticker}_{filing_info.accession_number}",
                filing_url=filing_info.xbrl_url,
                accession_number=filing_info.accession_number,
                period_end_date=period_date,
                taxonomy_version=None,  # Would come from extraction
                fiscal_year=filing_info.fiscal_year,
                fiscal_quarter=filing_info.fiscal_quarter,
                is_amended=filing_info.is_amended,
                amends_accession=filing_info.amends_accession
            )
            
            # Insert financial data with version reference
            inserted_data = self.db.insert_batch_financial_data(
                company_id=ticker,
                financial_data=normalized_data,
                period_date=period_date,
                period_type=period_type,
                filing_reference=f"{ticker}_{filing_info.accession_number}",
                filing_date=filing_info.filing_date,
                company_name=company_name,
                version_id=version_id,
                is_restated=filing_info.is_amended
            )
            
            # Insert lineage records
            for metric_name, data_id in inserted_data:
                if metric_name in lineage_updates:
                    self.db.insert_data_lineage(
                        financial_data_id=data_id,
                        extraction_method='ixbrl',
                        normalization_applied=lineage_updates[metric_name]
                    )
            
            logger.info(f"Successfully processed (enhanced) {ticker}")
            return True
            
        except Exception as e:
            logger.error(f"Error processing (enhanced) {ticker}: {str(e)}", exc_info=True)
            return False
    
    def process_all_versions(self, cik_number: str, ticker: str, company_name: str,
                            filing_type: str = "10-K") -> Dict[str, Any]:
        """
        Process all versions of filings for a company (including amendments).
        
        Args:
            cik_number: SEC CIK number
            ticker: Stock ticker symbol
            company_name: Company name
            filing_type: Type of filing to process
        
        Returns:
            Dictionary with processing results
        """
        results = {
            "total": 0,
            "processed": 0,
            "failed": 0,
            "versions": []
        }
        
        try:
            # Get all filing versions
            filing_versions = fetch_all_filing_versions(cik_number, filing_type)
            results["total"] = len(filing_versions)
            
            for filing_info in filing_versions:
                logger.info(f"Processing version: {filing_info.accession_number}")
                
                success = self.process_company_enhanced(
                    cik_number, ticker, company_name,
                    filing_type, include_amendments=True
                )
                
                if success:
                    results["processed"] += 1
                    results["versions"].append({
                        "accession": filing_info.accession_number,
                        "status": "success"
                    })
                else:
                    results["failed"] += 1
                    results["versions"].append({
                        "accession": filing_info.accession_number,
                        "status": "failed"
                    })
            
        except Exception as e:
            logger.error(f"Error processing all versions: {str(e)}")
        
        return results
    
    def run_pipeline(self, filing_type: str = "10-K"):
        """
        Run the complete pipeline for all registered companies.
        
        Args:
            filing_type: Type of filing to process
        """
        logger.info("=" * 60)
        logger.info(f"Starting pipeline run at {datetime.now()}")
        logger.info(f"Processing {len(self.companies)} companies")
        logger.info("=" * 60)
        
        success_count = 0
        failure_count = 0
        
        for cik_number, ticker, company_name in self.companies:
            success = self.process_company(cik_number, ticker, company_name, filing_type)
            if success:
                success_count += 1
            else:
                failure_count += 1
        
        logger.info("=" * 60)
        logger.info(f"Pipeline run completed: {success_count} succeeded, {failure_count} failed")
        logger.info("=" * 60)
    
    def run_enhanced_pipeline(self, filing_type: str = "10-K",
                             include_amendments: bool = False):
        """
        Run the enhanced pipeline with full metadata and lineage tracking.
        
        Args:
            filing_type: Type of filing to process
            include_amendments: Whether to process amendments
        """
        logger.info("=" * 60)
        logger.info(f"Starting enhanced pipeline run at {datetime.now()}")
        logger.info(f"Processing {len(self.companies)} companies with lineage tracking")
        logger.info("=" * 60)
        
        success_count = 0
        failure_count = 0
        
        for cik_number, ticker, company_name in self.companies:
            success = self.process_company_enhanced(
                cik_number, ticker, company_name,
                filing_type, include_amendments
            )
            if success:
                success_count += 1
            else:
                failure_count += 1
        
        logger.info("=" * 60)
        logger.info(f"Enhanced pipeline completed: {success_count} succeeded, {failure_count} failed")
        logger.info("=" * 60)
    
    def schedule_daily_run(self, time_str: str = "03:00", filing_type: str = "10-K"):
        """
        Schedule daily pipeline runs.
        
        Args:
            time_str: Time to run (HH:MM format, e.g., "03:00")
            filing_type: Type of filing to process
        """
        schedule.every().day.at(time_str).do(self.run_pipeline, filing_type=filing_type)
        logger.info(f"Scheduled daily pipeline run at {time_str}")
    
    def schedule_weekly_run(self, day: str = "monday", time_str: str = "03:00",
                           filing_type: str = "10-K"):
        """
        Schedule weekly pipeline runs.
        
        Args:
            day: Day of week (monday, tuesday, etc.)
            time_str: Time to run (HH:MM format)
            filing_type: Type of filing to process
        """
        getattr(schedule.every(), day.lower()).at(time_str).do(
            self.run_pipeline, filing_type=filing_type
        )
        logger.info(f"Scheduled weekly pipeline run on {day} at {time_str}")
    
    def start_scheduler(self):
        """Start the scheduler loop (runs indefinitely)."""
        logger.info("Starting scheduler...")
        logger.info("Press Ctrl+C to stop")
        
        try:
            while True:
                schedule.run_pending()
                time.sleep(60)  # Check every minute
        except KeyboardInterrupt:
            logger.info("Scheduler stopped by user")


def run_manual_pipeline(companies: List[tuple], filing_type: str = "10-K",
                       db_path: str = "financial_data.db"):
    """
    Run the pipeline manually for a list of companies.
    
    Args:
        companies: List of tuples (cik_number, ticker, company_name)
        filing_type: Type of filing to process
        db_path: Path to database file
    """
    orchestrator = PipelineOrchestrator(db_path)
    
    for cik, ticker, name in companies:
        orchestrator.add_company(cik, ticker, name)
    
    orchestrator.run_pipeline(filing_type)


def run_enhanced_pipeline(companies: List[tuple], filing_type: str = "10-K",
                         db_path: str = "financial_data.db",
                         include_amendments: bool = False):
    """
    Run the enhanced pipeline with full metadata and lineage tracking.
    
    Args:
        companies: List of tuples (cik_number, ticker, company_name)
        filing_type: Type of filing to process
        db_path: Path to database file
        include_amendments: Whether to process amendments
    """
    orchestrator = PipelineOrchestrator(db_path)
    
    for cik, ticker, name in companies:
        orchestrator.add_company(cik, ticker, name)
    
    orchestrator.run_enhanced_pipeline(filing_type, include_amendments)
