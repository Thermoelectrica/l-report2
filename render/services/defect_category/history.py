"""Предыдущие замеры узла за 3 месяца (для условия «рост на 20 °C за 3 месяца»).

SQL отдаёт сырые шаги осмотра (history.sql), окно и сравнение считаются здесь.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, Iterable, List, Mapping, Tuple

from .metrics import DefectMetrics

HISTORY_MONTHS = 3

_Key = Tuple[Any, str]


def months_before(moment: datetime, months: int = HISTORY_MONTHS) -> datetime:
    """Та же дата N месяцев назад (31 мая -> 28/29 февраля)."""
    month_index = moment.month - 1 - months
    year = moment.year + month_index // 12
    month = month_index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def _key(row: Mapping[str, Any]) -> _Key:
    return (row.get("equipment_id"), (row.get("unit_name") or "").strip().lower())


class HistoryIndex:
    """Шаги осмотра, сгруппированные по узлу: (equipment_id, unit_name)."""

    def __init__(self, rows: Iterable[Mapping[str, Any]]):
        self._by_unit: Dict[_Key, List[Mapping[str, Any]]] = defaultdict(list)
        for row in rows:
            if row.get("equipment_id") is None or row.get("started_at") is None:
                continue
            self._by_unit[_key(row)].append(row)

    def for_row(self, row: Mapping[str, Any]) -> Tuple[DefectMetrics, ...]:
        """Замеры того же узла в окне [started_at - 3 месяца, started_at)."""
        started_at = row.get("started_at")
        if started_at is None:
            return ()
        window_start = months_before(started_at)
        step_id = row.get("inspection_step_id")
        return tuple(
            DefectMetrics.from_row(past)
            for past in self._by_unit.get(_key(row), ())
            if window_start <= past["started_at"] < started_at
            and (step_id is None or past.get("inspection_step_id") != step_id)
        )
