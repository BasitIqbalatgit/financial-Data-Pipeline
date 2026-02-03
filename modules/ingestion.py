"""
Ingestion Module: Extracting Data from SEC Filings

This module handles fetching and parsing XBRL data from SEC filings using the official SEC EDGAR API.
"""

import requests
import xml.etree.ElementTree as ET
import zipfile
import io
import re
import time
from typing import Dict, Optional, List, Tuple
from bs4 import BeautifulSoup
import os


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
