"""WeasyPrint-рендерер с категориями дефектов, рассчитанными в Python."""

import logging
from typing import Any, Dict, List

from .defect_category import prepare_report_rows
from .repository import Report
from .weasyprint_renderer import WeasyPrintRenderer

logger = logging.getLogger(__name__)

DATA_QUERY = "data"
HISTORY_QUERY = "history"


class WeasyPrintCategoryRenderer(WeasyPrintRenderer):
    """Как weasyprint, но перед шаблоном строки `data` классифицируются модулем
    defect_category (с историей из `history.sql`), фильтруются и сортируются.
    """

    @property
    def format_name(self) -> str:
        return "weasyprint-category"

    @property
    def supports_preview(self) -> bool:
        return True

    async def render_preview(
        self,
        report: Report,
        parameters: Dict[str, Any],
        query_results: Dict[str, List[Dict[str, Any]]],
    ) -> str | None:
        # Не меняем входной словарь: результаты запросов могут быть закешированы
        prepared = dict(query_results)
        prepared[DATA_QUERY] = prepare_report_rows(
            query_results.get(DATA_QUERY) or [],
            query_results.get(HISTORY_QUERY) or [],
            include_developing=bool(parameters.get("include_developing")),
        )
        logger.info(
            "Classified %d of %d defects for report %s",
            len(prepared[DATA_QUERY]),
            len(query_results.get(DATA_QUERY) or []),
            report.id,
        )
        return self.template_renderer.render(report, parameters, prepared)


# Global WeasyPrintCategoryRenderer instance
weasyprint_category_renderer = WeasyPrintCategoryRenderer()
