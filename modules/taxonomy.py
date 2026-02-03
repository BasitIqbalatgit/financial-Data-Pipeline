"""
Taxonomy Module: US-GAAP Taxonomy Version Handling

This module handles taxonomy-aware normalization, including deprecated
concepts, renamed tags, and company extension handling across different
US-GAAP taxonomy versions.
"""

from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass
import re
import logging

logger = logging.getLogger(__name__)


# ============================================================================
# Taxonomy Version Mappings
# ============================================================================

# Maps deprecated or renamed concepts across taxonomy versions
# Format: {version: {"deprecated": {old: new}, "renamed": {old: new}}}
TAXONOMY_MAPPINGS = {
    "us-gaap-2019": {
        "deprecated": {
            # Revenue concepts consolidated in 2019
            "SalesRevenueNet": "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueGoodsNet": "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueServicesNet": "RevenueFromContractWithCustomerExcludingAssessedTax",
        },
        "renamed": {}
    },
    "us-gaap-2020": {
        "deprecated": {
            "SalesRevenueNet": "RevenueFromContractWithCustomerExcludingAssessedTax",
        },
        "renamed": {
            # Leasing standard updates
            "CapitalLeaseObligations": "FinanceLeaseLiability",
            "OperatingLeaseRightOfUseAsset": "OperatingLeaseRightOfUseAsset",  # Renamed for clarity
        }
    },
    "us-gaap-2021": {
        "deprecated": {},
        "renamed": {
            # Cloud computing implementation costs
            "CapitalizedComputerSoftwareNet": "CapitalizedContractCostNet",
        }
    },
    "us-gaap-2022": {
        "deprecated": {},
        "renamed": {}
    },
    "us-gaap-2023": {
        "deprecated": {},
        "renamed": {
            # Segment reporting updates
            "SegmentReportingDisclosureTextBlock": "SegmentReportingDisclosureTextBlock",
        }
    },
    "us-gaap-2024": {
        "deprecated": {},
        "renamed": {}
    }
}


# Namespace URI to version mapping
NAMESPACE_VERSION_MAP = {
    "http://fasb.org/us-gaap/2019": "us-gaap-2019",
    "http://fasb.org/us-gaap/2019-01-31": "us-gaap-2019",
    "http://fasb.org/us-gaap/2020": "us-gaap-2020",
    "http://fasb.org/us-gaap/2020-01-31": "us-gaap-2020",
    "http://fasb.org/us-gaap/2021": "us-gaap-2021",
    "http://fasb.org/us-gaap/2021-01-31": "us-gaap-2021",
    "http://fasb.org/us-gaap/2022": "us-gaap-2022",
    "http://fasb.org/us-gaap/2023": "us-gaap-2023",
    "http://fasb.org/us-gaap/2024": "us-gaap-2024",
}


# ============================================================================
# Extension Handling Configuration
# ============================================================================

@dataclass
class ExtensionMapping:
    """Mapping configuration for a company extension."""
    extension_pattern: str  # Regex pattern for extension name
    standard_concept: str   # Standard US-GAAP concept to map to
    confidence_adjustment: float = -0.1  # Confidence score adjustment
    notes: str = ""


# Known company extensions that can be mapped to standard concepts
EXTENSION_MAPPINGS: Dict[str, ExtensionMapping] = {
    # Apple-specific extensions
    "aapl:ProductsRevenue": ExtensionMapping(
        extension_pattern=r"aapl:.*Product.*Revenue",
        standard_concept="Revenue",
        notes="Apple product revenue segment"
    ),
    "aapl:ServicesRevenue": ExtensionMapping(
        extension_pattern=r"aapl:.*Service.*Revenue",
        standard_concept="Revenue",
        notes="Apple services revenue segment"
    ),
    # Microsoft-specific extensions
    "msft:ProductivityAndBusinessProcessesRevenue": ExtensionMapping(
        extension_pattern=r"msft:.*ProductivityAndBusinessProcesses.*Revenue",
        standard_concept="Revenue",
        notes="Microsoft Productivity segment"
    ),
    "msft:IntelligentCloudRevenue": ExtensionMapping(
        extension_pattern=r"msft:.*IntelligentCloud.*Revenue",
        standard_concept="Revenue",
        notes="Microsoft Cloud segment"
    ),
    # Generic patterns
    "segment_revenue": ExtensionMapping(
        extension_pattern=r".*:.*Segment.*Revenue",
        standard_concept="Revenue",
        confidence_adjustment=-0.15,
        notes="Generic segment revenue pattern"
    ),
}


# Extensions that should be excluded from processing
EXCLUDED_EXTENSIONS: List[str] = [
    r".*:.*TextBlock$",           # Narrative disclosures
    r".*:.*Policy$",              # Accounting policies
    r".*:.*Description$",         # Text descriptions
    r".*:.*Domain$",              # Domain members
    r".*:.*Axis$",                # Dimension axes
    r".*:.*Member$",              # Dimension members
    r".*:.*LineItems$",           # Table line items
    r".*:.*Table$",               # Table structures
    r".*:.*Abstract$",            # Abstract groupings
]


# Extensions that should pass through with a flag
PASSTHROUGH_EXTENSIONS: List[str] = [
    r".*:.*Adjustment.*",         # Adjustments
    r".*:.*Reclassification.*",   # Reclassifications
    r".*:.*Correction.*",         # Corrections
]


# ============================================================================
# Taxonomy Helper Functions
# ============================================================================

def extract_taxonomy_version(namespace_uri: str) -> Optional[str]:
    """
    Extract taxonomy version from namespace URI.
    
    Args:
        namespace_uri: Full namespace URI (e.g., "http://fasb.org/us-gaap/2023")
    
    Returns:
        Taxonomy version string (e.g., "us-gaap-2023") or None
    """
    # Direct lookup
    if namespace_uri in NAMESPACE_VERSION_MAP:
        return NAMESPACE_VERSION_MAP[namespace_uri]
    
    # Pattern matching for unknown versions
    match = re.search(r'us-gaap[/-](\d{4})(?:-\d{2}-\d{2})?', namespace_uri, re.IGNORECASE)
    if match:
        year = match.group(1)
        return f"us-gaap-{year}"
    
    return None


def get_taxonomy_version_from_year(year: int) -> str:
    """
    Get the standard taxonomy version for a given year.
    
    Args:
        year: Year (e.g., 2023)
    
    Returns:
        Taxonomy version string
    """
    return f"us-gaap-{year}"


def resolve_deprecated_concept(concept: str, taxonomy_version: str) -> Tuple[str, bool]:
    """
    Resolve a deprecated concept to its current equivalent.
    
    Args:
        concept: XBRL concept name
        taxonomy_version: Taxonomy version
    
    Returns:
        Tuple of (resolved_concept, was_deprecated)
    """
    version_mappings = TAXONOMY_MAPPINGS.get(taxonomy_version, {})
    
    # Check deprecated mappings
    deprecated = version_mappings.get("deprecated", {})
    if concept in deprecated:
        logger.info(f"Resolved deprecated concept: {concept} -> {deprecated[concept]}")
        return deprecated[concept], True
    
    # Check renamed mappings
    renamed = version_mappings.get("renamed", {})
    if concept in renamed:
        logger.info(f"Resolved renamed concept: {concept} -> {renamed[concept]}")
        return renamed[concept], True
    
    return concept, False


def is_excluded_extension(tag_name: str) -> bool:
    """
    Check if an extension tag should be excluded.
    
    Args:
        tag_name: Full tag name including namespace prefix
    
    Returns:
        True if the tag should be excluded
    """
    for pattern in EXCLUDED_EXTENSIONS:
        if re.match(pattern, tag_name, re.IGNORECASE):
            return True
    return False


def is_passthrough_extension(tag_name: str) -> bool:
    """
    Check if an extension should pass through with a flag.
    
    Args:
        tag_name: Full tag name including namespace prefix
    
    Returns:
        True if the tag should pass through
    """
    for pattern in PASSTHROUGH_EXTENSIONS:
        if re.match(pattern, tag_name, re.IGNORECASE):
            return True
    return False


def map_extension_to_standard(tag_name: str) -> Optional[Tuple[str, ExtensionMapping]]:
    """
    Map a company extension to a standard concept if possible.
    
    Args:
        tag_name: Full tag name including namespace prefix
    
    Returns:
        Tuple of (standard_concept, mapping) or None
    """
    for mapping_name, mapping in EXTENSION_MAPPINGS.items():
        if re.match(mapping.extension_pattern, tag_name, re.IGNORECASE):
            return mapping.standard_concept, mapping
    return None


# ============================================================================
# Taxonomy Normalizer Class
# ============================================================================

class TaxonomyNormalizer:
    """
    Normalizes XBRL concepts based on taxonomy version.
    
    Handles deprecated concepts, renamed tags, and company extensions
    while tracking all transformations for lineage.
    """
    
    def __init__(self, taxonomy_version: Optional[str] = None):
        """
        Initialize the normalizer.
        
        Args:
            taxonomy_version: Default taxonomy version to use
        """
        self.taxonomy_version = taxonomy_version or "us-gaap-2024"
        self.transformations: List[str] = []
    
    def normalize_concept(self, concept: str, 
                         namespace_prefix: Optional[str] = None) -> Tuple[str, List[str]]:
        """
        Normalize a single XBRL concept.
        
        Args:
            concept: Concept local name
            namespace_prefix: Optional namespace prefix (e.g., "us-gaap", "aapl")
        
        Returns:
            Tuple of (normalized_concept, list_of_transformations)
        """
        transformations = []
        current_concept = concept
        
        # Build full tag name
        full_tag = f"{namespace_prefix}:{concept}" if namespace_prefix else concept
        
        # Check if it's an excluded extension
        if is_excluded_extension(full_tag):
            transformations.append(f"excluded:{full_tag}")
            return None, transformations
        
        # Check if it's a company extension
        is_extension = namespace_prefix and namespace_prefix.lower() not in ['us-gaap', 'dei', 'srt']
        
        if is_extension:
            # Try to map extension to standard
            mapping_result = map_extension_to_standard(full_tag)
            if mapping_result:
                standard_concept, mapping = mapping_result
                transformations.append(f"extension_mapped:{full_tag}->{standard_concept}")
                transformations.append(f"extension_notes:{mapping.notes}")
                current_concept = standard_concept
            elif is_passthrough_extension(full_tag):
                transformations.append(f"extension_passthrough:{full_tag}")
            else:
                transformations.append(f"extension_unmapped:{full_tag}")
        
        # Resolve deprecated/renamed concepts
        resolved, was_transformed = resolve_deprecated_concept(current_concept, self.taxonomy_version)
        if was_transformed:
            transformations.append(f"taxonomy_resolved:{current_concept}->{resolved}")
            current_concept = resolved
        
        return current_concept, transformations
    
    def get_concept_history(self, concept: str) -> List[Dict[str, Any]]:
        """
        Get the history of a concept across taxonomy versions.
        
        Args:
            concept: Concept name
        
        Returns:
            List of version information dictionaries
        """
        history = []
        
        for version, mappings in sorted(TAXONOMY_MAPPINGS.items()):
            entry = {
                "version": version,
                "status": "active",
                "notes": None
            }
            
            # Check if deprecated in this version
            if concept in mappings.get("deprecated", {}):
                entry["status"] = "deprecated"
                entry["notes"] = f"Replaced by {mappings['deprecated'][concept]}"
            
            # Check if renamed in this version
            if concept in mappings.get("renamed", {}):
                entry["status"] = "renamed"
                entry["notes"] = f"Renamed to {mappings['renamed'][concept]}"
            
            history.append(entry)
        
        return history


# ============================================================================
# Concept Equivalence Classes
# ============================================================================

# Groups of concepts that represent the same underlying metric
CONCEPT_EQUIVALENCE_CLASSES = {
    "Revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "SalesRevenueServicesNet",
        "TotalRevenues",
        "NetRevenues",
    ],
    "NetIncome": [
        "NetIncomeLoss",
        "ProfitLoss",
        "NetIncome",
        "NetIncomeLossAvailableToCommonStockholdersBasic",
    ],
    "TotalAssets": [
        "Assets",
        "AssetsTotal",
        "TotalAssets",
    ],
    "TotalLiabilities": [
        "Liabilities",
        "LiabilitiesTotal",
        "TotalLiabilities",
    ],
    "TotalEquity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "Equity",
        "TotalEquity",
        "TotalStockholdersEquity",
    ],
    "OperatingIncome": [
        "OperatingIncomeLoss",
        "OperatingIncome",
        "IncomeLossFromOperations",
    ],
    "CashAndCashEquivalents": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsAndShortTermInvestments",
        "Cash",
        "CashAndCashEquivalents",
    ],
}


def find_equivalence_class(concept: str) -> Optional[str]:
    """
    Find the equivalence class for a concept.
    
    Args:
        concept: XBRL concept name
    
    Returns:
        Standard metric name or None
    """
    for standard_name, equivalents in CONCEPT_EQUIVALENCE_CLASSES.items():
        if concept in equivalents:
            return standard_name
    return None


def get_all_equivalent_concepts(standard_name: str) -> List[str]:
    """
    Get all equivalent concepts for a standard metric.
    
    Args:
        standard_name: Standard metric name
    
    Returns:
        List of equivalent XBRL concepts
    """
    return CONCEPT_EQUIVALENCE_CLASSES.get(standard_name, [])


# ============================================================================
# Taxonomy Validation
# ============================================================================

def validate_taxonomy_version(version: str) -> bool:
    """
    Check if a taxonomy version is supported.
    
    Args:
        version: Taxonomy version string
    
    Returns:
        True if supported
    """
    return version in TAXONOMY_MAPPINGS


def get_supported_versions() -> List[str]:
    """
    Get list of supported taxonomy versions.
    
    Returns:
        List of version strings
    """
    return list(TAXONOMY_MAPPINGS.keys())


def compare_across_versions(concept: str, source_version: str, 
                           target_version: str) -> Optional[str]:
    """
    Find the equivalent concept across taxonomy versions.
    
    Args:
        concept: Source concept name
        source_version: Source taxonomy version
        target_version: Target taxonomy version
    
    Returns:
        Equivalent concept in target version or None
    """
    # Get intermediate transformations
    current = concept
    
    # Process versions in chronological order
    versions = sorted(TAXONOMY_MAPPINGS.keys())
    start_idx = versions.index(source_version) if source_version in versions else 0
    end_idx = versions.index(target_version) if target_version in versions else len(versions)
    
    for version in versions[start_idx:end_idx + 1]:
        current, _ = resolve_deprecated_concept(current, version)
    
    return current
