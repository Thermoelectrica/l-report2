"""DOCX_TPL generator for DOCX output."""

import asyncio
import copy
from datetime import datetime
import io
import logging
import os
from pathlib import Path
from typing import Any, Dict, List
import locale

from PIL import Image
from docx.shared import Mm
from docxtpl import DocxTemplate, InlineImage
import httpx

from .report_renderer import ReportRenderer
from .repository import Report
from .template_renderer import template_renderer
from .s3_image_service import s3_image_service

logger = logging.getLogger(__name__)
locale.setlocale(
    category=locale.LC_ALL,
    locale="ru_RU.UTF-8"
)


class DocxTplRenderer(ReportRenderer):
    """Generate DOCX using DOCX_TPL from raw data."""

    def __init__(self):
        self.logoname = "thermoelectrica_logo.png"
        self.file_docx = "album_template_new.docx"
        self.resized_images_store = Path("./resized_images_store")
        self.blank_image = "blank_image"
        self.prefix_name = {0: "visual", 1: "thermal"}
        self.DEBUG = False  # выводим отладочную информацию
        
    @property
    def format_name(self) -> str:
        return "docxtpl"

    @property
    def file_extension(self) -> str:
        return "docx"

    def duplicate_finder(self) -> None:
        """Находит дубликаты по `unit_name` + `full_equipment_name`.
        Сортирует по `started_at` (по убыванию), помечает самый ранний
        дефект `skip_case=True` и копирует его данные в `history_{name}`
        самого позднего. Делает проверку на наличие ключей с префиксом 
        `history_`
        """
        if not self.query_results['data']:
            return
        if not any(k.startswith("history_") for k in self.query_results['data'][0]):
            return
        unit_matches = []
        for idx1, item in enumerate(self.query_results['data']):
            bucket = {idx1}
            for idx2, elem in enumerate(self.query_results['data'][(idx1 + 1):]):
                if (
                    item["unit_name"] == elem["unit_name"] and
                    item["full_equipment_name"] == elem["full_equipment_name"] 
                ):
                    bucket.add(idx2 + idx1 + 1)
            if len(bucket) > 1:
                unit_matches.append(list(bucket))

        if unit_matches:
            for units in unit_matches:
                # Сортируем индексы по дате
                units.sort(
                    key=lambda i: self.query_results["data"][i]["started_at"],
                    reverse=True
                )
                # Ранний дефект помечаем для пропуска
                self.query_results["data"][units[-1]]["skip_case"] = True
                # Переписываем данные раннего дефекта в историю позднего дефекта
                for name in [
                    "unit_name", 
                    "detected_at", 
                    "t_sticker", 
                    "t_observed", 
                    "t_environment", 
                    "t_excess"
                ]:
                    self.query_results["data"][units[0]][f"history_{name}"] = [
                        self.query_results["data"][units[-1]][name],
                    ]
    
    def defect_summary(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """Классифицирует дефект по группе опасности и присваивает вес.
        На основе температурных аномалий и типа оборудования
        (MOTOR/PANEL) определяет group_label, output_text и defect_weight.
        Определяет группу дефектов на основе методики 2.
        Методика 1 реализована в шаблоне. Текущий рачет
        по методике 2 сильно дополнен и расширён методикой 1
        """
        group_label, output_text = "", ""
        t_max = row.get("t_max") or 0
        t_sticker_min = row.get("t_sticker_min") or 0
        if t_sticker_min == 0:
            t_sticker_min = template_renderer.t_sticker_parser(row["t_sticker"]) or t_max
        t_observed = row.get("t_observed") or 0
        t_sticker = row.get("t_sticker_min") or 0
        t_observed_max  = row.get("t_observed") or t_max
        excess_sticker = t_sticker_min - t_max
        excess_thermal = t_observed_max - t_max
        t_similar_unit = row.get("t_similar_unit") or 0
        t_anomaly = (t_observed_max - t_similar_unit) if t_similar_unit else 0
        max_excess = max(excess_sticker, excess_thermal)
        if row["is_panel"] == "MOTOR":
            max_temp = max(t_sticker, t_observed)
            group_label = "Начальная стадия развития дефекта."
            output_text = "Развитие дефекта."
            defect_weight = 6
            if (
                row["defect_type_short_name"] == "Качение" and max_temp >= 110 or
                row["defect_type_short_name"] == "Скольжение" and max_temp >= 80 or
                row["defect_type_short_name"] in [
                    "Ток.вед часть (Изол Y)", 
                    "Ток.вед часть",
                    "Ток.вед часть (Изол E)",
                    "БКС (Al)", # дополнение, нет в текущей методике
                    "БКС (Cu)"  #
                ] and max_temp >= 110 or
                row["defect_type_short_name"] == "Каб. нак. (ПВХ)" and max_temp >= 95 or
                row["is_test_ready"] and t_anomaly >= 15 or
                row.get("is_attention_required") is True  # требует внимания -> высокий риск
            ):
                group_label = "Дефекты электродвигателей с высоким риском отказа."
                output_text = (
                    "Превышение установленного абсолютного значения "
                    "наибольшей допустимой температуры. Высокий "
                    "риск отказа электродвигателя."
                )
                defect_weight = 4
            elif (
                row["defect_type_short_name"] == "Качение" and 80 <= max_temp < 110 or
                row["defect_type_short_name"] == "Скольжение" and 70 <= max_temp < 80 or
                row["defect_type_short_name"] in [
                    "Ток.вед часть (Изол Y)", 
                    "Ток.вед часть",
                    "Ток.вед часть (Изол E)",
                    "БКС (Al)",  # дополнение, нет в текущей методике
                    "БКС (Cu)"   # 
                ] and 100 <= max_temp < 110 or
                row["defect_type_short_name"] == "Каб. нак. (ПВХ)" and 80 <= max_temp < 95 or
                0 < t_anomaly < 15
            ):
                if self.DEBUG:
                    print(
                        f"EQIPMENT TYPE NAME: {row.get('equipment_type_name')}",
                        f" FULL EQIPMENT NAME: {row.get('full_equipment_name')}",
                        f" DEBUG5_1: {row.get('defect_type_short_name') == 'Качение' and 80 <= max_temp < 110}"
                        f" DEBUG5_2: {row.get('defect_type_short_name') == 'Скольжение' and 70 <= max_temp < 80}"
                        f" DEBUG5_3: {row.get('defect_type_short_name') in ['Ток.вед часть (Изол Y)', 'Ток.вед часть','Ток.вед часть (Изол E)',] and 100 <= max_temp < 110}"
                        f" DEBUG5_4: {row.get('defect_type_short_name') == 'Каб. нак. (ПВХ)' and 80 <= max_temp < 95}"
                        f" DEBUG5_5: {0 < t_anomaly < 15}"
                    )
                group_label = (
                    "Дефекты электродвигателей с превышением наибольшей "
                    "допустимой температуры."
                )
                output_text = (
                    "Превышение установленного абсолютного значения "
                    "наибольшей допустимой температуры."
                )
                defect_weight = 5
        
        if row["is_panel"] == "PANEL":
            group_label = "Начальная стадия развития дефекта."
            defect_weight = 3
            #t_sticker = row.get("t_sticker_min") or 0
            #t_observed = row.get("t_observed") or 0
            t_environment = row.get("t_environment") or 0
            delta_t = t_observed - t_environment
            delta_t_a = t_observed - t_max
            delta_t_b = t_sticker - t_max
            nominal = row.get("nominal_current", 1) or 1
            measured = row.get("measured_current", 1) or 1
            nominal = measured if (measured > nominal or measured == 1) else nominal
            '''
            1) Если Iраб > Iном., то считать, что Iном = Iраб;
            2) если неизвестны Iном или Iраб или оба тока, то считать, что Iном = Iраб;
            '''
            excess_temp_to_current = float(delta_t) * (nominal / measured) ** 2
            excess_temp_to_half_current = (
                float(t_observed - t_similar_unit) * (0.5 * nominal / measured) ** 2
            )
            t_excess = row.get("t_excess", 0) or 0
            is_test_ready = row.get("is_test_ready", True)
            current06_cond = (nominal * 0.6 <= measured < nominal) and is_test_ready
            current03_cond = (nominal * 0.3 <= measured < nominal * 0.6) and is_test_ready
            current00_cond = (0 <= measured < nominal * 0.3) and is_test_ready
            # условие из шаблона (методика 1)
            is_condition_zero = (
                (t_observed != 0 and t_max and t_sticker) or 
                (t_observed != 0 and t_max and not t_sticker and is_test_ready is True)
            )
            # условие из шаблона (методика 1)
            is_condition_one = (
                (t_sticker != 0 and 
                ((delta_t_a >= 0 and delta_t_b >= 0) or 
                 (delta_t_a >= 0 and delta_t_b < 0) or 
                 (delta_t_a < 0 and delta_t_b >= 0))) or 
                 (t_sticker == 0 and 
                 (delta_t_a >= 0 or delta_t_b >= 0))
            )
            if (
                row["equipment_type_name"] != "Ячейка КРУ 6-10 кВ" and max_excess >= 30 or
                row["equipment_type_name"] == "Ячейка КРУ 6-10 кВ" and max_excess >= 80 or
                row["is_attention_required"] is True or
                (delta_t + 40 - t_max) > 150 or
                # п.1_2 шаблона: тепловизор превышает норму, а ТИН нет.
                # Применяется только при наличии ТИН: без наклейки t_sticker = 0,
                # delta_t_b всегда < 0 и любое превышение по тепловизору давало бы 1-ю группу
                t_sticker != 0 and is_condition_zero and is_condition_one and (delta_t_a >= 0 and delta_t_b < 0) or
                current06_cond and (excess_temp_to_current + 40 - t_max) > 150 or
                current03_cond and (excess_temp_to_half_current - 30) > 200 or
                current00_cond and not is_condition_one and delta_t >= 30 or  # п.3_2 шаблона
                is_condition_one and (delta_t_a >= 100 or delta_t_b >= 100)   # п.1_3_1 шаблона
            ):
                if self.DEBUG:
                    print(
                        f"EQIPMENT TYPE NAME: {row.get('equipment_type_name')}",
                        f" FULL EQIPMENT NAME: {row.get('full_equipment_name')}",
                        f" DEBUG1_1: {row.get('equipment_type_name') != 'Ячейка КРУ 6-10 кВ' and max_excess >= 30}"
                        f" DEBUG1_2: {row.get('equipment_type_name') == 'Ячейка КРУ 6-10 кВ' and max_excess >= 80}"
                        f" DEBUG1_3: {row.get('is_attention_required') is True}"
                        f" DEBUG1_4: {(delta_t + 40 - t_max) > 150}"
                        f" DEBUG1_5: {t_sticker != 0 and is_condition_zero and is_condition_one and (delta_t_a >= 0 and delta_t_b < 0)}"
                        f" DEBUG1_6: {current06_cond and (excess_temp_to_current + 40 - t_max) > 150}"
                        f" DEBUG1_7: {current03_cond and (excess_temp_to_half_current - 30) > 200}"
                        f" DEBUG1_8: {current00_cond and not is_condition_one and delta_t >= 30}"
                        f" DEBUG1_9: {is_condition_one and (delta_t_a >= 100 or delta_t_b >= 100)}"
                    )
                group_label = (
                    "Дефекты распределительных устройств с превышением "
                    "наибольшей допустимой температуры и требующие повышенного внимания."
                )
                defect_weight = 1
            elif (
                row["equipment_type_name"] != "Ячейка КРУ 6-10 кВ" and 0 < max_excess < 30 or
                row["equipment_type_name"] == "Ячейка КРУ 6-10 кВ" and 70 <= max_excess < 80 or
                is_test_ready and t_excess != 0 and delta_t >= t_excess or
                current06_cond and t_excess != 0 and (excess_temp_to_current >= t_excess) or
                current03_cond and t_excess != 0 and (excess_temp_to_half_current >= t_excess) or
                current03_cond and ((excess_temp_to_half_current - 30) >= 0) or
                current00_cond and delta_t >= 10 or
                is_test_ready is False and (t_sticker_min - t_max >= 0) or
                delta_t_a < 0 and delta_t_b >= 0
            ):
                if self.DEBUG:
                    print(
                        f"EQIPMENT TYPE NAME: {row.get('equipment_type_name')}",
                        f" FULL EQIPMENT NAME: {row.get('full_equipment_name')}",
                        f" DEBUG2_1: {row.get('equipment_type_name') != 'Ячейка КРУ 6-10 кВ' and 0 < max_excess < 30}"
                        f" DEBUG2_2: {row.get('equipment_type_name') == 'Ячейка КРУ 6-10 кВ' and 70 <= max_excess < 80}"
                        f" DEBUG2_3: {is_test_ready and t_excess != 0 and delta_t >= t_excess}"
                        f" DEBUG2_4: {current06_cond and t_excess != 0 and (excess_temp_to_current >= t_excess)}"
                        f" DEBUG2_5: {current03_cond and t_excess != 0 and (excess_temp_to_half_current >= t_excess)}"
                        f" DEBUG2_6: {current03_cond and ((excess_temp_to_half_current - 30) >= 0)}"
                        f" DEBUG2_7: {current00_cond and delta_t >= 10}"
                        f" DEBUG2_8: {is_test_ready is False and (t_sticker_min - t_max >= 0)}"
                        f" DEBUG2_9: {delta_t_a < 0 and delta_t_b >= 0}"
                    )
                group_label = (
                    "Дефекты распределительных устройств с превышением "
                    "наибольшей допустимой температуры."
                )
                defect_weight = 2
        row["group_label"] = group_label
        row["output_text"] = output_text
        row["defect_weight"] = defect_weight
        return row
    
    def create_blank_image(self, folder) -> Image:
        """Создать два пустых изображения в новой папке """
        # размер картинок в пикселях и код белого цвета
        for idx, size in enumerate([(511, 680), (511, 380)]):
            image = Image.new("RGB", size, (255, 255, 255))
            image.save(f"{folder}/{self.blank_image}_{self.prefix_name[idx]}.jpg")
            logger.info(f"Created blank image: {folder}/{self.blank_image}_{self.prefix_name[idx]}.jpg")
    
    def create_folder(self, folder: Path) -> None:
        """Создать папку для фотографий """
        if os.path.exists(folder):
            return
        folder.mkdir(parents=True, exist_ok=True)
        logger.info(f"Created/verified directory for images: {folder.resolve()}")
        self.create_blank_image(folder.resolve())

    async def render_preview(
        self,
        report: Report,
        parameters: Dict[str, Any],
        query_results: Dict[str, List[Dict[str, Any]]],
    ) -> str | None:
        """Отрендерить HTML-превью."""
        return template_renderer.render(report, parameters, query_results)

    @property
    def supports_preview(self) -> bool:
        return False

    def _cleanup_file(self, file_name: str) -> None:
        """Безопасно удаляет файл."""
        if os.path.exists(file_name):
            try:
                os.remove(file_name)
                logger.info(f"Cleaned up partial/corrupted file: {file_name}")
            except OSError as e:
                logger.warning(f"Failed to remove file {file_name}: {e}")
    
    async def fetch_async_data(self, client, item) -> str | bool:
        file_name = str(Path(self.resized_images_store) / item["name"])
        # Если файл уже есть — пропускаем загрузку
        if os.path.isfile(file_name):
            return False

        try:
            async with client.stream(
                "GET",
                item["url"],
                timeout=httpx.Timeout(30.0, connect=10.0, read=20.0),
                follow_redirects=True
            ) as response:
                response.raise_for_status()

                # Записываем в файл
                with open(file_name, "wb") as file:
                    async for chunk in response.aiter_bytes(chunk_size=8192):
                        file.write(chunk)

                # Изменяем размер изображения
                with Image.open(file_name) as img:
                    width, height = img.size
                    exif_data = img.getexif()  # Извлекаем EXIF

                    # условие для камер тепловизоров 
                    # модели FLIR E6xt Wifi (320 x 240) и FLIR E95 (640 x 480)
                    # указываем ширину и высоту, возможно камеру повернули на 90 град.
                    if height in [240, 320, 480, 640]:
                        new_width = 511 # это пиксели для 67мм (72x72 dpi)
                        new_height = int(height * (new_width / width))
                        img = img.resize((new_width, new_height), Image.BICUBIC)
                        exif_data[270] = "thermal"  # Тег 270 соответствует ImageDescription
                        img.save(file_name, exif=exif_data.tobytes())
                        return True
                    
                    if width > height: # поворот на 90 градусов
                        img = img.rotate(-90, expand=True)
                        width, height = img.size
                    new_height = 680 # это пиксели для 90мм (72x72 dpi)
                    new_width = 511
                    img = img.resize((new_width, new_height), Image.BICUBIC)
                    if (len(exif_data) > 0):     
                        exif_data = img.getexif()
                        exif_data.clear()
                    exif_data[270] = "visual"  # Тег 270 соответствует ImageDescription
                    img.save(file_name, exif=exif_data.tobytes())
                return True
                
        except httpx.TimeoutException:
            logger.error(f"Timeout downloading {item['url']}")
            # Удаляем недокачанный файл, чтобы не кэшировался
            self._cleanup_file(file_name)
            return f"Error: Timeout for {item['name']}"
        except httpx.HTTPStatusError as e:
            logger.error(f"HTTP error {e.response.status_code} for {item['url']}")
            self._cleanup_file(file_name)
            return f"Error: HTTP {e.response.status_code} for {item['name']}"
        except Exception as exc:
            logger.exception(f"Failed to download {item['url']}")
            # Удаляем битый файл, чтобы не кэшировался
            self._cleanup_file(file_name)
            return f"Error: {type(exc).__name__}: {exc}"

    async def fetch_images(self, query_results: Dict[str, List[Dict[str, Any]]]) -> None:
        urls_collection = []
        for row in query_results["data"]:
            image_keys = [ key for key in row.keys() if "image_id" in key ]
            for image in image_keys:
                image_obj = row.get(image)
                if image_obj:
                    if isinstance(image_obj, list):
                        for img in image_obj:
                            url = s3_image_service.image_url(img)
                            urls_collection.append({"name": img, "url": url})
                    else:
                        url = s3_image_service.image_url(image_obj)
                        urls_collection.append({"name": image_obj, "url": url})

        if not urls_collection:
            return
        
        async with httpx.AsyncClient() as client:
            tasks = [self.fetch_async_data(client, item) for item in urls_collection]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            # Подсчёт статистики
            downloaded = sum(1 for r in results if r is True)
            cached = sum(1 for r in results if r is False)
            errors = [r for r in results if isinstance(r, BaseException)]

            logger.info(
                f"Images downloaded: {downloaded}, from cache: {cached}, errors: {len(errors)}"
            )

            if errors:
                error_msg = "Failed to download images:\n" + "\n".join(str(e) for e in errors)
                logger.error(error_msg)

    def _find_image_exif(self, image_name: str) -> str:
        """Извлекает значение EXIF-тега 270 (ImageDescription) из изображения."""
        file_path = str(Path(self.resized_images_store)/image_name)
        if os.path.isfile(file_path):
            try:
                with Image.open(file_path) as img:
                    exif_data = img.getexif()
                    return exif_data.get(270, "")   
            except Exception as e:
                logger.warning(f"Failed to read EXIF for {file_path}: {e}")
        return ""
        
    def render_docx(self, report: Report, params: Dict[str, Any]) -> bytes:
        # Проверяем наличие файла DOCX
        docx_file = Path(f"{report.path}/{self.file_docx}")
        if not docx_file.exists():
            raise ValueError(f"Missing {self.file_docx} in {report.path}")
        
        try:
            doc = DocxTemplate(docx_file)
            logo_image = InlineImage(doc, image_descriptor=f"{report.path}/{self.logoname}", width=Mm(40))

            jinja_env = template_renderer._create_environment(report)

            # Ищем дубликаты в рамках интервала запроса
            self.duplicate_finder()

            # Расчитываем текстовый вывод по группам дефектов
            # и делаем другую предобработку
            data_with_summary = []
            for row in self.query_results["data"]:
                # пропускаем дефекты помеченные для пропуска
                if row.get("skip_case"):
                    continue
                result = self.defect_summary(row)

                # хардкод, TODO подумать как исправить
                if (
                    self.format_name != "pdf-protocol" and
                    not params.get("include_developing") and 
                    result["defect_weight"] in [3, 6]
                ):
                    continue  # пропускаем развивающиеся дефекты 
                              # если это не экспресс-отчет
                if (
                    self.format_name == "pdf-protocol" and 
                    result["defect_weight"] in [3, 6]
                ):
                    continue  # пропускаем развивающиеся дефекты 
                              # и N группу для экспресс-отчета
                data_with_summary.append(result)

            if not data_with_summary:
                raise ValueError(f"По {params['plant_name']} нет дефектов для показа")
            
            # Сортируем список по весу дефекта
            self.query_results["data"] = sorted(data_with_summary, key=lambda x: x["defect_weight"])

            if self.DEBUG:
                print(f"DATA: {self.query_results['data']}")
            
            # Создаем объекты InlineImage 
            for row in self.query_results["data"]:
                pictures = []
                image_keys = [ key for key in row.keys() if "image_id" in key ]
                for idx, image_key in enumerate(image_keys):
                    image_obj = row.get(image_key)
                    image_descriptor=f"{self.resized_images_store}/{self.blank_image}_{self.prefix_name[idx]}.jpg"
                    if isinstance(image_obj, list):
                        for img in image_obj:
                            exif_data = self._find_image_exif(img)
                            if exif_data == self.prefix_name[idx]:
                                image_descriptor=f"{self.resized_images_store}/{img}"
                                break
                            
                    elif isinstance(image_obj, str):
                        exif_data = self._find_image_exif(image_obj)
                        if exif_data == self.prefix_name[idx]:
                            image_descriptor=f"{self.resized_images_store}/{image_obj}"

                    picture = InlineImage(
                        doc,
                        image_descriptor=image_descriptor,
                        width=Mm(67),
                    )
                    pictures.append(picture)

                row["pictures"] = pictures

            context = {
                "params": params,
                "logo_image": logo_image,
                "queries": self.query_results,
                "globals": {
                        "template_name": report.id,
                        "report_name": report.metadata.name,
                        "generated_at": datetime.utcnow().isoformat(),
                        "version": report.metadata.version,
                },
                "debug": self.DEBUG, # выводим отладочную информацию
            }
            
            doc.render(context, jinja_env)
            file_stream = io.BytesIO()
            doc.save(file_stream)
            file_stream.seek(0)
        except ValueError:
            raise
        except Exception as exc:
            logger.error(f"DOCX rendering failed: {exc}")
            raise RuntimeError(f"DOCX rendering failed: {exc}")
        return file_stream.getvalue()

    async def render(
        self,
        report: Report,
        parameters: Dict[str, Any],
        query_results: Dict[str, List[Dict[str, Any]]],
        base_url: str | None = None,
    ) -> bytes:
        """
        Takes Args and make DOCX using DOCX_TPL.
        Args:
            report: Report object with template
            parameters: User-provided parameters
            query_results: Query results as DataFrames
            base_url: Base URL for resolving relative paths
        Returns:
            DOCX file content
        """
        # Рендерер — общий синглтон (renderer_registry), а данные рендера хранятся
        # в атрибутах (query_results и др.). Параллельные рендеры (фоновые задачи
        # Reflex) перезаписывали бы данные друг друга между await-ами, поэтому
        # каждый вызов работает со своей копией объекта.
        worker = copy.copy(self)
        worker.query_results = query_results

        if not worker.query_results.get("data"):
            raise ValueError(f"По {parameters['plant_name']} нет данных для формирования документа")

        try:
            logger.info(f"Generating DOCX from raw data (source: {report.path})")

            # If base_url not provided, use report.path as base
            if base_url is None:
                # Convert to absolute path first to avoid "relative paths can't be expressed as file URIs" error
                absolute_path = report.path.resolve()
                base_url = absolute_path.as_uri()

            # создаем папку с resized images если ее нет
            await asyncio.to_thread(worker.create_folder, worker.resized_images_store)

            # скачиваем изображения
            await worker.fetch_images(query_results)

            # рендерим DOCX
            docx_bytes = await asyncio.to_thread(worker.render_docx, report, parameters)
            logger.info(f"PDF generated successfully, size: {len(docx_bytes)} bytes")
            return docx_bytes

        except Exception as e:
            logger.error(f"DOCX generation failed: {e}")
            raise RuntimeError(f"DOCX generation failed: {e}")

# Global DocxTplRenderer instance
docxtpl_renderer = DocxTplRenderer()
