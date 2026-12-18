# Formulas and fields:
## Fields:
- `t_observed` - Температура измеренная прибором (тепловизором например)
- `t_sticker` - Температура срабатывания точки на физическом индикаторе. Может быть в самой таблице значение '60-80' градусов, берем минимальное из них 60 или пример значения '> 120' - берем значение 120, в lesiv.inspection_step.t_sticker, обрабатываем regex.
- `measured_current` - Ток нагрузки (измеренный) (I-нагрузки), lesiv.inspection_step.measured_current
- `nominal_current` - Номинальный ток (I-номинальный), lesiv.inspection_step.nominal_current
- `t_similar_unit` - Температура на идентичном узле lesiv.inspection_step.t_similar_unit (например фазе, соседней точкой)
- `t_max` - Максимально допустимая температура для данного типа узла, lesiv.defect_type.t_max 
- `t_excess` - Максимально допустимая температура превышения для данного типа узла, lesiv.defect_type.t_excess
- `is_attention_required` - lesiv.inspection_step.is_attention_required
- `inspection_step_defect_type` - = lesiv.ispection_step.defect_type_id on lesiv.defect_type.id
- `current_margin_ratio` - nominal_current/measured_current, но если measured_current >= nominal_current, то считать noninal_current = measured_current. current_margin_ratio = 1 - коэффициент запаса по току.
- `CABLE_JOINT = ["Каб. нак. (ПВХ)", "Каб. нак. (ПЭ)", "Каб. нак. (Резина)"]` - Кабельные муфты.
## Formulas:
- `delta_t_ambient = t_observed - t_environment` - Температура превышения (Tпревышения), Важно: считается только если t_environment не NULL.
- `delta_t_ambient_indicator = t_sticker - t_environment` - температура превышения, считается когда стикер (t_min из диапазона например 60-80) показывается больше, чем t_observed == 56. 
- `delta_t_reference = t_observed - t_similar_unit` - Температура Т-избыточная.
- `delta_t_with_nominal_current = delta_t_ambient * pow(current_margin_ratio, 2)` - Температура превышения приведенная, расчётное превышение температуры при номинальном токе (Т превышения превиденная при ном. токе). Если одного из токов нету - не считаем.
- `delta_t_reference_with_half_nominal_current = delta_t_reference * pow((0.5*current_margin_ratio), 2)` - Температура избыточная приведенная к полуноминалу. Если одного из токов нету - не считаем.
- `delta_t_reference_max_for_category_lvl = {1: 30, 2: 10}` - значения избыточной максимальной для каждой категории.
---
# Statement for lesiv.equipment_type = 'Щит 0,4 кВ'
---
`GROUP_LABEL_MAPPING_04_PANEL = {1: "Дефекты распределительных устройств 0,4 кВ с превышением значения наибольшей допустимой температуры на 30 и более градусов Цельсия", 2: "Дефекты распределительных устройств 0,4 кВ с превышением значения наибольшей допустимой температуры менее чем на 30 градусов Цельсия", 3: "Дефекты распределительных устройств 0,4 кВ начальной стадии развития"}`
## 1 группа дефектов условия:
- if `lesiv.inspection_step.is_visual_defect is True` - пункт 1.1. Имеется визуальный дефект.
- if `(max(t_observed, t_sticker) - lesiv.defect_type.t_max) >= 30` - пункт 1.2, 1.4
- if `(delta_t_ambient - t_excess) >= 30` - пункт 1.3
- if `((delta_t_reference >= 30) and measured_current < (0.3 * nominal_current)) or (delta_t_ambient >= 30 and measured_current < (0.3 * nominal_current))` - условие второе считается толькое если для расчета max(delta_t_ambient, delta_t_ambient_indicator) - `t_environment` is not None. Пункт 1.5
- if grouped inspection_step для lesiv.inspection за 3 месяца до `inspection.started_at` имеет прирост максимальной температуры (`t_observed` or `t_sticker`) >= 20 градусов. OR высчитаное значение по формуле `delta_t_with_nominal_current` за эти же 3 месяца сделало прирост на >= 20 градусов. (тут надо брать t_min за период, и Т измеренное, если t_environment != NULL, иначе такое не надо считать, и сравнивать с t макимальными вычисленными) Пункт 1.6
- if `lesiv.inspection_step.is_attention_required` is True - имеется отметка (требует внимания) - пункт 1.7
## 2 группа дефектов условия:
- if `max(t_observed, t_sticker) >= t_max` - пункт 2.1
- if `(measured_current >= (0.6 * nominal_current)) and (delta_t_with_nominal_current >= t_excess)` - 2.2.1 Если ток нагрузки (I нагр. >= 0.6 * I номинала) и Т превышения, приведенная к номинальной нагрузке >= допустимой Т превышения.
- if `(measured_current >= (0.3 * nominal_current)) and (delta_t_reference_with_half_nominal_current >= delta_t_reference_max_for_category_lvl.get(1, 30))` - 2.2.2.Если ток нагрузки (I нагр. >= 0.3 * I номинала) и (Т избыт. >= Т избытка допустимая.) избыточная температура, приведенная к полуноминальной нагрузке, равны или превышают установленные наибольшие допустимые значения.

- if `(measured_current < (0.3 * nominal_current)) and (delta_t_reference >= 10 or delta_t_ambient >= 10)` - 2.3 аналогично, мы можем считать и подставлять delta_t_ambient, только если t_environment != Null., иначе только сравнивать delta_t_reference.
## 3я группа дефектов условия:
- всё что заведено как дефект и не вошло в 1ю и 2ю группу.
---
# Statement for lesiv.equipment_type in ['Система возбуждения', 'Ячейка КРУ 6-10 кВ']
---
`GROUP_LABEL_MAPPING_6_35_PANEL = {1: "Дефекты распределительных устройств 6-35 кВ и систем возбуждения генераторов с превышением значения наибольшей допустимой температуры", 2: "Развивающиеся дефекты распределительных устройств 6-35 кВ и систем возбуждения генераторов", 3: "Дефекты распределительных устройств 6-35 кВ и систем возбуждения генераторов начальной стадии развития"}`
## 1 группа дефектов условия:
- if `lesiv.inspection_step.is_visual_defect is True` - пункт 1.1. Имеется визуальный дефект.
- if `max(t_observed, t_sticker) >= lesiv.defect_type.t_max` - пункт 1.2 для 6-35кВ
- if `(measured_current >= (0.6 * nominal_current)) and (delta_t_with_nominal_current >= t_excess)` - пункт 1.3.1
- if `(measured_current >= (0.3 * nominal_current)) and (delta_t_reference_with_half_nominal_current >= delta_t_reference_max_for_category_lvl.get(1, 30))` - пункт 1.3.2
- if `if (measured_current < 0.3 * nominal_current) and ((delta_t_reference >= 10) or (delta_t_ambient >= 10))` - пункт 1.4
- if `if inspection_step_defect_type.short_name in CABLE_JOINT and max(t_observed, t_sticker) >= 70.` - пункт 1.5
- if `if re.search(r"выкл|обмот|тирист|диод|транзистор", lesiv.inspection_step.unit_name, re.IGNORECASE) and delta_t_reference >= 20` - 1.6
- if `inspection_step_defect_type.short_name == "Тепловая аномалия" and re.search(r"изоля|кабель", lesiv.inspection_step.unit_name, re.IGNORECASE) and t_observed >= 10` - 1.7 выявлены тепловые аномалии кабеля или изолятора на 10 С и больше.
- if grouped inspection_step для lesiv.inspection за 3 месяца до `inspection.started_at` имеет прирост максимальной температуры (`t_observed` or `t_sticker`) >= 20 градусов. OR высчитаное значение по формуле `delta_t_with_nominal_current` за эти же 3 месяца сделало прирост на >= 20 градусов. (тут надо брать t_min за период, и Т измеренное, если t_environment != NULL, иначе такое не надо считать, и сравнивать с t макимальными вычисленными). Условие звучит как: если прирост максимального значения температуры узла, измеренного с помощью термоиндикаторов (t_observed or t_sticker), или значения превышения температуры, приведенного к номинальному току нагрузки (delta_t_with_nominal_current) на 20 градусов и более за срок менее 3 месяцев (аналогично с пунктом 1.6 для Шкаф 0.4. Пункт 1.8
- if `lesiv.inspection_step.is_attention_required` is True - имеется отметка (требует внимания) - пункт 1.9 (может имеет смысл сделать в классе общий метод has_attention_required).
## 2 группа дефектов условия:
- if `(delta_t_reference >= 20) or ((max(delta_t_ambient, delta_t_ambient_indicator) - inspection_step_defect_type.t_excess) >= 20)` - пункт 2.1
- if `if re.search(r"выкл|обмот|тирист|диод|транзистор", lesiv.inspection_step.unit_name, re.IGNORECASE) and delta_t_reference >= 10` - пункт 2.2
- if `if inspection_step_defect_type.short_name in CABLE_JOINT and if max(t_observed, t_sticker) >= 60.` - пункт 2.3
- if `inspection_step_defect_type.short_name == "Тепловая аномалия" and re.search(r"изоля|кабель", lesiv.inspection_step.unit_name, re.IGNORECASE) and t_observed >= 5` - 2.4 выявлены тепловые аномалии кабеля или изолятора на 10 С и больше.
## 3я группа дефектов условия:
- всё что заведено как дефект и не вошло в 1ю и 2ю группу.
---
# Statement for lesiv.equipment_type in ['Электродвигатель 0,4 кВ', 'Электродвигатель 6-10 кВ']
`GROUP_LABEL_MAPPING_ENGINE = {1: "Дефекты электродвигателей с высоким риском отказа", 2: "Дефекты электродвигателей с превышением значений наибольшей допустимой температуры", 3: "Дефекты электродвигателей начальной стадии развития"}`
## 1 группа дефектов:
- if `lesiv.inspection_step.is_visual_defect is True` - пункт 1.1. Имеется визуальный дефект.
- if `(inspection_step_defect_type.short_name == "Скольжение" or re.search(r"скольжен", lesiv.inspection_step.unit_name, re.IGNORECASE)) and max(t_observed, t_sticker) >= 80` - пункт 1.2
- if `(inspection_step_defect_type.short_name == "Качение" or re.search(r"качен", lesiv.inspection_step.unit_name, re.IGNORECASE)) and max(t_observed, t_sticker) >= 110` - пункт 1.3
- if `re.search(r"корпус", lesiv.inspection_step.unit_name, re.IGNORECASE) and max(t_observed, t_sticker) >= 110` - пункт 1.4
- if `re.search(r"статор", lesiv.inspection_step.unit_name, re.IGNORECASE) and max(t_observed, t_sticker) >= 95` - пункт 1.5
- if `inspection_step_defect_type.short_name == "Тепловая аномалия" and  t_observed >= 15` - 1.6 выявлены тепловые аномалии поверхности
- if grouped inspection_step для lesiv.inspection за 3 месяца до `inspection.started_at` имеет прирост максимальной температуры (`t_observed` or `t_sticker`) >= 20 градусов. OR высчитаное значение по формуле `delta_t_with_nominal_current` за эти же 3 месяца сделало прирост на >= 20 градусов. (тут надо брать t_min за период, и Т измеренное, если t_environment != NULL, иначе такое не надо считать, и сравнивать с t макимальными вычисленными). Условие звучит как: если прирост максимального значения температуры узла, измеренного с помощью термоиндикаторов (t_observed or t_sticker), или значения превышения температуры, приведенного к номинальному току нагрузки (delta_t_with_nominal_current) на 20 градусов и более за срок менее 3 месяцев - пункт 1.7
- if `lesiv.inspection_step.is_attention_required` is True - имеется отметка (требует внимания) - пункт 1.8

## 2 группа дефектов:
- if `(inspection_step_defect_type.short_name == "Скольжение" or re.search(r"скольжен", lesiv.inspection_step.unit_name, re.IGNORECASE)) and max(t_observed, t_sticker) >= 70` - пункт 2.1
- if `(inspection_step_defect_type.short_name == "Качение" or re.search(r"качен", lesiv.inspection_step.unit_name, re.IGNORECASE)) and max(t_observed, t_sticker) >= 80` - пункт 2.2
- if `re.search(r"корпус", lesiv.inspection_step.unit_name, re.IGNORECASE) and max(t_observed, t_sticker) >= 100` - пункт 2.3
- if `re.search(r"статор", lesiv.inspection_step.unit_name, re.IGNORECASE) and max(t_observed, t_sticker) >= 80` - пункт 2.4
- if `inspection_step_defect_type.short_name == "Тепловая аномалия" and t_observed >= 10` - 2.5 выявлены тепловые аномалии поверхности
## 3 группа дефектов:
- всё что заведено как дефект и не вошло в 1ю и 2ю группу.
---


---
### Tables Referenced

- `lesiv.inspection` — Inspection records
- `lesiv.inspection_step` — Inspection step records (defect data)
- `lesiv.equipment_defect` — Equipment defect records
- `lesiv.equipment_detailed_view` — Equipment detailed view (hierarchy info)
- `lesiv.defect_type` — Defect type definitions
- `lesiv.sticker_type` — Sticker type definitions
- `lesiv.inspector` — Inspector information
- `lesiv.image` — Image records
- `lesiv.inspection_image_link` — Link between images and inspection steps
