"""WeasyPrint generator for PDF output."""

import asyncio
import logging
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List

from weasyprint import HTML

from .docxtpl_renderer import docxtpl_renderer
from .report_renderer import ReportRenderer
from .repository import Report
from .s3_image_service import s3_image_service
from .template_renderer import TemplateRenderer, template_renderer

logger = logging.getLogger(__name__)


def local_image_url(image_id: str) -> str:
    """Фильтр image_url для PDF: уменьшенная копия из resized_images_store
    (её готовит fetch_images, как для docx); если скачать не удалось — S3."""
    path = Path(docxtpl_renderer.resized_images_store) / image_id
    if path.is_file():
        return path.resolve().as_uri()
    logger.warning(f"Resized image not found, using S3 URL: {image_id}")
    return s3_image_service.image_url(image_id)


class WeasyPrintRenderer(ReportRenderer):
    """Generate PDF using WeasyPrint from HTML."""

    def __init__(self, template_renderer: TemplateRenderer = template_renderer):
        self.template_renderer = template_renderer

    @property
    def format_name(self) -> str:
        return "weasyprint"

    @property
    def file_extension(self) -> str:
        return "pdf"

    def prepare_query_results(
        self,
        report: Report,
        parameters: Dict[str, Any],
        query_results: Dict[str, List[Dict[str, Any]]],
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Подготовка данных перед шаблоном (переопределяется в наследниках)."""
        return query_results

    async def render_preview(
        self,
        report: Report,
        parameters: Dict[str, Any],
        query_results: Dict[str, List[Dict[str, Any]]],
    ) -> str | None:
        """HTML-превью для браузера: изображения по ссылкам S3."""
        prepared = self.prepare_query_results(report, parameters, query_results)
        return self.template_renderer.render(report, parameters, prepared)

    @property
    def supports_preview(self) -> bool:
        pass

    async def render(
        self,
        report: Report,
        parameters: Dict[str, Any],
        query_results: Dict[str, List[Dict[str, Any]]],
        base_url: str | None = None,
    ) -> bytes:
        """
        Takes Args and make PDF using WeasyPrint.
        Args:
            report: Report object with template
            parameters: User-provided parameters
            query_results: Query results as DataFrames
            base_url: Base URL for resolving relative paths
        Returns:
            PDF file content as bytes
        """
        prepared = self.prepare_query_results(report, parameters, query_results)

        # Изображения — как в docx: параллельная загрузка из S3, уменьшение (PIL)
        # и кэш в resized_images_store. В шаблон идут локальные уменьшенные файлы.
        # fetch_images берёт изображения из запроса data (поля *image_id*)
        if prepared.get("data"):
            await asyncio.to_thread(
                docxtpl_renderer.create_folder, docxtpl_renderer.resized_images_store
            )
            await docxtpl_renderer.fetch_images(prepared)

        source_content = self.template_renderer.render(
            report, parameters, prepared, image_url=local_image_url
        )

        try:
            logger.info(f"Generating PDF from HTML (source: {report.path})")

            # If base_url not provided, use report.path as base
            if base_url is None:
                # Convert to absolute path first to avoid "relative paths can't be expressed as file URIs" error
                absolute_path = report.path.resolve()
                base_url = absolute_path.as_uri()

            # write_pdf синхронный и долгий (минуты на больших отчётах): в потоке,
            # чтобы не блокировать event loop Reflex и не обрывать вебсокеты.
            pdf_bytes = await asyncio.to_thread(
                self._write_pdf, source_content, base_url
            )

            logger.info(f"PDF generated successfully, size: {len(pdf_bytes)} bytes")
            return pdf_bytes

        except Exception as e:
            logger.error(f"PDF generation failed: {e}")
            raise RuntimeError(f"PDF generation failed: {e}")

    @staticmethod
    def _write_pdf(source_content: str, base_url: str) -> bytes:
        """HTML -> PDF."""
        pdf_file = BytesIO()
        HTML(string=source_content, base_url=base_url).write_pdf(
            pdf_file,
            cache={},  # одна и та же картинка (логотип) загружается один раз
        )
        return pdf_file.getvalue()


# Global WeasyPrint generator instance
weasyprint_renderer = WeasyPrintRenderer()
