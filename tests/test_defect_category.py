"""Тесты модуля defect_category (методика NEW_REPORT_AND_CATEGORY_LOGIC.md)."""

import ast
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from render.services import defect_category
from render.services.defect_category import (
    DefectMetrics,
    classify,
    get_checker,
    parse_sticker,
    prepare_report_rows,
)
from render.services.defect_category.history import months_before

PANEL_04 = "Щит 0,4 кВ"
PANEL_6_35 = "Ячейка КРУ 6-10 кВ"
MOTOR = "Электродвигатель 0,4 кВ"


def row(**overrides):
    base = {
        "equipment_type_name": PANEL_04,
        "unit_name": "Шина",
        "defect_type_short_name": "Контакт",
        "t_observed": None,
        "t_sticker": None,
        "t_environment": None,
        "t_similar_unit": None,
        "t_max": 75,
        "t_excess": 35,
        "measured_current": None,
        "nominal_current": None,
        "is_attention_required": False,
    }
    base.update(overrides)
    return base


def categorize(data, history=()):
    m = DefectMetrics.from_row(data, history)
    result = classify(m)
    return result.category, result.triggered_rules


# ─── Разбор полей и формулы ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "value, expected",
    [("60-80", 60), ("> 120", 120), (">100", 100), ("", None), (None, None), (65, 65)],
)
def test_parse_sticker(value, expected):
    assert parse_sticker(value) == expected


def test_delta_t_ambient_requires_environment():
    assert DefectMetrics.from_row(row(t_observed=80)).delta_t_ambient is None
    assert DefectMetrics.from_row(row(t_observed=80, t_environment=25)).delta_t_ambient == 55


def test_delta_t_ambient_indicator_only_when_sticker_is_higher():
    higher = DefectMetrics.from_row(row(t_observed=56, t_sticker="60-80", t_environment=20))
    lower = DefectMetrics.from_row(row(t_observed=70, t_sticker="60-80", t_environment=20))
    assert higher.delta_t_ambient_indicator == 40
    assert lower.delta_t_ambient_indicator is None


def test_nominal_current_recalculation():
    m = DefectMetrics.from_row(
        row(t_observed=45, t_environment=25, t_similar_unit=35,
            measured_current=50, nominal_current=100)
    )
    assert m.load_factor == 0.5
    assert m.load_factor_range == "MEDIUM"
    assert m.delta_t_with_nominal_current == pytest.approx(20 * 4)
    assert m.delta_t_reference_with_half_nominal_current == pytest.approx(10 * 1)


@pytest.mark.parametrize(
    "currents",
    [
        {},
        {"measured_current": 80},
        {"nominal_current": 100},
        {"measured_current": 0, "nominal_current": 100},
    ],
)
def test_missing_current_disables_recalculation(currents):
    # одного из токов нет — приведённые температуры не считаем, правила с ними не срабатывают
    data = row(t_observed=70, t_environment=25, t_similar_unit=55, t_excess=35, **currents)
    m = DefectMetrics.from_row(data)
    assert m.current_margin_ratio is None
    assert m.delta_t_with_nominal_current is None
    assert m.delta_t_reference_with_half_nominal_current is None
    assert m.is_low_load is False
    assert categorize(data) == (3, [])
    assert categorize({**data, "equipment_type_name": PANEL_6_35}) == (3, [])


def test_over_nominal_current_means_ratio_one():
    overload = DefectMetrics.from_row(
        row(t_observed=45, t_environment=25, measured_current=120, nominal_current=100)
    )
    assert overload.delta_t_with_nominal_current == 20
    assert overload.load_factor_range == "OVERLOAD"


# ─── Щит 0,4 кВ ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "data, expected_category, expected_rule",
    [
        (row(is_visual_defect=True), 1, "1.1"),
        (row(t_observed=105), 1, "1.2"),
        (row(t_sticker="> 105"), 1, "1.2"),
        (row(t_observed=74, t_environment=5, t_excess=35), 1, "1.3"),
        (row(t_observed=60, t_similar_unit=25, measured_current=10, nominal_current=100), 1, "1.5"),
        (row(t_observed=50, is_attention_required=True), 1, "1.7"),
        (row(t_observed=77), 2, "2.1"),
        (row(t_observed=70, t_environment=25, measured_current=100, nominal_current=100), 2, "2.2.1"),
        # приведённое превышение 13 / 0.6^2 = 36.1
        (row(t_observed=38, t_environment=25, measured_current=60, nominal_current=100), 2, "2.2.1"),
        # ниже 0.6 Iном превышение к номинальному току не приводится (было бы 20 / 0.5^2 = 80)
        (row(t_observed=45, t_environment=25, measured_current=50, nominal_current=100), 3, None),
        # приведённая к 0.5 Iном избыточная сравнивается с 30 °C (при 0.5 Iном коэффициент 1)
        (row(t_observed=60, t_similar_unit=30, measured_current=50, nominal_current=100), 2, "2.2.2"),
        (row(t_observed=60, t_similar_unit=31, measured_current=50, nominal_current=100), 3, None),
        # 11 * (0.5 / 0.3)^2 = 30.6
        (row(t_observed=45, t_similar_unit=34, measured_current=30, nominal_current=100), 2, "2.2.2"),
        # ниже 0.3 Iном к половине номинального тока не приводится (было бы 5 * 2.5^2 = 31)
        (row(t_observed=45, t_similar_unit=40, measured_current=20, nominal_current=100), 3, None),
        (row(t_observed=40, t_similar_unit=25, measured_current=10, nominal_current=100), 2, "2.3"),
        (row(t_observed=55, t_environment=25), 3, None),
    ],
)
def test_panel_04(data, expected_category, expected_rule):
    category, triggered = categorize(data)
    assert category == expected_category
    if expected_rule:
        assert expected_rule in triggered


def test_panel_04_low_load_needs_environment_for_delta_t_ambient():
    # без t_environment delta_t_ambient не считается, и 2.3 не срабатывает
    low_load = dict(t_observed=50, measured_current=10, nominal_current=100)
    assert categorize(row(**low_load)) == (3, [])
    category, triggered = categorize(row(**low_load, t_environment=25))
    assert category == 2
    assert "2.3" in triggered


def test_shield_subtype_uses_panel_04_rules():
    assert categorize(row(equipment_type_name="Щит 0,4 кВ ВПУ", t_observed=77))[0] == 2


# ─── Распределительные устройства 6-35 кВ ───────────────────────────────


@pytest.mark.parametrize(
    "data, expected_category, expected_rule",
    [
        (row(t_observed=75), 1, "1.2"),
        (row(t_observed=70, t_environment=25, t_excess=40, measured_current=80, nominal_current=100), 1, "1.3.1"),
        (row(t_observed=90, t_similar_unit=25, t_max=120, measured_current=50, nominal_current=100), 1, "1.3.2"),
        # те же пороги нагрузки 0.6 / 0.3 Iном
        (row(t_observed=45, t_environment=25, measured_current=50, nominal_current=100), 3, None),
        (row(t_observed=45, t_similar_unit=38, measured_current=20, nominal_current=100), 3, None),
        # кабельная муфта определяется по типу дефекта, а не по названию узла
        (row(defect_type_short_name="Каб. нак. (ПВХ)", t_sticker="70-80", t_max=120), 1, "1.5"),
        (row(defect_type_short_name="Каб. нак. (ПЭ)", t_observed=70, t_max=90), 1, "1.5"),
        (row(defect_type_short_name="Каб. нак. (Резина)", t_observed=70, t_max=120), 1, "1.5"),
        (row(unit_name="Кабельный наконечник", t_observed=80, t_max=120), 3, None),
        (row(unit_name="Выключатель", t_observed=50, t_similar_unit=30, t_max=120), 1, "1.6"),
        (row(unit_name="Изолятор", defect_type_short_name="Тепловая аномалия", t_observed=10), 1, "1.7"),
        # 2.1 — для любого узла
        (row(t_observed=50, t_similar_unit=30), 2, "2.1"),
        (row(t_observed=50, t_similar_unit=31), 3, None),
        # превышение сверх t_excess=35: 55 - 35 = 20; 54 - 35 = 19; по ТИН 60 - 35 = 25
        (row(t_observed=65, t_environment=10), 2, "2.1"),
        (row(t_observed=64, t_environment=10), 3, None),
        (row(t_observed=50, t_sticker="70-80", t_environment=10), 2, "2.1"),
        (row(t_observed=65, t_environment=10, t_excess=None), 3, None),
        (row(unit_name="Контакт", t_observed=55, t_environment=25), 3, None),
        (row(unit_name="Тиристор", t_observed=45, t_similar_unit=30, t_max=120), 2, "2.2"),
        (row(defect_type_short_name="Каб. нак. (ПВХ)", t_observed=60, t_max=70), 2, "2.3"),
        (row(defect_type_short_name="Каб. нак. (ПВХ)", t_observed=59, t_max=70), 3, None),
        (row(unit_name="Муфта", t_observed=60, t_max=120), 3, None),
        (row(unit_name="Кабель", defect_type_short_name="Тепловая аномалия", t_observed=5), 2, "2.4"),
        (row(unit_name="Кабель", defect_type_short_name="Тепловая аномалия", t_observed=4), 3, None),
    ],
)
def test_panel_6_35(data, expected_category, expected_rule):
    data = {**data, "equipment_type_name": PANEL_6_35}
    category, triggered = categorize(data)
    assert category == expected_category
    if expected_rule:
        assert expected_rule in triggered


def test_excitation_system_uses_6_35_rules():
    assert categorize(row(equipment_type_name="Система возбуждения", t_observed=75))[0] == 1


def test_thermal_anomaly_value_is_not_an_absolute_temperature():
    # t_observed у аномалии — величина аномалии, а не температура узла
    data = row(equipment_type_name=PANEL_6_35, unit_name="Шина",
               defect_type_short_name="Тепловая аномалия", t_observed=80, t_max=75)
    assert categorize(data) == (3, [])


# ─── Электродвигатели ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "data, expected_category, expected_rule",
    [
        (row(defect_type_short_name="Скольжение", t_observed=80), 1, "1.2"),
        (row(unit_name="Подшипник скольжения", t_observed=80), 1, "1.2"),
        (row(defect_type_short_name="Качение", t_sticker="110-120"), 1, "1.3"),
        (row(unit_name="Корпус", t_observed=110), 1, "1.4"),
        (row(unit_name="Статор", t_observed=95), 1, "1.5"),
        (row(defect_type_short_name="Тепловая аномалия", t_observed=15), 1, "1.6"),
        (row(is_attention_required=True), 1, "1.8"),
        (row(defect_type_short_name="Скольжение", t_observed=70), 2, "2.1"),
        (row(unit_name="Подшипник качения", t_observed=80), 2, "2.2"),
        (row(unit_name="Корпус", t_observed=100), 2, "2.3"),
        (row(unit_name="Статор", t_observed=80), 2, "2.4"),
        (row(defect_type_short_name="Тепловая аномалия", t_observed=10), 2, "2.5"),
        # «Скольжение» без температуры не должно попадать в группу (скобки вокруг «или»)
        (row(defect_type_short_name="Скольжение", t_observed=40), 3, None),
    ],
)
def test_motor(data, expected_category, expected_rule):
    data = {**data, "equipment_type_name": MOTOR}
    category, triggered = categorize(data)
    assert category == expected_category
    if expected_rule:
        assert expected_rule in triggered


def test_unknown_equipment_type_goes_to_group_3():
    category, triggered = categorize(row(equipment_type_name="Трансформатор", t_observed=200))
    assert category == 3
    assert triggered == ["нет методики"]


def test_group_labels_match_methodology():
    """Метки групп в коде дословно совпадают с GROUP_LABEL_MAPPING_* в методике."""
    spec = Path(defect_category.__file__).with_name("NEW_REPORT_AND_CATEGORY_LOGIC.md")
    mappings = dict(
        re.findall(r"`(GROUP_LABEL_MAPPING_\w+) = (\{.*?\})`", spec.read_text(encoding="utf-8"))
    )
    for name, equipment_type in (
        ("GROUP_LABEL_MAPPING_04_PANEL", PANEL_04),
        ("GROUP_LABEL_MAPPING_6_35_PANEL", PANEL_6_35),
        ("GROUP_LABEL_MAPPING_ENGINE", MOTOR),
    ):
        assert get_checker(equipment_type).group_labels == ast.literal_eval(mappings[name])


# ─── Рост за 3 месяца ───────────────────────────────────────────────────


def _at(month, day=1):
    return datetime(2026, month, day, tzinfo=timezone.utc)


def test_months_before():
    assert months_before(_at(5, 31)) == _at(2, 28)
    assert months_before(datetime(2026, 2, 15)) == datetime(2025, 11, 15)


def test_growth_3m_from_history_rows():
    current = row(equipment_id=1, inspection_step_id=10, unit_name="Шина",
                  started_at=_at(6, 1), t_observed=70)
    history = [
        # окно [1 марта, 1 июня): минимум 50 -> рост 20
        row(equipment_id=1, inspection_step_id=7, unit_name="Шина", started_at=_at(3, 1), t_observed=50),
        row(equipment_id=1, inspection_step_id=8, unit_name="Шина", started_at=_at(5, 1), t_observed=60),
        # вне окна, другой узел и сам текущий шаг — не учитываются
        row(equipment_id=1, inspection_step_id=6, unit_name="Шина", started_at=_at(2, 1), t_observed=20),
        row(equipment_id=1, inspection_step_id=9, unit_name="Болт", started_at=_at(5, 1), t_observed=20),
        current,
    ]
    [result] = prepare_report_rows([current], history, include_developing=True)
    assert result["growth_max_temp_3m"] == 20
    assert result["history_points_3m"] == 2
    assert "1.6" in result["triggered_rules"]
    assert result["category"] == 1


def test_growth_3m_by_nominal_current():
    current = row(equipment_id=1, unit_name="Шина", started_at=_at(6, 1),
                  t_observed=60, t_environment=20, measured_current=50, nominal_current=100)
    past = row(equipment_id=1, unit_name="Шина", started_at=_at(5, 1),
               t_observed=60, t_environment=20, measured_current=100, nominal_current=100)
    m = DefectMetrics.from_row(current, [DefectMetrics.from_row(past)])
    assert m.growth_max_temp_3m == 0
    assert m.growth_delta_t_nominal_3m == 160 - 40


# ─── Подготовка строк отчёта ────────────────────────────────────────────


def test_prepare_report_rows_filters_and_sorts():
    data = [
        row(full_equipment_name="Б", t_observed=55, t_environment=25),          # 3
        row(full_equipment_name="В", t_observed=77),                            # 2
        row(full_equipment_name="А", t_observed=110),                           # 1
        row(full_equipment_name="Г", equipment_type_name=MOTOR,
            unit_name="Статор", t_observed=96),                                 # 1, MOTOR
    ]
    rows = prepare_report_rows(data)
    assert [r["full_equipment_name"] for r in rows] == ["Г", "А", "В"]
    assert [r["criticality"] for r in rows] == ["CRITICAL", "CRITICAL", "EMERGENCY"]
    assert rows[0]["is_panel"] == "MOTOR"
    assert len(prepare_report_rows(data, include_developing=True)) == 4


def test_prepare_report_rows_does_not_mutate_input():
    data = [row(t_observed=110)]
    prepare_report_rows(data)
    assert "category" not in data[0]
