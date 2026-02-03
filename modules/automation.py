"""
Automation Module: Triggering the Pipeline

This module handles automation and orchestration of the financial data pipeline.
"""

import schedule
import time
import threading
from typing import List, Optional
from datetime import datetime
import logging

from modules.ingestion import fetch_and_parse_filing
from modules.normalization import normalize_and_calculate
from modules.validation import full_validation
from modules.database import FinancialDatabase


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
    """Orchestrates the financial data pipeline (thread-safe)."""
    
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
            
            # Step 1: Ingestion - Fetch and parse XBRL data
            logger.info("Step 1: Fetching and parsing XBRL data...")
            raw_data = fetch_and_parse_filing(cik_number, filing_type)
            
            if not raw_data:
                logger.error(f"Failed to fetch data for {ticker}")
                return False
            
            # Step 2: Normalization - Standardize metrics
            logger.info("Step 2: Normalizing financial metrics...")
            normalized_data = normalize_and_calculate(raw_data)
            
            if not normalized_data:
                logger.error(f"No data to normalize for {ticker}")
                return False
            
            # Step 3: Validation - Check data quality
            logger.info("Step 3: Validating data quality...")
            validation_result = full_validation(normalized_data)
            
            if not validation_result["valid"]:
                logger.warning(f"Validation issues for {ticker}: {validation_result['issues']}")
                # Continue processing but log warnings
                # In production, you might want to stop here or flag for review
            
            # Step 4: Database - Store the data
            logger.info("Step 4: Storing data in database...")
            
            # Generate filing reference
            filing_reference = f"{ticker}_{filing_type}_{datetime.now().strftime('%Y%m%d')}"
            filing_date = datetime.now().strftime('%Y-%m-%d')
            
            # Insert filing metadata
            self.db.insert_filing(ticker, filing_type, filing_date, filing_reference)
            
            # Determine period date (simplified - in production, extract from filing)
            period_date = datetime.now().strftime('%Y-Q1')  # Placeholder
            period_type = "quarter" if filing_type == "10-Q" else "annual"
            
            # Insert financial data
            self.db.insert_batch_financial_data(
                company_id=ticker,
                financial_data=normalized_data,
                period_date=period_date,
                period_type=period_type,
                filing_reference=filing_reference,
                filing_date=filing_date,
                company_name=company_name
            )
            
            logger.info(f"Successfully processed {ticker}")
            return True
            
        except Exception as e:
            logger.error(f"Error processing {ticker}: {str(e)}", exc_info=True)
            return False
    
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
