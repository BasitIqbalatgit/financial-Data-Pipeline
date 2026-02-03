"""
Database Module: Storing Data in a Time-Series Database

This module handles storing financial data in SQLite with time-series support.
Thread-safe implementation with proper connection handling.

Production-grade features:
- Accession number and taxonomy version tracking
- Filing versioning for restatements and amendments
- Comprehensive data lineage tracking
- Pay-vs-Performance data storage
"""

import sqlite3
import os
import json
import threading
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime
from contextlib import contextmanager


class FinancialDatabase:
    """Database handler for financial time-series data with thread-safe operations."""
    
    def __init__(self, db_path: str = "financial_data.db", timeout: float = 20.0):
        """
        Initialize the database connection.
        
        Args:
            db_path: Path to the SQLite database file
            timeout: Timeout in seconds for database operations (default: 20.0)
        """
        self.db_path = db_path
        self.timeout = timeout
        self._lock = threading.RLock()  # Reentrant lock for thread safety
        self._create_tables()
    
    def _create_tables(self):
        """Create database tables if they don't exist."""
        with self._get_connection() as conn:
            c = conn.cursor()
            
            # Main financial data table (enhanced with versioning support)
            c.execute('''CREATE TABLE IF NOT EXISTS financial_data
                         (id INTEGER PRIMARY KEY AUTOINCREMENT,
                          company_id TEXT NOT NULL,
                          company_name TEXT,
                          metric_name TEXT NOT NULL,
                          value REAL NOT NULL,
                          period_date TEXT NOT NULL,
                          period_type TEXT,
                          filing_reference TEXT,
                          filing_date TEXT,
                          version_id INTEGER,
                          is_restated BOOLEAN DEFAULT 0,
                          created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                          UNIQUE(company_id, metric_name, period_date, period_type, version_id),
                          FOREIGN KEY (version_id) REFERENCES filing_versions(version_id))''')
            
            # Company metadata table
            c.execute('''CREATE TABLE IF NOT EXISTS companies
                         (company_id TEXT PRIMARY KEY,
                          company_name TEXT,
                          cik_number TEXT,
                          ticker TEXT,
                          sector TEXT,
                          industry TEXT,
                          created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                          updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
            
            # Filing metadata table (enhanced with accession tracking)
            c.execute('''CREATE TABLE IF NOT EXISTS filings
                         (filing_id INTEGER PRIMARY KEY AUTOINCREMENT,
                          company_id TEXT NOT NULL,
                          filing_type TEXT,
                          filing_date TEXT,
                          filing_reference TEXT UNIQUE,
                          filing_url TEXT,
                          accession_number TEXT,
                          period_end_date TEXT,
                          taxonomy_version TEXT,
                          fiscal_year INTEGER,
                          fiscal_quarter INTEGER,
                          is_amended BOOLEAN DEFAULT 0,
                          amends_accession TEXT,
                          processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                          FOREIGN KEY (company_id) REFERENCES companies(company_id))''')
            
            # Filing versions table for tracking restatements and amendments
            c.execute('''CREATE TABLE IF NOT EXISTS filing_versions
                         (version_id INTEGER PRIMARY KEY AUTOINCREMENT,
                          company_id TEXT NOT NULL,
                          period_end_date TEXT,
                          filing_type TEXT,
                          version_number INTEGER DEFAULT 1,
                          accession_number TEXT,
                          is_current BOOLEAN DEFAULT 1,
                          supersedes_version_id INTEGER,
                          reason TEXT DEFAULT 'original',
                          filing_date TEXT,
                          created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                          FOREIGN KEY (company_id) REFERENCES companies(company_id),
                          FOREIGN KEY (supersedes_version_id) REFERENCES filing_versions(version_id))''')
            
            # Data lineage table for tracking extraction and transformation
            c.execute('''CREATE TABLE IF NOT EXISTS data_lineage
                         (lineage_id INTEGER PRIMARY KEY AUTOINCREMENT,
                          financial_data_id INTEGER,
                          extraction_method TEXT,
                          taxonomy_version TEXT,
                          original_tag TEXT,
                          source_file TEXT,
                          source_context TEXT,
                          scale_applied INTEGER DEFAULT 0,
                          unit_ref TEXT,
                          normalization_applied TEXT,
                          confidence_score REAL DEFAULT 1.0,
                          created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                          FOREIGN KEY (financial_data_id) REFERENCES financial_data(id))''')
            
            # Pay-vs-Performance data table
            c.execute('''CREATE TABLE IF NOT EXISTS pvp_data
                         (id INTEGER PRIMARY KEY AUTOINCREMENT,
                          company_id TEXT NOT NULL,
                          filing_id INTEGER,
                          fiscal_year INTEGER,
                          metric_name TEXT NOT NULL,
                          value REAL,
                          executive_name TEXT,
                          source_type TEXT,
                          confidence_score REAL DEFAULT 1.0,
                          coverage_complete BOOLEAN DEFAULT 0,
                          extraction_notes TEXT,
                          created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                          FOREIGN KEY (company_id) REFERENCES companies(company_id),
                          FOREIGN KEY (filing_id) REFERENCES filings(filing_id))''')
            
            # Create indexes for better query performance
            c.execute('''CREATE INDEX IF NOT EXISTS idx_company_metric 
                         ON financial_data(company_id, metric_name)''')
            c.execute('''CREATE INDEX IF NOT EXISTS idx_period_date 
                         ON financial_data(period_date)''')
            c.execute('''CREATE INDEX IF NOT EXISTS idx_filing_reference 
                         ON financial_data(filing_reference)''')
            c.execute('''CREATE INDEX IF NOT EXISTS idx_filings_accession 
                         ON filings(accession_number)''')
            c.execute('''CREATE INDEX IF NOT EXISTS idx_filing_versions_company 
                         ON filing_versions(company_id, period_end_date)''')
            c.execute('''CREATE INDEX IF NOT EXISTS idx_lineage_data_id 
                         ON data_lineage(financial_data_id)''')
            c.execute('''CREATE INDEX IF NOT EXISTS idx_pvp_company 
                         ON pvp_data(company_id, fiscal_year)''')
            
            conn.commit()
    
    @contextmanager
    def _get_connection(self):
        """
        Context manager for database connections with proper error handling.
        Ensures connections are always closed and handles timeouts.
        """
        conn = None
        try:
            conn = sqlite3.connect(
                self.db_path,
                timeout=self.timeout,
                check_same_thread=False  # Allow use from different threads
            )
            # Enable WAL mode for better concurrency
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('PRAGMA foreign_keys=ON')
            yield conn
        except sqlite3.OperationalError as e:
            if conn:
                conn.rollback()
            raise
        finally:
            if conn:
                conn.close()
    
    def connect(self):
        """
        Establish database connection (deprecated - use _get_connection context manager).
        Kept for backward compatibility.
        """
        return sqlite3.connect(self.db_path, timeout=self.timeout)
    
    def close(self):
        """
        Close database connection (deprecated - connections auto-close).
        Kept for backward compatibility.
        """
        pass
    
    def insert_company(self, company_id: str, company_name: Optional[str] = None,
                      cik_number: Optional[str] = None, ticker: Optional[str] = None,
                      sector: Optional[str] = None, industry: Optional[str] = None):
        """
        Insert or update company metadata (thread-safe).
        
        Args:
            company_id: Unique company identifier
            company_name: Company name
            cik_number: SEC CIK number
            ticker: Stock ticker symbol
            sector: Business sector
            industry: Industry classification
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                c.execute('''INSERT OR REPLACE INTO companies 
                             (company_id, company_name, cik_number, ticker, sector, industry, updated_at)
                             VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)''',
                          (company_id, company_name, cik_number, ticker, sector, industry))
                conn.commit()
    
    def update_company(self, company_id: str, company_name: Optional[str] = None,
                      cik_number: Optional[str] = None, ticker: Optional[str] = None,
                      sector: Optional[str] = None, industry: Optional[str] = None) -> bool:
        """
        Update company metadata (thread-safe).
        
        Args:
            company_id: Unique company identifier
            company_name: Company name (optional)
            cik_number: SEC CIK number (optional)
            ticker: Stock ticker symbol (optional)
            sector: Business sector (optional)
            industry: Industry classification (optional)
        
        Returns:
            True if company was updated, False if company doesn't exist
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                
                # Check if company exists
                c.execute('SELECT company_id FROM companies WHERE company_id = ?', (company_id,))
                if not c.fetchone():
                    return False
                
                # Build update query dynamically based on provided fields
                updates = []
                params = []
                
                if company_name is not None:
                    updates.append('company_name = ?')
                    params.append(company_name)
                if cik_number is not None:
                    updates.append('cik_number = ?')
                    params.append(cik_number)
                if ticker is not None:
                    updates.append('ticker = ?')
                    params.append(ticker)
                if sector is not None:
                    updates.append('sector = ?')
                    params.append(sector)
                if industry is not None:
                    updates.append('industry = ?')
                    params.append(industry)
                
                if not updates:
                    return False  # Nothing to update
                
                updates.append('updated_at = CURRENT_TIMESTAMP')
                params.append(company_id)
                
                query = f'UPDATE companies SET {", ".join(updates)} WHERE company_id = ?'
                c.execute(query, params)
                conn.commit()
                return c.rowcount > 0
    
    def delete_company(self, company_id: str, cascade: bool = False) -> bool:
        """
        Delete a company and optionally all associated data (thread-safe).
        
        Args:
            company_id: Unique company identifier
            cascade: If True, also delete all financial data and filings for this company
        
        Returns:
            True if company was deleted, False if company doesn't exist
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                
                # Check if company exists
                c.execute('SELECT company_id FROM companies WHERE company_id = ?', (company_id,))
                if not c.fetchone():
                    return False
                
                try:
                    if cascade:
                        # Delete financial data first (foreign key constraint)
                        c.execute('DELETE FROM financial_data WHERE company_id = ?', (company_id,))
                        # Delete filings
                        c.execute('DELETE FROM filings WHERE company_id = ?', (company_id,))
                    
                    # Delete company
                    c.execute('DELETE FROM companies WHERE company_id = ?', (company_id,))
                    conn.commit()
                    return c.rowcount > 0
                except Exception as e:
                    conn.rollback()
                    raise RuntimeError(f"Error deleting company: {str(e)}") from e
    
    def get_company(self, company_id: str) -> Optional[Dict[str, Any]]:
        """
        Get company information by ID (thread-safe, read-only).
        
        Args:
            company_id: Unique company identifier
        
        Returns:
            Dictionary with company data or None if not found
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            c.execute('''SELECT company_id, company_name, cik_number, ticker, sector, industry,
                                created_at, updated_at
                         FROM companies WHERE company_id = ?''', (company_id,))
            row = c.fetchone()
            if row:
                columns = ['company_id', 'company_name', 'cik_number', 'ticker', 'sector', 
                          'industry', 'created_at', 'updated_at']
                return dict(zip(columns, row))
            return None
    
    def insert_filing(self, company_id: str, filing_type: str, filing_date: str,
                     filing_reference: str, filing_url: Optional[str] = None,
                     accession_number: Optional[str] = None,
                     period_end_date: Optional[str] = None,
                     taxonomy_version: Optional[str] = None,
                     fiscal_year: Optional[int] = None,
                     fiscal_quarter: Optional[int] = None,
                     is_amended: bool = False,
                     amends_accession: Optional[str] = None) -> int:
        """
        Insert filing metadata with enhanced tracking (thread-safe).
        
        Args:
            company_id: Company identifier
            filing_type: Type of filing (10-K, 10-Q, 10-K/A, etc.)
            filing_date: Filing date
            filing_reference: Unique filing reference
            filing_url: URL to the filing
            accession_number: SEC accession number
            period_end_date: Actual reporting period end date
            taxonomy_version: XBRL taxonomy version (e.g., "us-gaap-2023")
            fiscal_year: Fiscal year of the filing
            fiscal_quarter: Fiscal quarter (1-4, None for annual)
            is_amended: Whether this is an amended filing
            amends_accession: Accession number of the original filing (if amended)
        
        Returns:
            Filing ID
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                try:
                    c.execute('''INSERT OR IGNORE INTO filings 
                                 (company_id, filing_type, filing_date, filing_reference, filing_url,
                                  accession_number, period_end_date, taxonomy_version,
                                  fiscal_year, fiscal_quarter, is_amended, amends_accession)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                              (company_id, filing_type, filing_date, filing_reference, filing_url,
                               accession_number, period_end_date, taxonomy_version,
                               fiscal_year, fiscal_quarter, is_amended, amends_accession))
                    
                    # Get the filing ID
                    c.execute('SELECT filing_id FROM filings WHERE filing_reference = ?',
                             (filing_reference,))
                    result = c.fetchone()
                    filing_id = result[0] if result else None
                    
                    conn.commit()
                    return filing_id
                except sqlite3.IntegrityError:
                    # Filing already exists
                    conn.rollback()
                    c.execute('SELECT filing_id FROM filings WHERE filing_reference = ?',
                             (filing_reference,))
                    result = c.fetchone()
                    return result[0] if result else None
    
    def insert_financial_data(self, company_id: str, metric_name: str, value: float,
                             period_date: str, period_type: str = "quarter",
                             filing_reference: Optional[str] = None,
                             filing_date: Optional[str] = None,
                             company_name: Optional[str] = None,
                             version_id: Optional[int] = None,
                             is_restated: bool = False) -> int:
        """
        Insert financial data point (thread-safe).
        
        Args:
            company_id: Company identifier
            metric_name: Standardized metric name
            value: Metric value
            period_date: Period date (e.g., "2023-Q1" or "2023-12-31")
            period_type: Type of period ("quarter", "annual", etc.)
            filing_reference: Reference to the source filing
            filing_date: Date of the filing
            company_name: Company name (optional, for convenience)
            version_id: Filing version ID (for tracking restatements)
            is_restated: Whether this is restated data
        
        Returns:
            ID of the inserted record
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                try:
                    c.execute('''INSERT OR REPLACE INTO financial_data
                                 (company_id, company_name, metric_name, value, period_date, 
                                  period_type, filing_reference, filing_date, version_id, is_restated)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                              (company_id, company_name, metric_name, value, period_date,
                               period_type, filing_reference, filing_date, version_id, is_restated))
                    data_id = c.lastrowid
                    conn.commit()
                    return data_id
                except Exception as e:
                    conn.rollback()
                    raise RuntimeError(f"Error inserting financial data: {str(e)}") from e
    
    def insert_batch_financial_data(self, company_id: str, financial_data: Dict[str, Any],
                                   period_date: str, period_type: str = "quarter",
                                   filing_reference: Optional[str] = None,
                                   filing_date: Optional[str] = None,
                                   company_name: Optional[str] = None,
                                   version_id: Optional[int] = None,
                                   is_restated: bool = False) -> List[Tuple[str, int]]:
        """
        Insert multiple financial metrics for a company and period (thread-safe).
        Uses a single transaction for better performance and atomicity.
        
        Args:
            company_id: Company identifier
            financial_data: Dictionary of metric_name -> value
            period_date: Period date
            period_type: Type of period
            filing_reference: Reference to the source filing
            filing_date: Date of the filing
            company_name: Company name
            version_id: Filing version ID (for tracking restatements)
            is_restated: Whether this is restated data
        
        Returns:
            List of tuples (metric_name, data_id) for each inserted record
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                try:
                    inserted_ids = []
                    
                    for metric_name, value in financial_data.items():
                        if value is not None and isinstance(value, (int, float)):
                            c.execute('''INSERT OR REPLACE INTO financial_data
                                         (company_id, company_name, metric_name, value, period_date,
                                          period_type, filing_reference, filing_date, version_id, is_restated)
                                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                                      (company_id, company_name, metric_name, value, period_date,
                                       period_type, filing_reference, filing_date, version_id, is_restated))
                            inserted_ids.append((metric_name, c.lastrowid))
                    
                    conn.commit()
                    return inserted_ids
                except Exception as e:
                    conn.rollback()
                    raise RuntimeError(f"Error inserting batch financial data: {str(e)}") from e
    
    def get_financial_data(self, company_id: str, metric_name: Optional[str] = None,
                          start_date: Optional[str] = None,
                          end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Query financial data for a company (thread-safe, read-only).
        
        Args:
            company_id: Company identifier
            metric_name: Optional metric name filter
            start_date: Optional start date filter
            end_date: Optional end date filter
        
        Returns:
            List of dictionaries with financial data
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            
            query = "SELECT * FROM financial_data WHERE company_id = ?"
            params = [company_id]
            
            if metric_name:
                query += " AND metric_name = ?"
                params.append(metric_name)
            
            if start_date:
                query += " AND period_date >= ?"
                params.append(start_date)
            
            if end_date:
                query += " AND period_date <= ?"
                params.append(end_date)
            
            query += " ORDER BY period_date DESC"
            
            c.execute(query, params)
            columns = [description[0] for description in c.description]
            results = [dict(zip(columns, row)) for row in c.fetchall()]
            
            return results
    
    def get_latest_filing_date(self, company_id: str) -> Optional[str]:
        """
        Get the date of the most recent filing for a company (thread-safe, read-only).
        
        Args:
            company_id: Company identifier
        
        Returns:
            Most recent filing date or None
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            c.execute('''SELECT MAX(filing_date) FROM filings WHERE company_id = ?''',
                      (company_id,))
            result = c.fetchone()
            return result[0] if result and result[0] else None
    
    # ==================== Filing Version Methods ====================
    
    def insert_filing_version(self, company_id: str, period_end_date: str,
                              filing_type: str, accession_number: str,
                              filing_date: str, reason: str = "original",
                              supersedes_version_id: Optional[int] = None) -> int:
        """
        Insert a filing version record (thread-safe).
        
        Args:
            company_id: Company identifier
            period_end_date: Period end date for the filing
            filing_type: Type of filing (10-K, 10-Q, etc.)
            accession_number: SEC accession number
            filing_date: Date the filing was submitted
            reason: Reason for version ('original', 'restatement', 'correction')
            supersedes_version_id: ID of the version this supersedes
        
        Returns:
            Version ID
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                
                # Calculate version number
                c.execute('''SELECT MAX(version_number) FROM filing_versions 
                             WHERE company_id = ? AND period_end_date = ? AND filing_type = ?''',
                          (company_id, period_end_date, filing_type))
                result = c.fetchone()
                version_number = (result[0] or 0) + 1
                
                # If this supersedes another version, mark the old one as not current
                if supersedes_version_id:
                    c.execute('''UPDATE filing_versions SET is_current = 0 
                                 WHERE version_id = ?''', (supersedes_version_id,))
                
                # Insert new version
                c.execute('''INSERT INTO filing_versions 
                             (company_id, period_end_date, filing_type, version_number,
                              accession_number, is_current, supersedes_version_id, reason, filing_date)
                             VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)''',
                          (company_id, period_end_date, filing_type, version_number,
                           accession_number, supersedes_version_id, reason, filing_date))
                
                version_id = c.lastrowid
                conn.commit()
                return version_id
    
    def get_filing_versions(self, company_id: str, period_end_date: Optional[str] = None,
                            filing_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Get all filing versions for a company (thread-safe, read-only).
        
        Args:
            company_id: Company identifier
            period_end_date: Optional period end date filter
            filing_type: Optional filing type filter
        
        Returns:
            List of filing version records
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            
            query = "SELECT * FROM filing_versions WHERE company_id = ?"
            params = [company_id]
            
            if period_end_date:
                query += " AND period_end_date = ?"
                params.append(period_end_date)
            
            if filing_type:
                query += " AND filing_type = ?"
                params.append(filing_type)
            
            query += " ORDER BY period_end_date DESC, version_number DESC"
            
            c.execute(query, params)
            columns = [description[0] for description in c.description]
            return [dict(zip(columns, row)) for row in c.fetchall()]
    
    def get_current_version(self, company_id: str, period_end_date: str,
                           filing_type: str) -> Optional[Dict[str, Any]]:
        """
        Get the current (latest) version of a filing (thread-safe, read-only).
        
        Args:
            company_id: Company identifier
            period_end_date: Period end date
            filing_type: Filing type
        
        Returns:
            Current version record or None
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            c.execute('''SELECT * FROM filing_versions 
                         WHERE company_id = ? AND period_end_date = ? 
                         AND filing_type = ? AND is_current = 1''',
                      (company_id, period_end_date, filing_type))
            row = c.fetchone()
            if row:
                columns = [description[0] for description in c.description]
                return dict(zip(columns, row))
            return None
    
    # ==================== Data Lineage Methods ====================
    
    def insert_data_lineage(self, financial_data_id: int, extraction_method: str,
                           taxonomy_version: Optional[str] = None,
                           original_tag: Optional[str] = None,
                           source_file: Optional[str] = None,
                           source_context: Optional[str] = None,
                           scale_applied: int = 0,
                           unit_ref: Optional[str] = None,
                           normalization_applied: Optional[List[str]] = None,
                           confidence_score: float = 1.0) -> int:
        """
        Insert data lineage record (thread-safe).
        
        Args:
            financial_data_id: ID of the financial data record
            extraction_method: Method used ('ixbrl', 'xml', 'table')
            taxonomy_version: XBRL taxonomy version
            original_tag: Original XBRL tag name
            source_file: Source file name within the archive
            source_context: XBRL context ID
            scale_applied: Power of 10 applied for scaling
            unit_ref: Unit reference from XBRL
            normalization_applied: List of normalization steps applied
            confidence_score: Confidence score (0.0-1.0)
        
        Returns:
            Lineage ID
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                
                # Convert normalization steps to JSON
                norm_json = json.dumps(normalization_applied) if normalization_applied else None
                
                c.execute('''INSERT INTO data_lineage 
                             (financial_data_id, extraction_method, taxonomy_version,
                              original_tag, source_file, source_context, scale_applied,
                              unit_ref, normalization_applied, confidence_score)
                             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                          (financial_data_id, extraction_method, taxonomy_version,
                           original_tag, source_file, source_context, scale_applied,
                           unit_ref, norm_json, confidence_score))
                
                lineage_id = c.lastrowid
                conn.commit()
                return lineage_id
    
    def insert_batch_lineage(self, lineage_records: List[Dict[str, Any]]) -> List[int]:
        """
        Insert multiple lineage records in a single transaction (thread-safe).
        
        Args:
            lineage_records: List of lineage dictionaries
        
        Returns:
            List of lineage IDs
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                lineage_ids = []
                
                for record in lineage_records:
                    norm_json = json.dumps(record.get('normalization_applied')) \
                               if record.get('normalization_applied') else None
                    
                    c.execute('''INSERT INTO data_lineage 
                                 (financial_data_id, extraction_method, taxonomy_version,
                                  original_tag, source_file, source_context, scale_applied,
                                  unit_ref, normalization_applied, confidence_score)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                              (record.get('financial_data_id'),
                               record.get('extraction_method'),
                               record.get('taxonomy_version'),
                               record.get('original_tag'),
                               record.get('source_file'),
                               record.get('source_context'),
                               record.get('scale_applied', 0),
                               record.get('unit_ref'),
                               norm_json,
                               record.get('confidence_score', 1.0)))
                    lineage_ids.append(c.lastrowid)
                
                conn.commit()
                return lineage_ids
    
    def get_data_lineage(self, financial_data_id: int) -> Optional[Dict[str, Any]]:
        """
        Get lineage information for a financial data record (thread-safe, read-only).
        
        Args:
            financial_data_id: ID of the financial data record
        
        Returns:
            Lineage record or None
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT * FROM data_lineage WHERE financial_data_id = ?',
                      (financial_data_id,))
            row = c.fetchone()
            if row:
                columns = [description[0] for description in c.description]
                result = dict(zip(columns, row))
                # Parse JSON normalization steps
                if result.get('normalization_applied'):
                    result['normalization_applied'] = json.loads(result['normalization_applied'])
                return result
            return None
    
    def get_lineage_by_metric(self, company_id: str, metric_name: str,
                              period_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Get lineage information for a specific metric (thread-safe, read-only).
        
        Args:
            company_id: Company identifier
            metric_name: Metric name
            period_date: Optional period date filter
        
        Returns:
            List of lineage records with associated financial data
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            
            query = '''SELECT fd.*, dl.* FROM financial_data fd
                       LEFT JOIN data_lineage dl ON fd.id = dl.financial_data_id
                       WHERE fd.company_id = ? AND fd.metric_name = ?'''
            params = [company_id, metric_name]
            
            if period_date:
                query += " AND fd.period_date = ?"
                params.append(period_date)
            
            query += " ORDER BY fd.period_date DESC"
            
            c.execute(query, params)
            columns = [description[0] for description in c.description]
            results = []
            for row in c.fetchall():
                result = dict(zip(columns, row))
                if result.get('normalization_applied'):
                    result['normalization_applied'] = json.loads(result['normalization_applied'])
                results.append(result)
            return results
    
    # ==================== Pay-vs-Performance Methods ====================
    
    def insert_pvp_data(self, company_id: str, filing_id: int, fiscal_year: int,
                       metric_name: str, value: float,
                       executive_name: Optional[str] = None,
                       source_type: str = "xbrl",
                       confidence_score: float = 1.0,
                       coverage_complete: bool = False,
                       extraction_notes: Optional[str] = None) -> int:
        """
        Insert Pay-vs-Performance data record (thread-safe).
        
        Args:
            company_id: Company identifier
            filing_id: Associated filing ID
            fiscal_year: Fiscal year
            metric_name: PvP metric name
            value: Metric value
            executive_name: Name of executive (if applicable)
            source_type: Source type ('xbrl' or 'table')
            confidence_score: Confidence score (0.0-1.0)
            coverage_complete: Whether all required fields were found
            extraction_notes: Notes about the extraction
        
        Returns:
            PvP data ID
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                c.execute('''INSERT INTO pvp_data 
                             (company_id, filing_id, fiscal_year, metric_name, value,
                              executive_name, source_type, confidence_score,
                              coverage_complete, extraction_notes)
                             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                          (company_id, filing_id, fiscal_year, metric_name, value,
                           executive_name, source_type, confidence_score,
                           coverage_complete, extraction_notes))
                
                pvp_id = c.lastrowid
                conn.commit()
                return pvp_id
    
    def insert_batch_pvp_data(self, pvp_records: List[Dict[str, Any]]) -> List[int]:
        """
        Insert multiple PvP records in a single transaction (thread-safe).
        
        Args:
            pvp_records: List of PvP data dictionaries
        
        Returns:
            List of PvP data IDs
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                pvp_ids = []
                
                for record in pvp_records:
                    c.execute('''INSERT INTO pvp_data 
                                 (company_id, filing_id, fiscal_year, metric_name, value,
                                  executive_name, source_type, confidence_score,
                                  coverage_complete, extraction_notes)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                              (record.get('company_id'),
                               record.get('filing_id'),
                               record.get('fiscal_year'),
                               record.get('metric_name'),
                               record.get('value'),
                               record.get('executive_name'),
                               record.get('source_type', 'xbrl'),
                               record.get('confidence_score', 1.0),
                               record.get('coverage_complete', False),
                               record.get('extraction_notes')))
                    pvp_ids.append(c.lastrowid)
                
                conn.commit()
                return pvp_ids
    
    def get_pvp_data(self, company_id: str, fiscal_year: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Get Pay-vs-Performance data for a company (thread-safe, read-only).
        
        Args:
            company_id: Company identifier
            fiscal_year: Optional fiscal year filter
        
        Returns:
            List of PvP data records
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            
            query = "SELECT * FROM pvp_data WHERE company_id = ?"
            params = [company_id]
            
            if fiscal_year:
                query += " AND fiscal_year = ?"
                params.append(fiscal_year)
            
            query += " ORDER BY fiscal_year DESC, metric_name"
            
            c.execute(query, params)
            columns = [description[0] for description in c.description]
            return [dict(zip(columns, row)) for row in c.fetchall()]
    
    # ==================== Enhanced Query Methods ====================
    
    def get_filing_by_accession(self, accession_number: str) -> Optional[Dict[str, Any]]:
        """
        Get filing by accession number (thread-safe, read-only).
        
        Args:
            accession_number: SEC accession number
        
        Returns:
            Filing record or None
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT * FROM filings WHERE accession_number = ?',
                      (accession_number,))
            row = c.fetchone()
            if row:
                columns = [description[0] for description in c.description]
                return dict(zip(columns, row))
            return None
    
    def get_filings_for_period(self, company_id: str, period_end_date: str,
                               include_amendments: bool = True) -> List[Dict[str, Any]]:
        """
        Get all filings for a specific period (thread-safe, read-only).
        
        Args:
            company_id: Company identifier
            period_end_date: Period end date
            include_amendments: Whether to include amended filings
        
        Returns:
            List of filing records ordered by filing date
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            
            query = '''SELECT * FROM filings 
                       WHERE company_id = ? AND period_end_date = ?'''
            params = [company_id, period_end_date]
            
            if not include_amendments:
                query += " AND is_amended = 0"
            
            query += " ORDER BY filing_date DESC"
            
            c.execute(query, params)
            columns = [description[0] for description in c.description]
            return [dict(zip(columns, row)) for row in c.fetchall()]
    
    def get_all_filings(self, company_id: str, filing_type: Optional[str] = None,
                       limit: int = 100) -> List[Dict[str, Any]]:
        """
        Get all filings for a company with enhanced metadata (thread-safe, read-only).
        
        Args:
            company_id: Company identifier
            filing_type: Optional filing type filter
            limit: Maximum number of results
        
        Returns:
            List of filing records
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            
            query = "SELECT * FROM filings WHERE company_id = ?"
            params = [company_id]
            
            if filing_type:
                query += " AND filing_type = ?"
                params.append(filing_type)
            
            query += " ORDER BY filing_date DESC LIMIT ?"
            params.append(limit)
            
            c.execute(query, params)
            columns = [description[0] for description in c.description]
            return [dict(zip(columns, row)) for row in c.fetchall()]
    
    def get_companies_list(self) -> List[Dict[str, Any]]:
        """
        Get list of all companies (thread-safe, read-only).
        
        Returns:
            List of company records
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            c.execute('SELECT * FROM companies ORDER BY company_name')
            columns = [description[0] for description in c.description]
            return [dict(zip(columns, row)) for row in c.fetchall()]
    
    def get_financial_data_with_lineage(self, company_id: str,
                                        period_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Get financial data with associated lineage information (thread-safe, read-only).
        
        Args:
            company_id: Company identifier
            period_date: Optional period date filter
        
        Returns:
            List of financial data records with lineage
        """
        with self._get_connection() as conn:
            c = conn.cursor()
            
            query = '''SELECT fd.*, dl.extraction_method, dl.taxonomy_version,
                              dl.original_tag, dl.confidence_score, dl.normalization_applied
                       FROM financial_data fd
                       LEFT JOIN data_lineage dl ON fd.id = dl.financial_data_id
                       WHERE fd.company_id = ?'''
            params = [company_id]
            
            if period_date:
                query += " AND fd.period_date = ?"
                params.append(period_date)
            
            query += " ORDER BY fd.period_date DESC, fd.metric_name"
            
            c.execute(query, params)
            columns = [description[0] for description in c.description]
            results = []
            for row in c.fetchall():
                result = dict(zip(columns, row))
                if result.get('normalization_applied'):
                    try:
                        result['normalization_applied'] = json.loads(result['normalization_applied'])
                    except (json.JSONDecodeError, TypeError):
                        pass
                results.append(result)
            return results
