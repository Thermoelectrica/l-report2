"""Определение категории (группы) дефекта по методике NEW_REPORT_AND_CATEGORY_LOGIC.md.

Независимо от старых методов (DocxTplRenderer.defect_summary, SQL inspection-rep).
"""

from .base import BaseCategoryChecker, CategoryResult, Rule
from .classifier import classify, get_checker
from .metrics import DefectMetrics, parse_sticker
from .report import enrich_row, prepare_report_rows

__all__ = [
    "BaseCategoryChecker",
    "CategoryResult",
    "DefectMetrics",
    "Rule",
    "classify",
    "enrich_row",
    "get_checker",
    "parse_sticker",
    "prepare_report_rows",
]
