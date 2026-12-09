"""Подготовка строк отчёта: категория, расчётные поля, фильтр и сортировка.

Заменяет вычисления, которые старый inspection-rep делал в SQL
(load_factor, load_factor_range, t_observed_excess_*, criticality, фильтр
include_developing, ORDER BY criticality_sort, is_panel).
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping

from .classifier import classify
from .history import HistoryIndex
from .metrics import DefectMetrics

CRITICALITY = {1: "CRITICAL", 2: "EMERGENCY", 3: "DEVELOPING"}

# Порядок групп внутри одной категории (как в старом отчёте: двигатели, затем РУ)
EQUIPMENT_GROUP_ORDER = {"MOTOR": 0, "PANEL_04": 1, "PANEL_6_35": 2, "OTHER": 3}


def enrich_row(row: Mapping[str, Any], history: HistoryIndex) -> Dict[str, Any]:
    """Копия строки с категорией и расчётными величинами."""
    m = DefectMetrics.from_row(row, history.for_row(row))
    result = classify(m)
    enriched = dict(row)
    enriched.update(
        category=result.category,
        criticality=CRITICALITY[result.category],
        equipment_group=result.equipment_group,
        is_panel="MOTOR" if result.equipment_group == "MOTOR" else "PANEL",
        group_label=result.group_label,
        triggered_rules=result.triggered_rules,
        is_thermal_anomaly=m.is_thermal_anomaly,
        t_sticker_value=m.t_sticker,
        max_temp=m.max_temp,
        t_over_max_excess=m.t_over_max,
        load_factor=m.load_factor,
        load_factor_range=m.load_factor_range,
        delta_t_ambient=m.delta_t_ambient,
        delta_t_ambient_indicator=m.delta_t_ambient_indicator,
        delta_t_reference=m.delta_t_reference,
        delta_t_with_nominal_current=m.delta_t_with_nominal_current,
        delta_t_reference_with_half_nominal_current=m.delta_t_reference_with_half_nominal_current,
        growth_max_temp_3m=m.growth_max_temp_3m,
        growth_delta_t_nominal_3m=m.growth_delta_t_nominal_3m,
        history_points_3m=len(m.history),
    )
    return enriched


def _sort_key(row: Mapping[str, Any]):
    return (
        row["category"],
        EQUIPMENT_GROUP_ORDER.get(row["equipment_group"], len(EQUIPMENT_GROUP_ORDER)),
        row.get("full_equipment_name") or "",
        row.get("defect_type_name") or "",
        row.get("unit_name") or "",
    )


def prepare_report_rows(
    data: Iterable[Mapping[str, Any]],
    history: Iterable[Mapping[str, Any]] = (),
    include_developing: bool = False,
) -> List[Dict[str, Any]]:
    """Классифицирует строки data.sql, убирает 3-ю группу (если не просили) и сортирует."""
    index = HistoryIndex(history)
    rows = [enrich_row(row, index) for row in data]
    if not include_developing:
        rows = [row for row in rows if row["category"] != 3]
    return sorted(rows, key=_sort_key)
