"""
Ingestion Module: Extracting Data from SEC Filings

This module handles fetching and parsing XBRL data from SEC filings using the official SEC EDGAR API.

Production-grade features:
- Context-aware XBRL parsing (handles periods, dimensions correctly)
- Full filing metadata extraction (accession numbers, dates, taxonomy versions)
- Support for amended filings (10-K/A, 10-Q/A)
- Comprehensive data lineage tracking
- Taxonomy version detection
"""

import requests
import xml.etree.ElementTree as ET
import zipfile
import io
import re
import time
from datetime import datetime
from typing import Dict, Optional, List, Tuple, Any, Set
from dataclasses import dataclass, field
from bs4 import BeautifulSoup
import os

from modules.lineage import DataLineage, LineageBuilder, FilingMetadata, ExtractionResult, calculate_confidence_score
from modules.taxonomy import extract_taxonomy_version, TaxonomyNormalizer, NAMESPACE_VERSION_MAP


# =============================================================================
# XBRL Context Parsing
# =============================================================================

@dataclass
class XBRLContext:
    """Represents a parsed XBRL context element."""
    context_id: str
    entity_id: str = ""
    
    # Period information
    period_type: str = ""  # "instant" or "duration"
    instant_date: Optional[str] = None  # For instant periods
    start_date: Optional[str] = None  # For duration periods
    end_date: Optional[str] = None  # For duration periods
    
    # Dimensional information
    has_dimensions: bool = False
    dimensions: Dict[str, str] = field(default_factory=dict)
    segment_info: Optional[str] = None
    
    def is_consolidated(self) -> bool:
        """Check if this context represents consolidated (non-segmented) data."""
        return not self.has_dimensions
    
    def matches_period(self, other: 'XBRLContext') -> bool:
        """Check if two contexts have matching periods."""
        if self.period_type != other.period_type:
            return False
        if self.period_type == "instant":
            return self.instant_date == other.instant_date
        else:
            return self.start_date == other.start_date and self.end_date == other.end_date


def parse_xbrl_contexts(soup: BeautifulSoup) -> Dict[str, XBRLContext]:
    """
    Parse all XBRL context elements from the document.
    
    Args:
        soup: BeautifulSoup parsed document
    
    Returns:
        Dictionary mapping context IDs to XBRLContext objects
    """
    contexts = {}
    
    # Find all context elements (try different namespace prefixes)
    context_elements = (
        soup.find_all('xbrli:context') + 
        soup.find_all('context') +
        soup.find_all(re.compile(r'.*:context$', re.I))
    )
    
    for ctx in context_elements:
        ctx_id = ctx.get('id', '')
        if not ctx_id:
            continue
        
        xbrl_ctx = XBRLContext(context_id=ctx_id)
        
        # Parse entity
        entity = ctx.find(['xbrli:entity', 'entity'])
        if entity:
            identifier = entity.find(['xbrli:identifier', 'identifier'])
            if identifier:
                xbrl_ctx.entity_id = identifier.get_text(strip=True)
            
            # Check for segment (dimensional) information
            segment = entity.find(['xbrli:segment', 'segment'])
            if segment:
                xbrl_ctx.has_dimensions = True
                xbrl_ctx.segment_info = str(segment)
                
                # Parse explicit dimensions
                explicit_members = segment.find_all(['xbrldi:explicitmember', 'explicitmember'])
                for member in explicit_members:
                    dim = member.get('dimension', '')
                    val = member.get_text(strip=True)
                    if dim:
                        xbrl_ctx.dimensions[dim] = val
        
        # Parse period
        period = ctx.find(['xbrli:period', 'period'])
        if period:
            instant = period.find(['xbrli:instant', 'instant'])
            start_date = period.find(['xbrli:startdate', 'startdate'])
            end_date = period.find(['xbrli:enddate', 'enddate'])
            
            if instant:
                xbrl_ctx.period_type = "instant"
                xbrl_ctx.instant_date = instant.get_text(strip=True)
            elif start_date and end_date:
                xbrl_ctx.period_type = "duration"
                xbrl_ctx.start_date = start_date.get_text(strip=True)
                xbrl_ctx.end_date = end_date.get_text(strip=True)
        
        contexts[ctx_id] = xbrl_ctx
    
    return contexts


def find_primary_contexts(contexts: Dict[str, XBRLContext]) -> Tuple[Optional[str], Optional[str]]:
    """
    Find the primary instant and duration contexts for consolidated financial data.
    
    Returns contexts without dimensional breakdowns, preferring the fiscal period
    end date (not the filing date) for instant contexts and full year duration 
    for duration contexts.
    
    Args:
        contexts: Dictionary of parsed contexts
    
    Returns:
        Tuple of (primary_instant_context_id, primary_duration_context_id)
    """
    # Filter to consolidated (non-dimensional) contexts only
    consolidated_instants = []
    consolidated_durations = []
    
    for ctx_id, ctx in contexts.items():
        if ctx.is_consolidated():
            if ctx.period_type == "instant" and ctx.instant_date:
                consolidated_instants.append((ctx_id, ctx))
            elif ctx.period_type == "duration" and ctx.end_date:
                consolidated_durations.append((ctx_id, ctx))
    
    # STRATEGY: Find duration contexts first, then match instant to duration end date
    # This ensures we pick the fiscal period end, not the filing date
    
    primary_duration = None
    primary_instant = None
    
    if consolidated_durations:
        # Find the longest duration (full year) with the most recent end date
        def duration_score(ctx):
            """Score a duration: prefer more recent end dates, then longer durations."""
            try:
                start = datetime.strptime(ctx.start_date, "%Y-%m-%d")
                end = datetime.strptime(ctx.end_date, "%Y-%m-%d")
                days = (end - start).days
                is_full_year = days >= 300  # ~10+ months considered full year
                # Primary sort: is full year (True > False)
                # Secondary sort: end date (more recent first)
                # Tertiary sort: duration length
                return (is_full_year, ctx.end_date, days)
            except:
                return (False, "", 0)
        
        consolidated_durations.sort(key=lambda x: duration_score(x[1]), reverse=True)
        primary_duration = consolidated_durations[0][0]
        
        # Now find the instant context that matches the duration's end date
        duration_end = contexts[primary_duration].end_date
        
        matching_instants = [
            (ctx_id, ctx) for ctx_id, ctx in consolidated_instants
            if ctx.instant_date == duration_end
        ]
        
        if matching_instants:
            primary_instant = matching_instants[0][0]
        else:
            # No exact match - find closest instant before or at duration end
            valid_instants = [
                (ctx_id, ctx) for ctx_id, ctx in consolidated_instants
                if ctx.instant_date and ctx.instant_date <= duration_end
            ]
            if valid_instants:
                valid_instants.sort(key=lambda x: x[1].instant_date or "", reverse=True)
                primary_instant = valid_instants[0][0]
    
    # Fallback: if no duration found, use most recent instant (excluding far-future dates)
    if not primary_instant and consolidated_instants:
        # Filter out dates that are likely filing dates (more than 60 days after most common date)
        instant_dates = [ctx.instant_date for _, ctx in consolidated_instants if ctx.instant_date]
        if instant_dates:
            # Find the most common date (likely fiscal period end)
            from collections import Counter
            date_counts = Counter(instant_dates)
            # Get dates that appear in durations as end dates
            duration_end_dates = {ctx.end_date for _, ctx in consolidated_durations if ctx.end_date}
            
            # Prefer instant dates that match duration end dates
            fiscal_instants = [
                (ctx_id, ctx) for ctx_id, ctx in consolidated_instants
                if ctx.instant_date in duration_end_dates
            ]
            
            if fiscal_instants:
                fiscal_instants.sort(key=lambda x: x[1].instant_date or "", reverse=True)
                primary_instant = fiscal_instants[0][0]
            else:
                # Just use most recent
                consolidated_instants.sort(key=lambda x: x[1].instant_date or "", reverse=True)
                primary_instant = consolidated_instants[0][0]
    
    return primary_instant, primary_duration


def get_context_compatible_set(contexts: Dict[str, XBRLContext], 
                               primary_context_id: str) -> Set[str]:
    """
    Get set of context IDs that are compatible with the primary context.
    
    Compatible means: same period and consolidated (no dimensions).
    
    Args:
        contexts: All parsed contexts
        primary_context_id: The primary context to match
    
    Returns:
        Set of compatible context IDs
    """
    compatible = {primary_context_id}
    
    if primary_context_id not in contexts:
        return compatible
    
    primary = contexts[primary_context_id]
    
    for ctx_id, ctx in contexts.items():
        if ctx_id == primary_context_id:
            continue
        
        # Must be consolidated and match period
        if ctx.is_consolidated() and ctx.matches_period(primary):
            compatible.add(ctx_id)
    
    return compatible


# SEC API requires User-Agent header
# Note: Do not include Host header as it can cause 404 errors
DEFAULT_HEADERS = {
    "User-Agent": "Financial Data Pipeline contact@example.com",
    "Accept-Encoding": "gzip, deflate"
}

# Disable proxy for SEC API requests (SEC API doesn't work well with proxies)
# Create a session that explicitly ignores proxy environment variables
def get_requests_session():
    """Get a requests session with proxy disabled."""
    import os
    session = requests.Session()
    # Explicitly disable proxy by setting empty dict
    session.proxies = {
        "http": "",
        "https": ""
    }
    # Also unset proxy env vars for this session
    original_proxies = {}
    for key in ['HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy']:
        if key in os.environ:
            original_proxies[key] = os.environ[key]
            del os.environ[key]
    return session, original_proxies

def restore_proxy_env(original_proxies):
    """Restore original proxy environment variables."""
    import os
    for key, value in original_proxies.items():
        os.environ[key] = value


@dataclass
class EnhancedFilingInfo:
    """Enhanced filing information with full metadata."""
    filing_index_url: str
    accession_number: str
    cik_number: str
    filing_type: str
    filing_date: str
    period_end_date: Optional[str] = None
    fiscal_year: Optional[int] = None
    fiscal_quarter: Optional[int] = None
    is_amended: bool = False
    amends_accession: Optional[str] = None
    primary_document: Optional[str] = None
    xbrl_url: Optional[str] = None


def get_filing_metadata(cik_number: str, filing_type: str = "10-K",
                       include_amendments: bool = False,
                       get_all_versions: bool = False) -> Optional[List[EnhancedFilingInfo]]:
    """
    Get comprehensive filing metadata from SEC submissions API.
    
    Args:
        cik_number: Company CIK number
        filing_type: Type of filing (10-K, 10-Q, etc.)
        include_amendments: Whether to include amended filings (10-K/A, 10-Q/A)
        get_all_versions: If True, return all filings; if False, return only the latest
    
    Returns:
        List of EnhancedFilingInfo objects or None if not found
    """
    # SEC submissions API endpoint
    submissions_url = f"https://data.sec.gov/submissions/CIK{cik_number}.json"
    cik_clean = cik_number.lstrip('0')
    
    try:
        session, original_proxies = get_requests_session()
        try:
            response = session.get(submissions_url, headers=DEFAULT_HEADERS, timeout=30)
        finally:
            restore_proxy_env(original_proxies)
        
        if response.status_code != 200:
            print(f"Failed to fetch submissions: HTTP {response.status_code}")
            return None
        
        data = response.json()
        
        # Get recent filings
        filings = data.get('filings', {}).get('recent', {})
        forms = filings.get('form', [])
        accession_numbers = filings.get('accessionNumber', [])
        filing_dates = filings.get('filingDate', [])
        is_xbrl = filings.get('isXBRL', [])
        primary_documents = filings.get('primaryDocument', [])
        report_dates = filings.get('reportDate', [])  # Period end date
        
        # Define which forms to match
        base_type = filing_type.replace('/A', '')
        target_forms = [base_type]
        if include_amendments:
            target_forms.append(f"{base_type}/A")
        
        results = []
        
        for i, form in enumerate(forms):
            if form in target_forms and i < len(accession_numbers):
                # Check if filing has XBRL data
                has_xbrl = is_xbrl[i] if i < len(is_xbrl) else True
                if not has_xbrl:
                    continue
                
                accession_number = accession_numbers[i]
                filing_date = filing_dates[i] if i < len(filing_dates) else None
                period_end = report_dates[i] if i < len(report_dates) else None
                primary_doc = primary_documents[i] if i < len(primary_documents) else None
                
                # Determine if amended and fiscal period
                is_amended = form.endswith('/A')
                
                # Parse fiscal year/quarter from period end date
                fiscal_year = None
                fiscal_quarter = None
                if period_end:
                    try:
                        dt = datetime.strptime(period_end, '%Y-%m-%d')
                        fiscal_year = dt.year
                        if base_type == '10-Q':
                            # Determine quarter based on month
                            fiscal_quarter = (dt.month - 1) // 3 + 1
                    except ValueError:
                        pass
                
                # Construct filing index URL
                filing_index_url = f"https://www.sec.gov/cgi-bin/viewer?action=view&cik={cik_clean}&accession_number={accession_number}&xbrl_version=v"
                
                info = EnhancedFilingInfo(
                    filing_index_url=filing_index_url,
                    accession_number=accession_number,
                    cik_number=cik_number,
                    filing_type=form,
                    filing_date=filing_date,
                    period_end_date=period_end,
                    fiscal_year=fiscal_year,
                    fiscal_quarter=fiscal_quarter,
                    is_amended=is_amended,
                    primary_document=primary_doc
                )
                
                results.append(info)
                
                if not get_all_versions:
                    break  # Only need the latest
        
        return results if results else None
        
    except Exception as e:
        print(f"Error fetching submissions: {str(e)}")
        import traceback
        traceback.print_exc()
        return None


def get_latest_filing_url(cik_number: str, filing_type: str = "10-K") -> Optional[Tuple[str, str, str]]:
    """
    Get the URL and accession number of the latest filing using SEC submissions API.
    
    Args:
        cik_number: Company CIK number (e.g., "0000320193" for Apple)
        filing_type: Type of filing (10-K, 10-Q, etc.)
    
    Returns:
        Tuple of (filing_index_url, accession_number, cik_number) or None if not found
    """
    # Remove leading zeros from CIK for API call
    cik_clean = cik_number.lstrip('0')
    
    # SEC submissions API endpoint
    submissions_url = f"https://data.sec.gov/submissions/CIK{cik_number}.json"
    
    try:
        session, original_proxies = get_requests_session()
        try:
            response = session.get(submissions_url, headers=DEFAULT_HEADERS, timeout=30)
        finally:
            restore_proxy_env(original_proxies)
        
        if response.status_code != 200:
            print(f"Failed to fetch submissions: HTTP {response.status_code}")
            return None
        
        data = response.json()
        
        # Get recent filings
        filings = data.get('filings', {}).get('recent', {})
        forms = filings.get('form', [])
        accession_numbers = filings.get('accessionNumber', [])
        filing_dates = filings.get('filingDate', [])
        is_xbrl = filings.get('isXBRL', [])
        
        # Find the most recent filing of the requested type with XBRL
        for i, form in enumerate(forms):
            if form == filing_type and i < len(accession_numbers):
                # Check if filing has XBRL data
                has_xbrl = is_xbrl[i] if i < len(is_xbrl) else True
                if not has_xbrl:
                    continue
                    
                accession_number = accession_numbers[i]
                filing_date = filing_dates[i] if i < len(filing_dates) else None
                
                # Construct filing index URL
                filing_index_url = f"https://www.sec.gov/cgi-bin/viewer?action=view&cik={cik_clean}&accession_number={accession_number}&xbrl_version=v"
                
                # Return full CIK number (with zeros) for Archives URL construction
                return filing_index_url, accession_number, cik_number
        
        print(f"No {filing_type} filing with XBRL found for CIK {cik_number}")
        return None
        
    except Exception as e:
        print(f"Error fetching submissions: {str(e)}")
        import traceback
        traceback.print_exc()
        return None


def find_xbrl_file_url(filing_index_url: str, accession_number: str, cik_number: str) -> Optional[str]:
    """
    Find the XBRL file URL from the filing index page or construct it directly.
    
    Args:
        filing_index_url: URL to the filing index page
        accession_number: SEC accession number (with dashes)
        cik_number: CIK number with leading zeros (e.g., "0000320193")
    
    Returns:
        URL to the XBRL ZIP file or None if not found
    """
    # First, try to construct URL directly (most reliable method)
    # XBRL files are typically at: https://www.sec.gov/Archives/edgar/data/{CIK}/{accession}/{accession}-xbrl.zip
    accession_clean = accession_number.replace('-', '')
    cik_clean = cik_number.lstrip('0')
    
    # Try multiple URL patterns - SEC Archives URLs need CIK with leading zeros
    possible_urls = [
        f"https://data.sec.gov/api/xbrl/companyfacts/{cik_number}.json",
        # Pattern 1: CIK with zeros, accession clean, accession with dashes
        f"https://www.sec.gov/Archives/edgar/data/{cik_number}/{accession_clean}/{accession_number}-xbrl.zip",
        # Pattern 2: CIK with zeros, accession clean, accession clean
        f"https://www.sec.gov/Archives/edgar/data/{cik_number}/{accession_clean}/{accession_clean}-xbrl.zip",
        # Pattern 3: CIK clean, accession clean, accession with dashes
        f"https://www.sec.gov/Archives/edgar/data/{cik_clean}/{accession_clean}/{accession_number}-xbrl.zip",
        # Pattern 4: CIK clean, accession clean, accession clean
        f"https://www.sec.gov/Archives/edgar/data/{cik_clean}/{accession_clean}/{accession_clean}-xbrl.zip",
    ]
    
    for url in possible_urls:
        try:
            # Test if URL exists - use GET instead of HEAD (some servers don't support HEAD)
            session, original_proxies = get_requests_session()
            try:
                test_response = session.get(url, headers=DEFAULT_HEADERS, timeout=10, allow_redirects=True, stream=True)
            finally:
                restore_proxy_env(original_proxies)
            if test_response.status_code == 200:
                # Check content type to ensure it's a ZIP file
                content_type = test_response.headers.get('content-type', '').lower()
                if 'zip' in content_type or url.endswith('.zip'):
                    print(f"Found XBRL file at: {url}")
                    test_response.close()
                    return url
            test_response.close()
        except Exception as e:
            continue
    
    # If direct construction fails, try parsing HTML
    try:
        session, original_proxies = get_requests_session()
        try:
            response = session.get(filing_index_url, headers=DEFAULT_HEADERS, timeout=30)
        finally:
            restore_proxy_env(original_proxies)
        
        if response.status_code == 200:
            # Parse HTML to find XBRL file link
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Look for XBRL file links
            links = soup.find_all('a', href=True)
            
            for link in links:
                href = link.get('href', '')
                text = link.get_text().lower()
                
                # Check if it's an XBRL file
                if ('xbrl' in href.lower() or 'xbrl' in text) and '.zip' in href.lower():
                    # Convert relative URL to absolute
                    if href.startswith('/'):
                        xbrl_url = f"https://www.sec.gov{href}"
                    elif href.startswith('http'):
                        xbrl_url = href
                    else:
                        # Extract base URL and construct full path
                        base_url = '/'.join(filing_index_url.split('/')[:5])
                        xbrl_url = f"{base_url}/{href}"
                    
                    print(f"Found XBRL file link: {xbrl_url}")
                    return xbrl_url
    except Exception as e:
        print(f"Error parsing filing index: {str(e)}")
    
    print("XBRL file URL not found")
    return None


def extract_taxonomy_version_from_xbrl(content: bytes) -> Optional[str]:
    """
    Extract the taxonomy version from XBRL content.
    
    Parses schemaRef elements and namespace declarations to identify
    the US-GAAP taxonomy version used in the filing.
    
    Args:
        content: Raw bytes content of XBRL ZIP file
    
    Returns:
        Taxonomy version string (e.g., "us-gaap-2023") or None
    """
    taxonomy_version = None
    
    try:
        temp_file = io.BytesIO(content)
        zip_ref = zipfile.ZipFile(temp_file, 'r')
        
        # Look for schema or XML files that contain taxonomy references
        for name in zip_ref.namelist():
            if name.endswith('.xsd') or name.endswith('.xml'):
                try:
                    file_content = zip_ref.read(name).decode('utf-8', errors='ignore')
                    
                    # Look for us-gaap namespace declarations
                    patterns = [
                        r'xmlns:us-gaap="(http://fasb\.org/us-gaap/\d{4}[^"]*)"',
                        r'schemaRef[^>]*href="[^"]*us-gaap[/-](\d{4})[^"]*"',
                        r'http://fasb\.org/us-gaap/(\d{4})',
                    ]
                    
                    for pattern in patterns:
                        match = re.search(pattern, file_content)
                        if match:
                            if 'fasb.org' in pattern:
                                # Full namespace URI
                                namespace_uri = match.group(1) if 'xmlns' in pattern else f"http://fasb.org/us-gaap/{match.group(1)}"
                                taxonomy_version = extract_taxonomy_version(namespace_uri)
                            else:
                                # Just the year
                                taxonomy_version = f"us-gaap-{match.group(1)}"
                            
                            if taxonomy_version:
                                break
                    
                    if taxonomy_version:
                        break
                        
                except Exception:
                    continue
        
        zip_ref.close()
        
        # Also check HTML files for inline XBRL
        if not taxonomy_version:
            temp_file = io.BytesIO(content)
            zip_ref = zipfile.ZipFile(temp_file, 'r')
            
            html_files = [f for f in zip_ref.namelist() 
                         if f.endswith('.htm') or f.endswith('.html')]
            
            for html_file in html_files:
                try:
                    html_content = zip_ref.read(html_file).decode('utf-8', errors='ignore')
                    
                    # Look for taxonomy reference in HTML
                    match = re.search(r'http://fasb\.org/us-gaap/(\d{4})', html_content)
                    if match:
                        taxonomy_version = f"us-gaap-{match.group(1)}"
                        break
                except Exception:
                    continue
            
            zip_ref.close()
            
    except Exception as e:
        print(f"Error extracting taxonomy version: {str(e)}")
    
    return taxonomy_version


@dataclass
class ExtractionResultWithLineage:
    """Container for extraction results with full lineage."""
    financial_data: Dict[str, float]
    lineage: Dict[str, DataLineage]
    taxonomy_version: Optional[str] = None
    source_file: Optional[str] = None


def fetch_xbrl_data_with_metadata(cik_number: str, filing_type: str = "10-K",
                                  include_amendments: bool = False) -> Optional[Tuple[Dict, EnhancedFilingInfo]]:
    """
    Fetch XBRL filing with comprehensive metadata.
    
    Args:
        cik_number: Company CIK number
        filing_type: Type of filing (10-K, 10-Q, etc.)
        include_amendments: Whether to include amended filings
    
    Returns:
        Tuple of (financial_data, filing_info) or None if fetch fails
    """
    print(f"Fetching {filing_type} filing for CIK {cik_number} with enhanced metadata...")
    
    # Add small delay to respect SEC rate limits
    time.sleep(0.1)
    
    # Step 1: Get filing metadata
    filing_infos = get_filing_metadata(cik_number, filing_type, include_amendments)
    if not filing_infos:
        return None
    
    filing_info = filing_infos[0]  # Get the most recent
    print(f"Found filing: {filing_info.accession_number} (date: {filing_info.filing_date})")
    
    # Step 2: Find XBRL file URL
    xbrl_url = find_xbrl_file_url(
        filing_info.filing_index_url,
        filing_info.accession_number,
        filing_info.cik_number
    )
    if not xbrl_url:
        print("Could not locate XBRL file URL")
        return None
    
    filing_info.xbrl_url = xbrl_url
    print(f"Downloading XBRL file from: {xbrl_url}")
    
    # Step 3: Download and parse XBRL file
    try:
        session, original_proxies = get_requests_session()
        try:
            response = session.get(xbrl_url, headers=DEFAULT_HEADERS, timeout=60)
        finally:
            restore_proxy_env(original_proxies)
        
        if response.status_code != 200:
            print(f"Failed to download filing: HTTP {response.status_code}")
            return None
        
        # Extract taxonomy version before parsing
        taxonomy_version = extract_taxonomy_version_from_xbrl(response.content)
        if taxonomy_version:
            print(f"Detected taxonomy version: {taxonomy_version}")
        
        # Parse XBRL with lineage tracking
        result = parse_xbrl_with_lineage(response.content, taxonomy_version)
        
        if result and result.financial_data:
            print(f"Successfully extracted {len(result.financial_data)} metrics")
            
            # Create FilingMetadata for the return
            return result.financial_data, filing_info
        else:
            print("No financial data extracted from XBRL file")
            return None
            
    except Exception as e:
        print(f"Error downloading/parsing filing: {str(e)}")
        import traceback
        traceback.print_exc()
        return None


def fetch_all_filing_versions(cik_number: str, filing_type: str = "10-K",
                              period_end_date: Optional[str] = None) -> List[EnhancedFilingInfo]:
    """
    Fetch all versions of filings for a company.
    
    Used to track restatements and amendments.
    
    Args:
        cik_number: Company CIK number
        filing_type: Type of filing
        period_end_date: Optional filter by period end date
    
    Returns:
        List of EnhancedFilingInfo objects ordered by filing date
    """
    filing_infos = get_filing_metadata(
        cik_number, filing_type,
        include_amendments=True,
        get_all_versions=True
    )
    
    if not filing_infos:
        return []
    
    # Filter by period end date if specified
    if period_end_date:
        filing_infos = [f for f in filing_infos if f.period_end_date == period_end_date]
    
    # Sort by filing date (oldest first for version tracking)
    filing_infos.sort(key=lambda x: x.filing_date or '')
    
    return filing_infos


def fetch_xbrl_data(cik_number: str, filing_type: str = "10-K") -> Optional[Dict]:
    """
    Fetch XBRL filing from SEC EDGAR and extract financial data.
    
    Args:
        cik_number: Company CIK number (e.g., "0000320193" for Apple)
        filing_type: Type of filing (10-K, 10-Q, etc.)
    
    Returns:
        Dictionary containing parsed financial data or None if fetch fails
    """
    print(f"Fetching {filing_type} filing for CIK {cik_number}...")
    
    # Add small delay to respect SEC rate limits
    time.sleep(0.1)
    
    # Step 1: Get latest filing URL
    filing_info = get_latest_filing_url(cik_number, filing_type)
    if not filing_info:
        return None
    
    filing_index_url, accession_number, cik_full = filing_info
    print(f"Found filing: {accession_number}")
    
    # Step 2: Find XBRL file URL
    xbrl_url = find_xbrl_file_url(filing_index_url, accession_number, cik_full)
    if not xbrl_url:
        print("Could not locate XBRL file URL")
        return None
    
    print(f"Downloading XBRL file from: {xbrl_url}")
    
    # Step 3: Download and parse XBRL file
    return fetch_and_parse_filing(cik_number, filing_type, xbrl_url)


def parse_xbrl_file(xbrl_file_path) -> Dict:
    """
    Parse an XBRL file and extract financial data.
    
    Args:
        xbrl_file_path: Path to the XBRL XML file or ZIP archive, bytes content, or file-like object
    
    Returns:
        Dictionary containing extracted financial metrics
    """
    financial_data = {}
    
    try:
        # Handle bytes content (downloaded file)
        if isinstance(xbrl_file_path, bytes):
            # Try to open as ZIP first
            try:
                temp_file = io.BytesIO(xbrl_file_path)
                zip_ref = zipfile.ZipFile(temp_file, 'r')
                
                # Find the XBRL instance file
                # Modern SEC filings use Inline XBRL (iXBRL) in HTML files
                # Look for HTML files first (main filing), then XML instance files
                html_files = [f for f in zip_ref.namelist() 
                             if (f.endswith('.htm') or f.endswith('.html')) 
                             and not f.startswith('a10-kexhibit')]  # Exclude exhibit files
                
                xml_instance_files = []
                excluded_suffixes = ['_lab.xml', '_pre.xml', '_cal.xml', '_def.xml']
                
                for name in zip_ref.namelist():
                    if name.endswith('.xml'):
                        # Exclude label, presentation, calculation, and definition files
                        if any(name.lower().endswith(suffix) for suffix in excluded_suffixes):
                            continue
                        # Look for instance files
                        if 'instance' in name.lower():
                            xml_instance_files.append(name)
                
                # Prefer HTML files (Inline XBRL), then XML instance files
                if html_files:
                    # Use the largest HTML file (usually the main filing)
                    xbrl_file = max(html_files, key=lambda f: len(zip_ref.read(f)))
                    print(f"Parsing Inline XBRL HTML file: {xbrl_file}")
                    html_content = zip_ref.read(xbrl_file).decode('utf-8', errors='ignore')
                    zip_ref.close()
                    
                    # Parse HTML and extract XBRL data
                    soup = BeautifulSoup(html_content, 'html.parser')
                    # Find all elements with ix:nonFraction, ix:nonNumeric, or us-gaap namespace
                    # These contain the financial data
                    root = soup
                elif xml_instance_files:
                    xbrl_file = max(xml_instance_files, key=lambda f: len(zip_ref.read(f)))
                    print(f"Parsing XBRL XML file: {xbrl_file}")
                    xbrl_content = zip_ref.read(xbrl_file)
                    zip_ref.close()
                    root = ET.fromstring(xbrl_content)
                else:
                    print("No XBRL instance files found in archive")
                    zip_ref.close()
                    return financial_data
            except zipfile.BadZipFile:
                # Not a ZIP file, try parsing as XML directly
                root = ET.fromstring(xbrl_file_path)
        
        # Handle file path (string)
        elif isinstance(xbrl_file_path, str):
            if xbrl_file_path.endswith('.zip'):
                zip_ref = zipfile.ZipFile(xbrl_file_path, 'r')
                try:
                    xbrl_files = []
                    excluded_suffixes = ['_lab.xml', '_pre.xml', '_cal.xml', '_def.xml']
                    
                    # Look for HTML files first (Inline XBRL), then XML instance files
                    html_files = [f for f in zip_ref.namelist() 
                                 if (f.endswith('.htm') or f.endswith('.html')) 
                                 and not f.startswith('a10-kexhibit')]  # Exclude exhibit files
                    
                    xml_instance_files = []
                    for name in zip_ref.namelist():
                        if name.endswith('.xml'):
                            # Exclude label, presentation, calculation, and definition files
                            if any(name.lower().endswith(suffix) for suffix in excluded_suffixes):
                                continue
                            # Look for instance files
                            if 'instance' in name.lower():
                                xml_instance_files.append(name)
                    
                    # Prefer HTML files (Inline XBRL), then XML instance files
                    if html_files:
                        # Use the largest HTML file (usually the main filing)
                        xbrl_file = max(html_files, key=lambda f: len(zip_ref.read(f)))
                        print(f"Parsing Inline XBRL HTML file: {xbrl_file}")
                        html_content = zip_ref.read(xbrl_file).decode('utf-8', errors='ignore')
                        zip_ref.close()
                        
                        # Parse HTML and extract XBRL data
                        soup = BeautifulSoup(html_content, 'html.parser')
                        root = soup
                    elif xml_instance_files:
                        xbrl_file = max(xml_instance_files, key=lambda f: len(zip_ref.read(f)))
                        print(f"Parsing XBRL XML file: {xbrl_file}")
                        xbrl_content = zip_ref.read(xbrl_file)
                        zip_ref.close()
                        root = ET.fromstring(xbrl_content)
                    else:
                        print("No XBRL instance files found in archive")
                        zip_ref.close()
                        return financial_data
                finally:
                    zip_ref.close()
            else:
                # Direct XML file
                tree = ET.parse(xbrl_file_path)
                root = tree.getroot()
        else:
            # File-like object
            root = ET.parse(xbrl_file_path).getroot()
        
        # Extract financial data from XBRL
        financial_data = extract_data_from_xbrl(root)
        
    except Exception as e:
        print(f"Error parsing XBRL file: {str(e)}")
        import traceback
        traceback.print_exc()
    
    return financial_data


def parse_xbrl_with_lineage(xbrl_content: bytes,
                            taxonomy_version: Optional[str] = None) -> Optional[ExtractionResultWithLineage]:
    """
    Parse XBRL content and extract financial data with full lineage tracking.
    
    Args:
        xbrl_content: Raw bytes content of XBRL ZIP file
        taxonomy_version: Optional pre-detected taxonomy version
    
    Returns:
        ExtractionResultWithLineage with data and lineage, or None if parsing fails
    """
    financial_data = {}
    lineage_data = {}
    source_file = None
    
    try:
        temp_file = io.BytesIO(xbrl_content)
        zip_ref = zipfile.ZipFile(temp_file, 'r')
        
        # Find the main XBRL instance file
        html_files = [f for f in zip_ref.namelist() 
                     if (f.endswith('.htm') or f.endswith('.html')) 
                     and not f.startswith('a10-kexhibit')]
        
        xml_instance_files = []
        excluded_suffixes = ['_lab.xml', '_pre.xml', '_cal.xml', '_def.xml']
        
        for name in zip_ref.namelist():
            if name.endswith('.xml'):
                if any(name.lower().endswith(suffix) for suffix in excluded_suffixes):
                    continue
                if 'instance' in name.lower():
                    xml_instance_files.append(name)
        
        extraction_method = 'ixbrl'
        
        if html_files:
            source_file = max(html_files, key=lambda f: len(zip_ref.read(f)))
            print(f"Parsing Inline XBRL HTML file: {source_file}")
            html_content = zip_ref.read(source_file).decode('utf-8', errors='ignore')
            soup = BeautifulSoup(html_content, 'html.parser')
            root = soup
        elif xml_instance_files:
            source_file = max(xml_instance_files, key=lambda f: len(zip_ref.read(f)))
            print(f"Parsing XBRL XML file: {source_file}")
            xbrl_content = zip_ref.read(source_file)
            root = ET.fromstring(xbrl_content)
            extraction_method = 'xml'
        else:
            print("No XBRL instance files found in archive")
            zip_ref.close()
            return None
        
        zip_ref.close()
        
        # Extract data with lineage
        financial_data, lineage_data = extract_data_with_lineage(
            root, extraction_method, source_file, taxonomy_version
        )
        
        return ExtractionResultWithLineage(
            financial_data=financial_data,
            lineage=lineage_data,
            taxonomy_version=taxonomy_version,
            source_file=source_file
        )
        
    except zipfile.BadZipFile:
        # Not a ZIP file, try parsing as XML directly
        try:
            root = ET.fromstring(xbrl_content)
            financial_data, lineage_data = extract_data_with_lineage(
                root, 'xml', None, taxonomy_version
            )
            return ExtractionResultWithLineage(
                financial_data=financial_data,
                lineage=lineage_data,
                taxonomy_version=taxonomy_version
            )
        except Exception as e:
            print(f"Error parsing XBRL content: {str(e)}")
            return None
    except Exception as e:
        print(f"Error parsing XBRL file with lineage: {str(e)}")
        import traceback
        traceback.print_exc()
        return None


def extract_data_with_lineage(root, extraction_method: str,
                              source_file: Optional[str],
                              taxonomy_version: Optional[str]) -> Tuple[Dict[str, float], Dict[str, DataLineage]]:
    """
    Extract financial data with context-aware parsing and comprehensive lineage tracking.
    
    This function ensures that:
    1. Balance sheet items (Assets, Liabilities, Equity) come from the SAME instant context
    2. Income statement items (Revenue, Net Income, etc.) come from the SAME duration context
    3. Only consolidated (non-segmented) data is extracted
    
    Args:
        root: Parsed XBRL root (BeautifulSoup or ET.Element)
        extraction_method: Method used ('ixbrl' or 'xml')
        source_file: Source file name
        taxonomy_version: Taxonomy version
    
    Returns:
        Tuple of (financial_data, lineage_data)
    """
    financial_data = {}
    lineage_data = {}
    
    from bs4 import BeautifulSoup as BS
    is_html = isinstance(root, BS) or (hasattr(root, 'find_all') and not hasattr(root, 'findall'))
    
    if is_html:
        # Step 1: Parse all contexts
        print("Parsing XBRL contexts...")
        contexts = parse_xbrl_contexts(root)
        print(f"Found {len(contexts)} contexts ({sum(1 for c in contexts.values() if c.is_consolidated())} consolidated)")
        
        # Step 2: Find primary contexts for extraction
        primary_instant, primary_duration = find_primary_contexts(contexts)
        
        if primary_instant:
            ctx = contexts[primary_instant]
            print(f"Primary instant context: {primary_instant} (date: {ctx.instant_date})")
        if primary_duration:
            ctx = contexts[primary_duration]
            print(f"Primary duration context: {primary_duration} (period: {ctx.start_date} to {ctx.end_date})")
        
        # Get compatible context sets
        instant_contexts = get_context_compatible_set(contexts, primary_instant) if primary_instant else set()
        duration_contexts = get_context_compatible_set(contexts, primary_duration) if primary_duration else set()
        
        # Expanded financial metric patterns
        # Balance sheet items (instant) - Assets, Liabilities, Equity
        balance_sheet_patterns = {
            'TotalAssets': ['Assets', 'AssetsTotal'],
            'TotalLiabilities': ['Liabilities', 'LiabilitiesTotal'],
            'TotalEquity': ['StockholdersEquity', 'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest', 
                          'Equity', 'TotalEquity'],
            'CurrentAssets': ['AssetsCurrent'],
            'CurrentLiabilities': ['LiabilitiesCurrent'],
            'LongTermDebt': ['LongTermDebt', 'LongTermDebtNoncurrent'],
            'CashAndCashEquivalents': ['CashAndCashEquivalentsAtCarryingValue', 'Cash'],
            'AccountsReceivable': ['AccountsReceivableNetCurrent', 'AccountsReceivableNet'],
            'Inventory': ['InventoryNet', 'Inventory'],
            'PropertyPlantEquipment': ['PropertyPlantAndEquipmentNet'],
            'Goodwill': ['Goodwill'],
            'IntangibleAssets': ['IntangibleAssetsNetExcludingGoodwill', 'FiniteLivedIntangibleAssetsNet'],
            'AccountsPayable': ['AccountsPayableCurrent', 'AccountsPayable'],
            'RetainedEarnings': ['RetainedEarningsAccumulatedDeficit', 'RetainedEarnings'],
            'CommonStock': ['CommonStocksIncludingAdditionalPaidInCapital', 'CommonStockValue'],
        }
        
        # Income statement items (duration) - Revenue, Expenses, Income
        income_statement_patterns = {
            'Revenue': ['RevenueFromContractWithCustomerExcludingAssessedTax', 'Revenues', 
                       'SalesRevenueNet', 'RevenueFromContractWithCustomerIncludingAssessedTax'],
            'CostOfRevenue': ['CostOfGoodsAndServicesSold', 'CostOfRevenue', 'CostOfGoodsSold'],
            'GrossProfit': ['GrossProfit'],
            'OperatingExpenses': ['OperatingExpenses'],
            'ResearchAndDevelopment': ['ResearchAndDevelopmentExpense'],
            'SellingGeneralAdmin': ['SellingGeneralAndAdministrativeExpense'],
            'OperatingIncome': ['OperatingIncomeLoss', 'OperatingIncome'],
            'InterestExpense': ['InterestExpense', 'InterestExpenseDebt'],
            'InterestIncome': ['InterestIncome', 'InvestmentIncomeInterest'],
            'NetIncome': ['NetIncomeLoss', 'ProfitLoss', 'NetIncome'],
            'EarningsPerShareBasic': ['EarningsPerShareBasic'],
            'EarningsPerShareDiluted': ['EarningsPerShareDiluted'],
            'WeightedAverageShares': ['WeightedAverageNumberOfSharesOutstandingBasic'],
            'IncomeTaxExpense': ['IncomeTaxExpenseBenefit'],
            'DepreciationAmortization': ['DepreciationDepletionAndAmortization', 'Depreciation'],
        }
        
        # Build unit mapping
        unit_map = {}
        unit_elements = root.find_all('xbrli:unit') + root.find_all('unit')
        for unit_elem in unit_elements:
            unit_id = unit_elem.get('id', '')
            if unit_id:
                divide_elem = unit_elem.find('xbrli:divide') or unit_elem.find('divide')
                measure_elem = unit_elem.find('xbrli:measure') or unit_elem.find('measure')
                
                if divide_elem:
                    unit_map[unit_id] = {'type': 'divide', 'factor': 1}
                elif measure_elem:
                    measure_text = measure_elem.get_text(strip=True) if hasattr(measure_elem, 'get_text') else (measure_elem.text or '')
                    if 'thousands' in measure_text.lower():
                        unit_map[unit_id] = {'type': 'multiply', 'factor': 1000}
                    elif 'millions' in measure_text.lower():
                        unit_map[unit_id] = {'type': 'multiply', 'factor': 1000000}
                    else:
                        unit_map[unit_id] = {'type': 'pure', 'factor': 1}
        
        # Find numeric elements
        non_fraction_elements = root.find_all('ix:nonfraction')
        if not non_fraction_elements:
            all_elements = root.find_all(attrs={'name': True})
            non_fraction_elements = [e for e in all_elements if e.get_text(strip=True)]
        
        # Collect candidates by metric (to handle multiple matches)
        balance_sheet_candidates = {metric: [] for metric in balance_sheet_patterns}
        income_statement_candidates = {metric: [] for metric in income_statement_patterns}
        
        # Process all elements
        for element in non_fraction_elements:
            name_attr = element.get('name', '')
            if not name_attr:
                continue
            
            local_name = name_attr.split(':')[-1] if ':' in name_attr else name_attr
            namespace_prefix = name_attr.split(':')[0] if ':' in name_attr else None
            
            value_text = element.get_text(strip=True)
            if not value_text:
                continue
            
            unit_ref = element.get('unitref', '')
            scale_attr = element.get('scale', '')
            context_ref = element.get('contextref', '')
            
            # CRITICAL: Only process elements from valid contexts
            context = contexts.get(context_ref)
            if not context:
                continue  # Unknown context, skip
            
            if not context.is_consolidated():
                continue  # Segmented data, skip
            
            # Determine scaling
            scale_factor = 1
            scale_power = 0
            if scale_attr:
                try:
                    scale_power = int(scale_attr)
                    scale_factor = 10 ** scale_power
                except (ValueError, TypeError):
                    pass
            
            if unit_ref and unit_ref in unit_map:
                unit_info = unit_map[unit_ref]
                if unit_info['type'] == 'multiply':
                    scale_factor = unit_info.get('factor', 1)
                    scale_power = {1000: 3, 1000000: 6}.get(scale_factor, 0)
            
            # Check for extension
            is_extension = namespace_prefix and namespace_prefix.lower() not in ['us-gaap', 'dei', 'srt', 'ix']
            
            # Try to parse value
            try:
                clean_value = value_text.replace(',', '').replace('$', '').replace('(', '-').replace(')', '').strip()
                value = float(clean_value)
                original_value = value
                
                # Apply scaling (except for per-share metrics)
                is_per_share = 'pershare' in local_name.lower()
                if not is_per_share:
                    value = value * scale_factor
            except (ValueError, AttributeError):
                continue
            
            # Match against balance sheet patterns (instant contexts)
            if context_ref in instant_contexts:
                for metric_name, patterns in balance_sheet_patterns.items():
                    matched = False
                    match_type = None
                    
                    for pattern in patterns:
                        if _pattern_matches(local_name, pattern):
                            # Additional exclusion check for balance sheet items
                            if not _should_exclude_balance_sheet(local_name, metric_name):
                                matched = True
                                match_type = 'exact' if local_name.lower() == pattern.lower() else 'pattern'
                                break
                    
                    if matched:
                        confidence = calculate_confidence_score(
                            extraction_method, match_type,
                            is_extension=is_extension,
                            has_context_match=True
                        )
                        
                        lineage = DataLineage(
                            extraction_method=extraction_method,
                            source_file=source_file,
                            source_tag=name_attr,
                            source_context=context_ref,
                            taxonomy_version=taxonomy_version,
                            scale_applied=scale_power,
                            unit_ref=unit_ref,
                            original_value=original_value,
                            confidence_score=confidence,
                            is_extension=is_extension,
                            match_type=match_type
                        )
                        
                        balance_sheet_candidates[metric_name].append({
                            'value': value,
                            'name': name_attr,
                            'context': context_ref,
                            'is_total': 'total' in local_name.lower(),
                            'lineage': lineage
                        })
                        break
            
            # Match against income statement patterns (duration contexts)
            if context_ref in duration_contexts:
                for metric_name, patterns in income_statement_patterns.items():
                    matched = False
                    match_type = None
                    
                    for pattern in patterns:
                        if _pattern_matches(local_name, pattern):
                            matched = True
                            match_type = 'exact' if local_name.lower() == pattern.lower() else 'pattern'
                            break
                    
                    if matched:
                        confidence = calculate_confidence_score(
                            extraction_method, match_type,
                            is_extension=is_extension,
                            has_context_match=True
                        )
                        
                        lineage = DataLineage(
                            extraction_method=extraction_method,
                            source_file=source_file,
                            source_tag=name_attr,
                            source_context=context_ref,
                            taxonomy_version=taxonomy_version,
                            scale_applied=scale_power,
                            unit_ref=unit_ref,
                            original_value=original_value,
                            confidence_score=confidence,
                            is_extension=is_extension,
                            match_type=match_type
                        )
                        
                        income_statement_candidates[metric_name].append({
                            'value': value,
                            'name': name_attr,
                            'context': context_ref,
                            'lineage': lineage
                        })
                        break
        
        # Select best candidate for each balance sheet metric
        for metric_name, candidates in balance_sheet_candidates.items():
            if candidates:
                # Prefer items marked as "total", then pick largest absolute value
                total_items = [c for c in candidates if c.get('is_total')]
                if total_items:
                    best = max(total_items, key=lambda x: abs(x['value']))
                else:
                    best = max(candidates, key=lambda x: abs(x['value']))
                
                financial_data[metric_name] = best['value']
                lineage_data[metric_name] = best['lineage']
        
        # Select best candidate for each income statement metric
        for metric_name, candidates in income_statement_candidates.items():
            if candidates:
                # Pick largest absolute value (or most specific match)
                best = max(candidates, key=lambda x: abs(x['value']))
                financial_data[metric_name] = best['value']
                lineage_data[metric_name] = best['lineage']
        
        # Validate balance sheet equation: Assets = Liabilities + Equity
        if all(k in financial_data for k in ['TotalAssets', 'TotalLiabilities', 'TotalEquity']):
            assets = financial_data['TotalAssets']
            liab_equity = financial_data['TotalLiabilities'] + financial_data['TotalEquity']
            diff = abs(assets - liab_equity)
            tolerance = max(abs(assets), abs(liab_equity)) * 0.01  # 1% tolerance
            
            if diff <= tolerance:
                print(f"[OK] Balance sheet balances: Assets={assets:,.0f}, L+E={liab_equity:,.0f}")
            else:
                print(f"[WARN] Balance sheet mismatch: Assets={assets:,.0f}, L+E={liab_equity:,.0f}, diff={diff:,.0f}")
                # Add warning to lineage
                for metric in ['TotalAssets', 'TotalLiabilities', 'TotalEquity']:
                    if metric in lineage_data:
                        lineage_data[metric].add_warning(f"Balance sheet does not balance (diff={diff:,.0f})")
        
        print(f"Extracted {len(financial_data)} financial metrics with context-aware parsing")
    
    else:
        # XML format - simplified extraction with lineage
        financial_data = extract_data_from_xbrl(root)
        # Create basic lineage for XML extraction
        for metric_name in financial_data:
            lineage_data[metric_name] = DataLineage(
                extraction_method='xml',
                source_file=source_file,
                taxonomy_version=taxonomy_version,
                confidence_score=0.9
            )
    
    return financial_data, lineage_data


def _pattern_matches(local_name: str, pattern: str) -> bool:
    """Check if a local name matches a pattern."""
    local_lower = local_name.lower()
    pattern_lower = pattern.lower()
    
    # Exact match
    if local_lower == pattern_lower:
        return True
    
    # Contains match with word boundaries
    if len(pattern_lower) >= 5:
        word_pattern = r'(^|[^a-z])' + re.escape(pattern_lower) + r'([^a-z]|$)'
        if re.search(word_pattern, local_lower):
            return True
    
    return False


def _should_exclude_balance_sheet(local_name: str, metric_name: str) -> bool:
    """Check if a balance sheet item should be excluded based on naming conflicts."""
    local_lower = local_name.lower()
    
    exclusion_rules = {
        'TotalAssets': ['liabilities', 'liability', 'equity', 'deficit'],
        'TotalLiabilities': ['assets', 'asset', 'equity'],
        'TotalEquity': ['liabilities', 'liability', 'assets', 'asset'],
        'CurrentAssets': ['liabilities', 'liability', 'noncurrent'],
        'CurrentLiabilities': ['assets', 'asset', 'noncurrent'],
    }
    
    for exclude_term in exclusion_rules.get(metric_name, []):
        if exclude_term in local_lower:
            return True
    
    return False


def extract_data_from_xbrl(root) -> Dict:
    """
    Extract relevant financial data from XBRL root element.
    
    Args:
        root: XML root element from parsed XBRL file
    
    Returns:
        Dictionary with financial metrics
    """
    financial_data = {}
    
    # Check if this is a BeautifulSoup object (HTML/Inline XBRL) or XML Element
    # BeautifulSoup objects have find_all but not findall, and are not ET.Element
    from bs4 import BeautifulSoup as BS
    is_html = isinstance(root, BS) or (hasattr(root, 'find_all') and not hasattr(root, 'findall'))
    
    if is_html:
        # Handle Inline XBRL (HTML format)
        # Look for elements with ix:nonFraction or us-gaap attributes
        # These contain the financial data embedded in HTML
        
        # Common financial metric patterns in Inline XBRL
        # Note: Order matters - more specific patterns should come first
        metric_patterns = {
            'Revenue': ['RevenueFromContractWithCustomerExcludingAssessedTax', 'SalesRevenueNet', 'Revenues'],
            'NetIncome': ['NetIncomeLoss', 'ProfitLoss', 'NetIncome'],
            'TotalAssets': ['AssetsTotal', 'Assets'],  # Prefer AssetsTotal, fallback to Assets (will pick largest)
            'TotalLiabilities': ['LiabilitiesTotal', 'Liabilities'],  # Prefer LiabilitiesTotal, fallback to Liabilities
            'TotalEquity': ['StockholdersEquity', 'Equity'],  # StockholdersEquity is more specific
            'OperatingIncome': ['OperatingIncomeLoss', 'OperatingIncome'],
            'EarningsPerShare': ['EarningsPerShareBasic', 'EarningsPerShareDiluted']
        }
        
        # Collect all candidate values for balance sheet items to pick the largest (which should be the total)
        balance_sheet_candidates = {
            'TotalAssets': [],
            'TotalLiabilities': [],
            'TotalEquity': []
        }
        
        # Find all elements with ix:nonFraction (numeric financial data)
        # These contain the actual financial values
        # Use the tag name directly (BeautifulSoup handles namespaced tags)
        non_fraction_elements = root.find_all('ix:nonfraction')
        
        # If no ix:nonFraction elements found, try alternative method
        if not non_fraction_elements:
            all_elements = root.find_all(attrs={'name': True})
            non_fraction_elements = [e for e in all_elements if e.get_text(strip=True)]
        
        # First pass: Build unit mapping from unit definitions
        unit_map = {}
        unit_elements = root.find_all('xbrli:unit') + root.find_all('unit')
        for unit_elem in unit_elements:
            unit_id = unit_elem.get('id', '')
            if unit_id:
                # Check for divide or multiply
                divide_elem = unit_elem.find('xbrli:divide') or unit_elem.find('divide')
                measure_elem = unit_elem.find('xbrli:measure') or unit_elem.find('measure')
                
                if divide_elem:
                    # Handle divided units (like per-share)
                    numerator = divide_elem.find('xbrli:unitNumerator') or divide_elem.find('unitNumerator')
                    if numerator:
                        measure = numerator.find('xbrli:measure') or numerator.find('measure')
                        if measure:
                            unit_map[unit_id] = {'type': 'divide', 'measure': measure.get_text(strip=True) if hasattr(measure, 'get_text') else measure.text}
                elif measure_elem:
                    measure_text = measure_elem.get_text(strip=True) if hasattr(measure_elem, 'get_text') else (measure_elem.text or '')
                    if 'thousands' in measure_text.lower() or 'thousand' in measure_text.lower():
                        unit_map[unit_id] = {'type': 'multiply', 'factor': 1000}
                    elif 'millions' in measure_text.lower() or 'million' in measure_text.lower():
                        unit_map[unit_id] = {'type': 'multiply', 'factor': 1000000}
                    else:
                        unit_map[unit_id] = {'type': 'pure', 'factor': 1}
        
        # Track which elements have been matched to prevent duplicate assignments
        matched_elements = set()  # Track (name_attr, value) tuples that have been matched
        
        for element in non_fraction_elements:
            name_attr = element.get('name', '')
            if not name_attr:
                continue
                
            # Extract the local name (after the last colon)
            local_name = name_attr.split(':')[-1] if ':' in name_attr else name_attr
            
            # Get the value from the text content (Inline XBRL stores values in text, not value attribute)
            value_text = element.get_text(strip=True)
            if not value_text:
                continue
            
            # Get unit reference and scale to determine scaling factor
            unit_ref = element.get('unitref', '')
            scale_attr = element.get('scale', '')
            
            # Determine scaling factor
            scale_factor = 1
            if scale_attr:
                try:
                    # Scale attribute: "0" = no scaling, "3" = thousands (10^3), "6" = millions (10^6)
                    scale_power = int(scale_attr)
                    scale_factor = 10 ** scale_power
                except (ValueError, TypeError):
                    pass
            
            # Also check unit map (unit map takes precedence)
            if unit_ref and unit_ref in unit_map:
                unit_info = unit_map[unit_ref]
                if unit_info['type'] == 'multiply':
                    scale_factor = unit_info.get('factor', 1)
                elif unit_info['type'] == 'divide':
                    # Per-share values - handled separately
                    scale_factor = 1  # Don't scale per-share values
            
            # Match against our metric patterns - ensure each element only matches one metric
            matched_metric = None
            for metric_name, patterns in metric_patterns.items():
                if matched_metric:
                    break  # Already matched this element to a metric
                if metric_name in financial_data and metric_name not in balance_sheet_candidates:
                    continue  # Skip if already found (except balance sheet items which collect candidates)
                    
                for pattern in patterns:
                    if matched_metric:
                        break
                    # Check if pattern matches (case-insensitive)
                    pattern_lower = pattern.lower()
                    local_name_lower = local_name.lower()
                    name_attr_lower = name_attr.lower()
                    
                    # More precise matching: prefer exact matches or matches with "Total"
                    # Use word boundary matching to avoid cross-matches
                    pattern_matches = False
                    
                    # Exclusion list: terms that should NOT appear for this pattern
                    exclusion_map = {
                        'assets': ['liabilities', 'liability'],
                        'liabilities': ['assets', 'asset'],
                        'equity': ['liabilities', 'liability', 'assets', 'asset'],
                        'revenue': ['expense', 'cost'],
                        'netincome': ['expense', 'cost'],
                        'operatingincome': ['expense', 'cost']
                    }
                    
                    # Check for conflicting terms first
                    should_exclude = False
                    for exclude_term in exclusion_map.get(pattern_lower, []):
                        if exclude_term in local_name_lower or exclude_term in name_attr_lower:
                            should_exclude = True
                            break
                    
                    if should_exclude:
                        pattern_matches = False
                    # Exact match (best) - e.g., "Assets" == "Assets"
                    elif pattern_lower == local_name_lower:
                        pattern_matches = True
                    # Ends with pattern (good for namespaced: us-gaap:Assets)
                    elif name_attr_lower.endswith(':' + pattern_lower):
                        pattern_matches = True
                    # Contains pattern and "total" (good for AssetsTotal, LiabilitiesTotal)
                    elif 'total' in local_name_lower and pattern_lower in local_name_lower:
                        # Make sure it's the right pattern (e.g., "assetstotal" contains "assets" not "liabilities")
                        # Check that conflicting terms are NOT present
                        if not any(exclude_term in local_name_lower 
                                  for exclude_term in exclusion_map.get(pattern_lower, [])):
                            pattern_matches = True
                    # Word boundary match: pattern must be a complete word
                    # e.g., "Assets" matches "Assets" or "AssetsTotal" but not "OtherAssetsCurrent"
                    elif len(pattern_lower) >= 5:  # Only for substantial patterns
                        # Check if pattern appears as a word boundary (start of word or after word boundary)
                        import re
                        # Pattern should be at start or after a word boundary, and not part of another word
                        word_boundary_pattern = r'(^|[^a-z])' + re.escape(pattern_lower) + r'([^a-z]|$)'
                        if re.search(word_boundary_pattern, local_name_lower):
                            # Additional check: ensure conflicting terms are NOT present
                            if not any(exclude_term in local_name_lower 
                                      for exclude_term in exclusion_map.get(pattern_lower, [])):
                                pattern_matches = True
                    
                    if pattern_matches:
                        try:
                            # Remove commas and other formatting
                            clean_value = value_text.replace(',', '').replace('$', '').strip()
                            value = float(clean_value)
                            
                            # Apply scaling factor to convert to actual dollars
                            # Skip scaling for EPS (already per-share)
                            if metric_name != 'EarningsPerShare':
                                value = value * scale_factor
                            
                            # Create a unique key for this element
                            element_key = (name_attr, round(value, 2))
                            
                            # Check if this element was already matched to a different metric
                            if element_key in matched_elements:
                                # Skip - this element was already assigned
                                continue
                            
                            # For balance sheet items, collect all candidates and pick the largest
                            if metric_name in balance_sheet_candidates:
                                balance_sheet_candidates[metric_name].append({
                                    'value': value,
                                    'name': name_attr,
                                    'is_total': 'total' in local_name_lower or 'total' in name_attr_lower
                                })
                                matched_elements.add(element_key)
                                matched_metric = metric_name
                            else:
                                # For other metrics, store if we don't have it yet or if this value is larger
                                if metric_name not in financial_data or abs(value) > abs(financial_data[metric_name]):
                                    financial_data[metric_name] = value
                                    matched_elements.add(element_key)
                                    matched_metric = metric_name
                            break
                        except (ValueError, AttributeError) as e:
                            continue
        
        # Process balance sheet candidates - prefer "Total" items, otherwise pick the largest
        # Also check for duplicate values across different metrics (indicates extraction error)
        seen_values = {}  # Track values we've assigned to prevent duplicates
        for metric_name, candidates in balance_sheet_candidates.items():
            if candidates:
                # Prefer items with "Total" in the name
                total_items = [c for c in candidates if c['is_total']]
                if total_items:
                    # Pick the largest total item
                    best = max(total_items, key=lambda x: abs(x['value']))
                else:
                    # No "Total" items found, pick the largest overall
                    best = max(candidates, key=lambda x: abs(x['value']))
                
                # Check if this value was already assigned to another metric
                value_key = round(best['value'], 2)  # Round to avoid floating point issues
                if value_key in seen_values:
                    other_metric = seen_values[value_key]
                    print(f"Warning: {metric_name} and {other_metric} have identical values ({best['value']:,.0f}). "
                          f"Using value for {metric_name} but this may indicate an extraction issue.")
                    # Still assign it, but log the warning
                
                financial_data[metric_name] = best['value']
                seen_values[value_key] = metric_name
        
        print(f"Extracted {len(financial_data)} financial metrics from Inline XBRL")
        return financial_data
    
    # XML format handling (original code)
    # Discover namespaces from the root element
    namespaces = {}
    if hasattr(root, 'attrib') and root.attrib is not None:
        for key, value in root.attrib.items():
            if key.startswith('xmlns:'):
                prefix = key.split(':')[1]
                namespaces[prefix] = value
            elif key == 'xmlns':
                # Default namespace
                if 'us-gaap' not in namespaces:
                    namespaces['us-gaap'] = value
    
    # Common namespace URIs (fallback if not found in document)
    default_namespaces = {
        'xbrli': 'http://www.xbrl.org/2003/instance',
        'us-gaap': 'http://fasb.org/us-gaap/',
        'dei': 'http://xbrl.sec.gov/dei/',
        'link': 'http://www.xbrl.org/2003/linkbase',
        'xlink': 'http://www.w3.org/1999/xlink'
    }
    
    # Merge discovered namespaces with defaults
    for prefix, uri in default_namespaces.items():
        if prefix not in namespaces:
            namespaces[prefix] = uri
    
    # Common financial metrics to extract (with multiple XPath patterns)
    metrics = {
        'Revenue': [
            './/us-gaap:Revenues',
            './/us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax',
            './/us-gaap:SalesRevenueNet',
            './/Revenues',  # Without namespace prefix
            './/RevenueFromContractWithCustomerExcludingAssessedTax',
        ],
        'NetIncome': [
            './/us-gaap:NetIncomeLoss',
            './/us-gaap:ProfitLoss',
            './/NetIncomeLoss',
            './/NetIncome',
        ],
        'TotalAssets': [
            './/us-gaap:Assets',
            './/Assets',
        ],
        'TotalLiabilities': [
            './/us-gaap:Liabilities',
            './/Liabilities',
        ],
        'TotalEquity': [
            './/us-gaap:Equity',
            './/us-gaap:StockholdersEquity',
            './/Equity',
            './/StockholdersEquity',
        ],
        'OperatingIncome': [
            './/us-gaap:OperatingIncomeLoss',
            './/OperatingIncomeLoss',
            './/OperatingIncome',
        ],
        'EarningsPerShare': [
            './/us-gaap:EarningsPerShareBasic',
            './/us-gaap:EarningsPerShareDiluted',
            './/EarningsPerShareBasic',
        ]
    }
    
    # Extract each metric
    for metric_name, xpath_patterns in metrics.items():
        if metric_name in financial_data:
            continue  # Already found
        
        for pattern in xpath_patterns:
            try:
                # Try with namespaces first
                elements = root.findall(pattern, namespaces)
                
                # If no results, try without namespaces
                if not elements:
                    # Try to find by local name
                    for elem in root.iter():
                        local_name = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
                        if any(local_name in pattern.split(':')[-1] for pattern in xpath_patterns):
                            elements = [elem]
                            break
                
                if elements:
                    # Get the most recent/largest value (for annual reports, usually the last period)
                    best_value = None
                    for element in elements:
                        value_text = element.text
                        if value_text and value_text.strip():
                            try:
                                value = float(value_text.strip())
                                # Prefer larger absolute values (more likely to be annual totals)
                                if best_value is None or abs(value) > abs(best_value):
                                    best_value = value
                            except ValueError:
                                continue
                    
                    if best_value is not None:
                        financial_data[metric_name] = best_value
                        break  # Found this metric, move to next
                        
            except Exception as e:
                # Namespace or element not found, continue
                continue
    
    print(f"Extracted {len(financial_data)} financial metrics")
    return financial_data


def fetch_and_parse_filing(cik_number: str, filing_type: str = "10-K", 
                          filing_url: Optional[str] = None) -> Optional[Dict]:
    """
    Complete workflow: Fetch and parse an SEC filing.
    
    Args:
        cik_number: Company CIK number
        filing_type: Type of filing
        filing_url: Optional direct URL to XBRL file
    
    Returns:
        Dictionary with extracted financial data
    """
    if filing_url:
        # Download the filing
        try:
            print(f"Downloading XBRL file from: {filing_url}")
            session, original_proxies = get_requests_session()
            try:
                response = session.get(filing_url, headers=DEFAULT_HEADERS, timeout=60)
            finally:
                restore_proxy_env(original_proxies)
            
            if response.status_code == 200:
                # Parse directly from bytes (more efficient)
                data = parse_xbrl_file(response.content)
                
                if data:
                    print(f"Successfully extracted {len(data)} metrics")
                    return data
                else:
                    print("No financial data extracted from XBRL file")
                    return None
            else:
                print(f"Failed to download filing: HTTP {response.status_code}")
                return None
                
        except Exception as e:
            print(f"Error downloading filing: {str(e)}")
            import traceback
            traceback.print_exc()
            return None
    
    # Otherwise, use the fetch function to find and download
    return fetch_xbrl_data(cik_number, filing_type)
