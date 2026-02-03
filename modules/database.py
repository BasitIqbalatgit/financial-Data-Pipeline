"""
Database Module: Storing Data in a Time-Series Database

This module handles storing financial data in SQLite with time-series support.
Thread-safe implementation with proper connection handling.
"""

import sqlite3
import os
import threading
from typing import Dict, Any, List, Optional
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
            
            # Main financial data table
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
                          created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                          UNIQUE(company_id, metric_name, period_date, period_type))''')
            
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
            
            # Filing metadata table
            c.execute('''CREATE TABLE IF NOT EXISTS filings
                         (filing_id INTEGER PRIMARY KEY AUTOINCREMENT,
                          company_id TEXT NOT NULL,
                          filing_type TEXT,
                          filing_date TEXT,
                          filing_reference TEXT UNIQUE,
                          filing_url TEXT,
                          processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                          FOREIGN KEY (company_id) REFERENCES companies(company_id))''')
            
            # Create indexes for better query performance
            c.execute('''CREATE INDEX IF NOT EXISTS idx_company_metric 
                         ON financial_data(company_id, metric_name)''')
            c.execute('''CREATE INDEX IF NOT EXISTS idx_period_date 
                         ON financial_data(period_date)''')
            c.execute('''CREATE INDEX IF NOT EXISTS idx_filing_reference 
                         ON financial_data(filing_reference)''')
            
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
                     filing_reference: str, filing_url: Optional[str] = None) -> int:
        """
        Insert filing metadata (thread-safe).
        
        Args:
            company_id: Company identifier
            filing_type: Type of filing (10-K, 10-Q, etc.)
            filing_date: Filing date
            filing_reference: Unique filing reference
            filing_url: URL to the filing
        
        Returns:
            Filing ID
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                try:
                    c.execute('''INSERT OR IGNORE INTO filings 
                                 (company_id, filing_type, filing_date, filing_reference, filing_url)
                                 VALUES (?, ?, ?, ?, ?)''',
                              (company_id, filing_type, filing_date, filing_reference, filing_url))
                    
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
                             company_name: Optional[str] = None):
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
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                try:
                    c.execute('''INSERT OR REPLACE INTO financial_data
                                 (company_id, company_name, metric_name, value, period_date, 
                                  period_type, filing_reference, filing_date)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                              (company_id, company_name, metric_name, value, period_date,
                               period_type, filing_reference, filing_date))
                    conn.commit()
                except Exception as e:
                    conn.rollback()
                    raise RuntimeError(f"Error inserting financial data: {str(e)}") from e
    
    def insert_batch_financial_data(self, company_id: str, financial_data: Dict[str, Any],
                                   period_date: str, period_type: str = "quarter",
                                   filing_reference: Optional[str] = None,
                                   filing_date: Optional[str] = None,
                                   company_name: Optional[str] = None):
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
        """
        with self._lock:
            with self._get_connection() as conn:
                c = conn.cursor()
                try:
                    # Prepare all data points
                    data_points = [
                        (company_id, company_name, metric_name, value, period_date,
                         period_type, filing_reference, filing_date)
                        for metric_name, value in financial_data.items()
                        if value is not None and isinstance(value, (int, float))
                    ]
                    
                    # Execute batch insert
                    c.executemany('''INSERT OR REPLACE INTO financial_data
                                     (company_id, company_name, metric_name, value, period_date,
                                      period_type, filing_reference, filing_date)
                                     VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                                  data_points)
                    conn.commit()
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
