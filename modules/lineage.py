"""
Data Lineage Module: Tracking Data Provenance

This module provides data structures and utilities for tracking how each
financial value was derived, including extraction method, taxonomy version,
and normalization logic applied.
"""

from dataclasses import dataclass, field, asdict
from typing import List, Optional, Dict, Any
from enum import Enum
import json


class ExtractionMethod(Enum):
    """Enumeration of supported extraction methods."""
    IXBRL = "ixbrl"           # Inline XBRL (HTML with embedded XBRL)
    XML_INSTANCE = "xml"       # Traditional XBRL XML instance
    TABLE_PARSE = "table"      # HTML table extraction
    CALCULATED = "calculated"  # Derived/calculated value
    MANUAL = "manual"          # Manually entered or corrected


class ConfidenceLevel(Enum):
    """Confidence levels for extracted data."""
    HIGH = 1.0      # Direct XBRL extraction with exact match
    MEDIUM = 0.75   # Pattern-based extraction or minor inference
    LOW = 0.5       # Table extraction or significant inference
    VERY_LOW = 0.25 # Heuristic-based or uncertain extraction


@dataclass
class DataLineage:
    """
    Comprehensive lineage tracking for a single financial data point.
    
    Captures how each value was derived, including extraction method,
    taxonomy version, and all transformations applied.
    """
    # Extraction source information
    extraction_method: str = "ixbrl"
    source_file: Optional[str] = None
    source_tag: Optional[str] = None
    source_context: Optional[str] = None
    
    # Taxonomy information
    taxonomy_version: Optional[str] = None
    taxonomy_namespace: Optional[str] = None
    
    # Value transformation tracking
    scale_applied: int = 0  # Power of 10 (e.g., 6 for millions)
    unit_ref: Optional[str] = None
    original_value: Optional[float] = None
    
    # Normalization tracking
    normalization_steps: List[str] = field(default_factory=list)
    
    # Quality metrics
    confidence_score: float = 1.0
    is_extension: bool = False  # True if using company extension tag
    match_type: Optional[str] = None  # 'exact', 'pattern', 'fuzzy'
    
    # Audit information
    extraction_timestamp: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    
    def add_normalization_step(self, step: str) -> None:
        """Add a normalization step to the lineage."""
        self.normalization_steps.append(step)
    
    def add_warning(self, warning: str) -> None:
        """Add a warning to the lineage."""
        self.warnings.append(warning)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert lineage to dictionary for storage."""
        return asdict(self)
    
    def to_json(self) -> str:
        """Convert lineage to JSON string."""
        return json.dumps(self.to_dict())
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'DataLineage':
        """Create DataLineage from dictionary."""
        return cls(**data)
    
    @classmethod
    def from_json(cls, json_str: str) -> 'DataLineage':
        """Create DataLineage from JSON string."""
        return cls.from_dict(json.loads(json_str))
    
    def get_confidence_level(self) -> ConfidenceLevel:
        """Get the confidence level enum based on score."""
        if self.confidence_score >= 0.9:
            return ConfidenceLevel.HIGH
        elif self.confidence_score >= 0.7:
            return ConfidenceLevel.MEDIUM
        elif self.confidence_score >= 0.4:
            return ConfidenceLevel.LOW
        else:
            return ConfidenceLevel.VERY_LOW


@dataclass
class FilingMetadata:
    """
    Enhanced metadata for SEC filings.
    
    Tracks all relevant information for a filing including
    accession numbers, dates, and amendment relationships.
    """
    accession_number: str
    filing_type: str
    filing_date: str
    period_end_date: str
    
    # Taxonomy information
    taxonomy_version: Optional[str] = None
    taxonomy_namespace: Optional[str] = None
    
    # Fiscal period
    fiscal_year: Optional[int] = None
    fiscal_quarter: Optional[int] = None
    
    # Amendment tracking
    is_amended: bool = False
    amends_accession: Optional[str] = None
    amendment_type: Optional[str] = None  # 'restatement', 'correction', 'supplement'
    
    # Source information
    filing_url: Optional[str] = None
    xbrl_file: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert metadata to dictionary."""
        return asdict(self)


@dataclass
class ExtractionResult:
    """
    Container for extraction results with lineage.
    
    Bundles the extracted value with its complete lineage
    for processing through the pipeline.
    """
    metric_name: str
    value: float
    lineage: DataLineage
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary including lineage."""
        return {
            'metric_name': self.metric_name,
            'value': self.value,
            'lineage': self.lineage.to_dict()
        }


class LineageBuilder:
    """
    Builder class for constructing DataLineage objects.
    
    Provides a fluent interface for building lineage records
    with proper validation.
    """
    
    def __init__(self):
        self._lineage = DataLineage()
    
    def with_extraction_method(self, method: str) -> 'LineageBuilder':
        """Set the extraction method."""
        self._lineage.extraction_method = method
        return self
    
    def with_source(self, file: str, tag: str, context: Optional[str] = None) -> 'LineageBuilder':
        """Set source information."""
        self._lineage.source_file = file
        self._lineage.source_tag = tag
        self._lineage.source_context = context
        return self
    
    def with_taxonomy(self, version: str, namespace: Optional[str] = None) -> 'LineageBuilder':
        """Set taxonomy information."""
        self._lineage.taxonomy_version = version
        self._lineage.taxonomy_namespace = namespace
        return self
    
    def with_scaling(self, scale: int, unit_ref: Optional[str] = None,
                    original_value: Optional[float] = None) -> 'LineageBuilder':
        """Set scaling information."""
        self._lineage.scale_applied = scale
        self._lineage.unit_ref = unit_ref
        self._lineage.original_value = original_value
        return self
    
    def with_confidence(self, score: float, match_type: Optional[str] = None) -> 'LineageBuilder':
        """Set confidence information."""
        self._lineage.confidence_score = score
        self._lineage.match_type = match_type
        return self
    
    def with_normalization(self, steps: List[str]) -> 'LineageBuilder':
        """Set normalization steps."""
        self._lineage.normalization_steps = steps
        return self
    
    def as_extension(self) -> 'LineageBuilder':
        """Mark as company extension."""
        self._lineage.is_extension = True
        return self
    
    def add_warning(self, warning: str) -> 'LineageBuilder':
        """Add a warning."""
        self._lineage.add_warning(warning)
        return self
    
    def build(self) -> DataLineage:
        """Build and return the DataLineage object."""
        return self._lineage


def calculate_confidence_score(extraction_method: str,
                               match_type: str,
                               is_extension: bool = False,
                               has_context_match: bool = True) -> float:
    """
    Calculate confidence score based on extraction factors.
    
    Args:
        extraction_method: Method used for extraction
        match_type: Type of match ('exact', 'pattern', 'fuzzy')
        is_extension: Whether using a company extension tag
        has_context_match: Whether XBRL context was properly matched
    
    Returns:
        Confidence score between 0.0 and 1.0
    """
    # Base score by extraction method
    method_scores = {
        'ixbrl': 0.95,
        'xml': 0.95,
        'table': 0.60,
        'calculated': 0.80,
        'manual': 0.50
    }
    base_score = method_scores.get(extraction_method, 0.70)
    
    # Adjust for match type
    match_adjustments = {
        'exact': 0.0,
        'pattern': -0.10,
        'fuzzy': -0.25
    }
    base_score += match_adjustments.get(match_type, -0.15)
    
    # Penalties
    if is_extension:
        base_score -= 0.10
    
    if not has_context_match:
        base_score -= 0.15
    
    # Clamp to valid range
    return max(0.0, min(1.0, base_score))


def merge_lineage_records(primary: DataLineage, secondary: DataLineage) -> DataLineage:
    """
    Merge two lineage records, preferring primary values.
    
    Useful when combining lineage from multiple extraction attempts
    or when enriching lineage with additional information.
    
    Args:
        primary: Primary lineage record (takes precedence)
        secondary: Secondary lineage record (fills in gaps)
    
    Returns:
        Merged DataLineage object
    """
    merged = DataLineage(
        extraction_method=primary.extraction_method or secondary.extraction_method,
        source_file=primary.source_file or secondary.source_file,
        source_tag=primary.source_tag or secondary.source_tag,
        source_context=primary.source_context or secondary.source_context,
        taxonomy_version=primary.taxonomy_version or secondary.taxonomy_version,
        taxonomy_namespace=primary.taxonomy_namespace or secondary.taxonomy_namespace,
        scale_applied=primary.scale_applied if primary.scale_applied != 0 else secondary.scale_applied,
        unit_ref=primary.unit_ref or secondary.unit_ref,
        original_value=primary.original_value or secondary.original_value,
        normalization_steps=primary.normalization_steps + secondary.normalization_steps,
        confidence_score=min(primary.confidence_score, secondary.confidence_score),
        is_extension=primary.is_extension or secondary.is_extension,
        match_type=primary.match_type or secondary.match_type,
        extraction_timestamp=primary.extraction_timestamp or secondary.extraction_timestamp,
        warnings=primary.warnings + secondary.warnings
    )
    return merged
