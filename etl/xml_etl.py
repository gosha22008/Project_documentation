# -*- coding: utf-8 -*-
"""xml_etl.py — Извлечение ТЭП и метаданных из XML ЭПД (формат Минстроя РФ).

Вход: .xml файла проектной документации, выгруженной из РНС/ЭПД:
  * Conclusion        (заключение экспертизы, схема conclusion-01-0X)
  * ExplanatoryNote   (Раздел 1 — пояснительная записка, explanatorynote-01-0X)
  * Document          (техническое задание, DesignAssignment / TypeCode 05.03)
  * stylesheet/XAdES  (подписанный файл *_signature.xml — внутри xmlBody тот
                      же документ; помечается signature_file=True)

Выход: dict из секций:
  object, parties, used_norms, referenced_documents, tec, tec_raw,
  cadastral_numbers, land, climate, finance, requirements, signers,
  document_info, warnings.

Требования к кодированию:
  * Только stdlib (xml.etree) + логирование.
  * Итоговое поле field_code ВСЕГДА из каталога tec_field_catalog (93 кода),
    иначе None — запись уходит в other_indicators с needs_review=True.
  * Маппинг field_name → field_code детерминирован: сначала точное совпадение
    с полевым названием из каталога, затем правило-ключевые слова, затем
    other_indicators. Каждому результату даётся confidence и needs_review
    (инвариант: нестабильность извлекаемого текста помечаем, не угадываем).
"""

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

logger = logging.getLogger(__name__)

EXTRACTION_METHOD = "xml_parser"

# ---------------------------------------------------------------------------
# Каталог полей ТЭП (field_code, field_name, unit, field_group) — выгрузка из
# public.tec_field_catalog (93 кода, seed 01_schema.sql). Используется только
# для контрольного набора кодов и точного совпадения по названию.
# ---------------------------------------------------------------------------
FIELD_CATALOG: List[Tuple[str, str, str, str]] = [
    ("build_area", "Площадь застройки", "м2", "basic"),
    ("building_height", "Высота здания", "м", "basic"),
    ("buildings_count", "Количество зданий/сооружений", "шт.", "basic"),
    ("builtin_attached_area", "Площадь встроенно-пристроенных помещений", "м2", "basic"),
    ("cadastral_engineer_snils", "СНИЛС кадастрового инженера", "", "basic"),
    ("cadastral_number", "Кадастровый номер", "", "basic"),
    ("construction_volume_aboveground", "Строительный объём надземной части", "м3", "basic"),
    ("construction_volume_total", "Строительный объём всего", "м3", "basic"),
    ("floor_materials", "Материалы перекрытий", "", "basic"),
    ("floors_count", "Количество этажей", "эт.", "basic"),
    ("floors_underground_count", "Количество подземных этажей", "эт.", "basic"),
    ("foundation_materials", "Материалы фундаментов", "", "basic"),
    ("ito_systems", "Сети и системы ИТО (лифты, эскалаторы, подъёмники)", "", "basic"),
    ("nonresidential_area", "Площадь нежилых помещений", "м2", "basic"),
    ("nonresidential_premises_count", "Количество нежилых помещений", "шт.", "basic"),
    ("object_kind", "Вид объекта", "", "basic"),
    ("object_purpose", "Назначение объекта", "", "basic"),
    ("other_indicators", "Иные показатели", "", "basic"),
    ("roof_materials", "Материалы кровли", "", "basic"),
    ("tech_plan_date", "Дата подготовки техплана", "", "basic"),
    ("total_area", "Общая площадь", "м2", "basic"),
    ("wall_materials", "Материалы стен", "", "basic"),
    ("energy_class", "Класс энергоэффективности", "", "energy"),
    ("insulation_materials", "Материалы утепления наружных ограждающих конструкций", "", "energy"),
    ("light_openings_filling", "Заполнение световых проёмов", "", "energy"),
    ("specific_heat_consumption", "Удельный расход тепловой энергии на 1 кв. м", "кВт*ч/м2", "energy"),
    ("construction_duration_months", "Продолжительность строительства", "мес.", "expertise"),
    ("estimated_cost_equipment", "Сметная стоимость оборудования", "руб.", "expertise"),
    ("estimated_cost_other", "Сметная стоимость прочих затрат", "руб.", "expertise"),
    ("estimated_cost_smr", "Сметная стоимость СМР", "руб.", "expertise"),
    ("estimated_cost_total", "Сметная стоимость всего", "руб.", "expertise"),
    ("financing_amount", "Размер финансирования", "руб.", "expertise"),
    ("financing_source", "Источник финансирования", "", "expertise"),
    ("fuel_demand", "Потребность в топливе (удельная)", "", "expertise"),
    ("return_amounts", "Возвратные суммы", "руб.", "expertise"),
    ("vat_amount", "НДС", "руб.", "expertise"),
    ("water_demand", "Потребность в воде (удельная)", "", "expertise"),
    ("apartments_1k", "Количество 1-комнатных квартир", "шт.", "housing"),
    ("apartments_2k", "Количество 2-комнатных квартир", "шт.", "housing"),
    ("apartments_3k", "Количество 3-комнатных квартир", "шт.", "housing"),
    ("apartments_4k", "Количество 4-комнатных квартир", "шт.", "housing"),
    ("apartments_5plus", "Количество квартир 5+ комнат", "шт.", "housing"),
    ("common_property_area", "Площадь общего имущества МКД", "м2", "housing"),
    ("nonresidential_total_area", "Общая площадь нежилых помещений (в т.ч. общее имущество МКД)", "м2", "housing"),
    ("parking_spaces_count", "Количество машино-мест", "шт.", "housing"),
    ("residential_area", "Общая площадь жилых помещений", "м2", "housing"),
    ("residential_area_with_balcony", "Общая площадь жилых помещений с балконами", "м2", "housing"),
    ("residential_area_without_balcony", "Общая площадь жилых помещений без балконов", "м2", "housing"),
    ("residential_premises_count", "Количество жилых помещений/квартир", "шт.", "housing"),
    ("seats_count", "Количество мест", "шт.", "housing"),
    ("sections_count", "Количество секций", "шт.", "housing"),
    ("avg_apartment_cost", "Средняя стоимость квартиры", "руб.", "housing_snip"),
    ("cost_per_sqm_living", "Стоимость 1 кв. м жилой площади", "руб./м2", "housing_snip"),
    ("cost_per_sqm_total", "Стоимость 1 кв. м общей площади", "руб./м2", "housing_snip"),
    ("living_area", "Жилая площадь", "м2", "housing_snip"),
    ("living_to_total_ratio", "Коэффициент жилая/общая", "доли", "housing_snip"),
    ("natural_light", "Естественная освещённость", "", "housing_snip"),
    ("annual_output_natural", "Годовой выпуск продукции (натуральный)", "", "industry"),
    ("annual_output_value", "Годовой выпуск продукции (стоимостной)", "руб.", "industry"),
    ("balance_profit", "Балансовая прибыль", "руб.", "industry"),
    ("build_coefficient", "Коэффициент застройки", "доли", "industry"),
    ("employees_count", "Численность работающих", "чел.", "industry"),
    ("enterprise_capacity", "Мощность предприятия", "", "industry"),
    ("land_area_ha", "Общая площадь участка", "га", "industry"),
    ("loan_repayment_period", "Срок погашения кредита", "лет", "industry"),
    ("net_profit", "Чистая прибыль", "руб.", "industry"),
    ("npv", "Внутренняя норма доходности (ВНД)", "%", "industry"),
    ("opf_cost", "Стоимость основных производственных фондов", "руб.", "industry"),
    ("output_per_worker_natural", "Годовой выпуск на работающего (натуральный)", "", "industry"),
    ("output_per_worker_value", "Годовой выпуск на работающего (стоимостной)", "руб./чел.", "industry"),
    ("payback_period", "Срок окупаемости", "лет", "industry"),
    ("production_cost", "Себестоимость продукции", "руб.", "industry"),
    ("profitability", "Рентабельность", "%", "industry"),
    ("specific_capex", "Удельные капитальные вложения", "руб.", "industry"),
    ("specific_coal_consumption", "Удельный расход угля", "т", "industry"),
    ("specific_electricity_consumption", "Удельный расход электроэнергии", "кВт*ч", "industry"),
    ("specific_gas_consumption", "Удельный расход газа", "м3", "industry"),
    ("specific_mazut_consumption", "Удельный расход мазута", "т", "industry"),
    ("specific_water_consumption", "Удельный расход воды", "м3", "industry"),
    ("category_class", "Категория (класс)", "", "linear"),
    ("design_capacity", "Проектная мощность", "", "linear"),
    ("freight_intensity", "Грузонапряжённость", "", "linear"),
    ("length_km", "Протяжённость", "км", "linear"),
    ("pipe_diameter", "Диаметры трубопроводов", "мм", "linear"),
    ("pipe_material", "Материалы труб", "", "linear"),
    ("pipes_count", "Количество трубопроводов", "шт.", "linear"),
    ("power_line_type", "Тип ЛЭП (КЛ/ВЛ/КВЛ)", "", "linear"),
    ("section_length_m", "Протяжённость участка/части", "м", "linear"),
    ("throughput", "Пропускная способность", "", "linear"),
    ("traffic_intensity", "Интенсивность движения", "", "linear"),
    ("uds_building_type_number", "Тип и номер здания УДС", "", "linear"),
    ("uds_element_name", "Наименование элемента УДС", "", "linear"),
    ("voltage_level", "Уровень напряжения ЛЭП", "кВ", "linear"),
]

VALID_FIELD_CODES = {c for c, _, _, _ in FIELD_CATALOG}

KNOWN_UNITS = {
    "м2", "кв.м", "кв. м", "кв.м.", "м", "м3", "куб.м", "куб. м", "га",
    "шт.", "шт", "м/м", "эт.", "эт", "%", "лет", "мес.", "мес", "руб.",
    "руб", "руб./м2", "руб./чел.", "квт*ч/м2", "квт*ч", "т", "км", "мм",
    "кв", "чел.", "чел", "доли", "м³", "м²",
}


def _norm_name(s: str) -> str:
    """Нормализация названия поля для сравнения."""
    s = (s or "").lower().replace("ё", "е")
    s = re.sub(r"\s+", " ", s).strip()
    # убираем хвостовые ":", "," и служебные сноски в скобках после "п."
    s = re.sub(r"[,:;]\s*$", "", s)
    s = re.sub(r"[\(（][^)\）]*п\..*[\)）]\s*$", "", s)
    return s.strip()


_NAME_TO_CODE = {_norm_name(n): c for c, n, _, _ in FIELD_CATALOG}


def _to_number(s: Optional[str]) -> Optional[float]:
    """'814,4' -> 814.4; '2 293' -> 2293.0; '-'/'б/н' -> None."""
    if s is None:
        return None
    s = s.strip().replace("\u00a0", " ").replace(" ", "")
    if not s:
        return None
    # русская десятичная запятая: один знак, либо запятая как разделитель
    if s.count(",") == 1 and "." not in s:
        s = s.replace(",", ".")
    elif s.count(",") > 1:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _text(el: ET.Element, *child_names: str) -> str:
    """Первое непустое текстовое значение среди дочерних тегов."""
    for c in el:
        if _local(c.tag) in child_names and (c.text or "").strip():
            return (c.text or "").strip()
    return ""


def _local(tag: str) -> str:
    """Тег без namespace."""
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _unit_of(measure: str) -> Optional[str]:
    m = (measure or "").strip().lower().replace("ё", "е")
    m = m.replace("кв.м", "кв.м").replace("м.кв", "кв.м")
    if m in KNOWN_UNITS:
        return m
    # 'м. кв.' / 'кв м' с пространными пробелами
    if m.startswith("кв") or m.startswith("м кв"):
        return "кв.м"
    return None


def _read_tei(el: ET.Element) -> dict:
    """<TEI><Name/><Measure/><Value/></TEI> -> запись."""
    name = _text(el, "Name")
    measure = _text(el, "Measure")
    value_raw = _text(el, "Value")
    return {
        "name": name,
        "raw_value": value_raw,
        "measure": None if measure in ("-", "") else measure,
        "value": _to_number(value_raw),
        "unit": _unit_of(measure),
    }


# ---------------------------------------------------------------------------
# Правила маппинга: tuple (regex по нормализованному имени, field_code, confidence, needs_review)
# Порядок важен: более специфичные (квартиры, машино-места, под-показания) — выше.
# Под-показания с квалификаторами ("в т.ч.", "на отм.", "подземн…", "наземн…")
# отправляем в other_indicators+review, не смешивая со скалярным полем.
# ---------------------------------------------------------------------------
_RULES: List[Tuple[str, str, float, bool]] = [
    # ---- квартиры (самое специфичное) ----
    (r"однокомнатн|1-?комнатн", "apartments_1k", 0.92, False),
    (r"двухкомнатн|2-?комнатн", "apartments_2k", 0.92, False),
    (r"трёхкомнатн|трехкомнатн|3-?комнатн", "apartments_3k", 0.92, False),
    (r"четырехкомнатн|четырёхкомнатн|4-?комнатн", "apartments_4k", 0.92, False),
    (r"пят(и|ь)-?комнатн|5-?комнатн|5\+", "apartments_5plus", 0.90, False),
    # ---- машино-места (до "подземн"/"количество мест");
    #      площадь парковочных мест — это м2, не количество → other ----
    (r"^площадь.*парковочн", "other_indicators", 0.60, True),
    (r"машино-?мест|m/м|хранения.*автотранспо|количеств.*автостоянк", "parking_spaces_count", 0.92, False),
    (r"общая площадь квартир|площадь квартир", "residential_area", 0.88, False),
    # ---- стоимость (до "жилая") ----
    (r"стоимость.*кв.*м.*жилая", "cost_per_sqm_living", 0.85, True),
    (r"стоимость.*кв.*м.*общ|стоимость 1 кв", "cost_per_sqm_total", 0.85, True),
    # ---- жилые/жилая (до общей площади) ----
    (r"жил.*помещ.*без балконов", "residential_area_without_balcony", 0.90, False),
    (r"жил.*помещ.*с балконами", "residential_area_with_balcony", 0.90, False),
    (r"жил.*помещени|жилые помещения", "residential_area", 0.85, False),
    (r"жилая площадь|^жилая$", "living_area", 0.85, True),
    # ---- явные маркеры под-показаний → other_indicators ----
    (r"в т\.ч\.|в том числе", "other_indicators", 0.60, True),
    (r"на отм\.|отм\. ?[±]?\d", "other_indicators", 0.60, True),
    (r"поэтажная.*площадь|площадь.*поэтажная|наружных стен", "other_indicators", 0.60, True),
    # ---- этажность (до "подземн") ----
    (r"этажност|количеств.*этаж", "floors_count", 0.95, False),
    (r"подземн.*этаж", "floors_underground_count", 0.85, True),
    # ---- подземные под-показания → other_indicators ----
    (r"подземн", "other_indicators", 0.60, True),
    # ---- наземные/надземные под-показания: объём надземной части — конкретный код;
    #      прочие ("общая площадь наземной части") → other ----
    (r"строител.*об.*(наземн|надземн)|(наземн|надземн).*строител.*об", "construction_volume_aboveground", 0.88, False),
    (r"наземн|надземн", "other_indicators", 0.60, True),
    # ---- площадь застройки (после подземн/наземн) ----
    (r"площадь.*застройк", "build_area", 0.95, False),
    # ---- объём (основной) ----
    (r"строител.*об", "construction_volume_total", 0.90, False),
    # ---- общая площадь (после наземн/подземн) ----
    (r"общ.*площадь|площадь.*объекта", "total_area", 0.88, True),
    # ---- участки / земля ----
    (r"площадь.*участк.*проект|участок проектирован", "land_area_ha", 0.55, True),
    (r"площадь.*участк|участок", "land_area_ha", 0.80, True),
    # ---- коэффициент жилая/общая (до "жилая", но после стоимости/жил) ----
    (r"коэффициент.*жилая.*общ|жилая.*общая.*коэффициент", "living_to_total_ratio", 0.85, True),
    (r"коэффициент.*застройк", "build_coefficient", 0.90, False),
    # ---- высоты (коды общие, подвиды уточняем review) ----
    (r"высот", "building_height", 0.75, True),
    # ---- секции / здания / помещения / места ----
    (r"количеств.*секц", "sections_count", 0.90, False),
    (r"количеств.*здани|количеств.*сооруж", "buildings_count", 0.85, True),
    (r"количеств.*жил.*помещ|количеств.*квартир", "residential_premises_count", 0.85, False),
    (r"количеств.*мест", "seats_count", 0.80, True),
    # ---- нежилые / общее имущество ----
    (r"общ.*имуществ", "common_property_area", 0.85, True),
    (r"общ.*площад.*нежил|площад.*нежил", "nonresidential_area", 0.90, False),
    (r"количеств.*нежил", "nonresidential_premises_count", 0.90, False),
    # ---- энергетика ----
    (r"энерг(о)?эффективн|класс энерг", "energy_class", 0.85, True),
    # ---- финансирование / сметы / сроки ----
    (r"источник.*финанс|источник.*инвест", "financing_source", 0.70, True),
    (r"сметн.*стоим", "estimated_cost_total", 0.70, True),
    (r"продолжительност.*стройк|срок.*стройк", "construction_duration_months", 0.85, True),
]
_COMPILED_RULES = [(re.compile(p), code, conf, review) for p, code, conf, review in _RULES]


def map_tei_to_field(tei: dict) -> dict:
    """Маппинг одного <TEI> на поле ТЭП.

    Возвращает dict: field_code (из каталога, иначе None), field_name,
    confidence, needs_review, value, unit, matched_by.
    """
    name = tei["name"]
    norm = _norm_name(name)
    if norm:
        code = _NAME_TO_CODE.get(norm)
        if code:
            return {
                "field_code": code,
                "field_name": name,
                "confidence": 0.95,
                "needs_review": False,
                "matched_by": "catalog_exact",
                "value": tei["value"],
                "unit": tei["unit"],
                "raw_value": tei["raw_value"],
            }
    for rx, code, conf, review in _COMPILED_RULES:
        if rx.search(norm):
            # правило land_area_ha с единицей м2 (нет кода для м2) -> other + review
            if code == "land_area_ha" and tei["unit"] in ("м2", "кв.м", "кв. м", "м. кв"):
                return {
                    "field_code": "other_indicators",
                    "field_name": name,
                    "confidence": 0.55,
                    "needs_review": True,
                    "matched_by": "unit_mismatch",
                    "value": tei["value"],
                    "unit": tei["unit"],
                    "raw_value": tei["raw_value"],
                }
            return {
                "field_code": code,
                "field_name": name,
                "confidence": conf,
                "needs_review": review,
                "matched_by": "rule",
                "value": tei["value"],
                "unit": tei["unit"],
                "raw_value": tei["raw_value"],
            }
    return {
        "field_code": "other_indicators",
        "field_name": name,
        "confidence": 0.5,
        "needs_review": True,
        "matched_by": "fallback",
        "value": tei["value"],
        "unit": tei["unit"],
        "raw_value": tei["raw_value"],
    }


# ---------------------------------------------------------------------------
# Секции
# ---------------------------------------------------------------------------

def _read_address(el: Optional[ET.Element]) -> dict:
    if el is None:
        return {}
    out = {}
    for c in el:
        tag = _local(c.tag)
        if tag == "RussianAddress":
            out["region_code"] = _text(c, "RegionCode") or None
            out["oktmo_code"] = _text(c, "OKTMOCode") or None
            out["oktmo_name"] = _text(c, "OKTMOName") or None
            out["note"] = _text(c, "Note") or None
        elif tag in ("Region",):
            out.setdefault("region", (c.text or "").strip() or None)
        elif tag in ("City",):
            out.setdefault("city", (c.text or "").strip() or None)
        elif tag in ("Note",):
            out.setdefault("note", (c.text or "").strip() or None)
    return out


def _read_object(el: ET.Element) -> dict:
    out: Dict[str, Any] = {}
    out["name"] = _text(el, "Name") or None
    out["attrs"] = {k: v for k, v in el.attrib.items() if v not in ("",)}
    out["address"] = _read_address(next((c for c in el if _local(c.tag) == "Address"), None))
    out["functions_class"] = _text(el, "FunctionsClass") or None
    out["construction_type"] = _text(el, "ConstructionType") or None
    type_el = next((c for c in el if _local(c.tag) in ("Type", "ObjectType")), None)
    if type_el is not None:
        out["object_type"] = (type_el.text or "").strip() or None
    funcs = next((c for c in el if _local(c.tag) == "Functions"), None)
    if funcs is not None:
        out["functions_note"] = _text(funcs, "FunctionsNote") or None
        out["functions_class"] = out.get("functions_class") or _text(funcs, "FunctionsClass")
        prod = next((c for c in funcs if _local(c.tag) == "ProductsNote"), None)
        if prod is not None:
            out["products_note"] = _text(prod, "Text") or None
    feats = next((c for c in el if _local(c.tag) == "FunctionsFeatures"), None)
    if feats is not None:
        out["functions_features"] = _text(feats, "Text") or None
    pows = [c for c in el if _local(c.tag) == "PowerIndicator"]
    if pows:
        out["power_indicators"] = [_read_tei(p) for p in pows]
    return out


_ORG_CHILDREN = {
    "FullName", "OrgFullName", "AbbreviatedName", "OrgOGRN", "OGRN", "OrgINN", "INN",
    "OrgKPP", "KPP", "NOPRIZNumber",
}


def _read_org(el: ET.Element) -> dict:
    out: Dict[str, Any] = {}
    out["nopriz"] = el.attrib.get("NOPRIZNumber") or None
    for c in el:
        t = _local(c.tag)
        v = (c.text or "").strip()
        if t in _ORG_CHILDREN and v:
            norm = {
                "FullName": "full_name", "OrgFullName": "full_name",
                "AbbreviatedName": "abbrev_name",
                "OrgOGRN": "ogrn", "OGRN": "ogrn",
                "OrgINN": "inn", "INN": "inn",
                "OrgKPP": "kpp", "KPP": "kpp",
            }.get(t, t.lower())
            out.setdefault(norm, v)
    addr = next((c for c in el if _local(c.tag) == "Address"), None)
    if addr is not None:
        out["address"] = _read_address(addr)
    return {k: v for k, v in out.items() if v}


def _read_document_el(el: ET.Element) -> dict:
    out = {
        "fno_code": _text(el, "DocType") or None,
        "name": _text(el, "DocName") or None,
        "number": _text(el, "DocNumber") or None,
        "date": _text(el, "DocDate") or None,
        "author": _text(el, "DocIssueAuthor", "FullDocIssueAuthor") or None,
        "included": _text(el, "Included") or None,
    }
    file_el = next((c for c in el if _local(c.tag) == "File"), None)
    if file_el is not None:
        out["file_name"] = _text(file_el, "FileName") or None
        out["file_format"] = _text(file_el, "FileFormat") or None
        out["file_checksum"] = _text(file_el, "FileChecksum") or None
        out["sign_files"] = [
            {
                "file_name": _text(s, "FileName") or None,
                "file_format": _text(s, "FileFormat") or None,
                "checksum": _text(s, "FileChecksum") or None,
            } for s in file_el if _local(s.tag) == "SignFile"
        ]
    return {k: v for k, v in out.items() if v is not None and v != []}


def _find_document_lists(root: ET.Element) -> List[dict]:
    """Все <Document> с <DocType> (не путая с корнем Document)."""
    res = []
    for el in root.iter():
        if _local(el.tag) == "Document" and any(_local(c.tag) == "DocType" for c in el):
            res.append(_read_document_el(el))
    return res


def _read_climate(root: ET.Element) -> dict:
    el = next((c for c in root.iter() if _local(c.tag) == "ClimateConditions"), None)
    if el is None:
        return {}
    out = {}
    districts = [ (c.text or "").strip() for c in el if _local(c.tag) == "ClimateDistrict" and (c.text or "").strip() ]
    if districts:
        out["climate_district"] = districts
    for t, k in (("GeologicalConditions", "geological"), ("WindDistrict", "wind"),
                 ("SnowDistrict", "snow"), ("SeismicActivity", "seismic")):
        v = _text(el, t)
        if v:
            out[k] = v
    return out


def _read_finance(root: ET.Element) -> dict:
    el = next((c for c in root.iter() if _local(c.tag) == "Finance"), None)
    if el is None:
        return {}
    return {
        "type_code": _text(el, "FinanceType") or None,
        "size_percent": _to_number(_text(el, "FinanceSize")),
    }


def _read_land(root: ET.Element) -> dict:
    el = next((c for c in root.iter() if _local(c.tag) == "LandInfo"), None)
    if el is None:
        return {}
    out = {}
    common = next((c for c in el.iter() if _local(c.tag) == "CommonLandInfo"), None)
    if common is not None:
        out["note"] = _text(common, "Text") or None
    area = next((c for c in el.iter() if _local(c.tag) == "LandAreaInfo"), None)
    if area is not None:
        out["cadastral_number"] = _text(area, "CadastralNumber") or None
        out["land_category"] = _text(area, "LandCategory") or None
        out["use_note"] = _text(area, "UsingNote") or None
    return out


def _read_signers(root: ET.Element) -> List[dict]:
    out = []
    for el in root.iter():
        if _local(el.tag) in ("Signer", "DocParticipant"):
            item = {
                "surname": _text(el, "Surname", "FamilyName") or None,
                "first_name": _text(el, "FirstName") or None,
                "second_name": _text(el, "SecondName", "Patronymic") or None,
                "snils": _text(el, "SNILS") or None,
                "nopriz_number": _text(el, "NOPRIZNumber") or el.attrib.get("NOPRIZNumber"),
                "role": el.attrib.get("role"),
            }
            if any(v for v in item.values() if v):
                out.append({k: v for k, v in item.items() if v})
    return out


def _read_requirements(root: ET.Element) -> dict:
    """Для DesignAssignment: тексты требований + таблицы (строки -> пары)."""
    out: Dict[str, Any] = {"texts": [], "tables": []}
    for el in root.iter():
        if _local(el.tag) == "Requirement":
            tbl = []
            for row_el in el.iter():
                if _local(row_el.tag) == "Row":
                    cells = [(c.text or "").strip() for c in row_el if _local(c.tag) == "Cell"]
                    if len(cells) >= 2:
                        tbl.append({"param": cells[0], "value": cells[1]})
            if tbl:
                out["tables"].append(tbl)
    for el in root.iter():
        if _local(el.tag) == "Text":
            t = (el.text or "").strip()
            if len(t) > 30:
                out["texts"].append(t)
    return out


def _extract_teis(root: ET.Element) -> List[dict]:
    tei_raw = []
    for el in root.iter():
        if _local(el.tag) == "TEI":
            # пропускаем вложенные в PowerIndicator отдельно (они не ТЭП объекта)
            t = _read_tei(el)
            if t["name"]:
                tei_raw.append(t)
    return tei_raw


def _build_tec(tei_raw: List[dict]) -> List[dict]:
    """Сводит TEI-записи в итоговые поля (дубли -> один код, conflicts -> review)."""
    by_code: Dict[str, dict] = {}
    for t in tei_raw:
        m = map_tei_to_field(t)
        code = m["field_code"] or "other_indicators"
        entry = by_code.get(code)
        if entry is None:
            by_code[code] = {
                "field_code": code,
                "field_name": m["field_name"],
                "confidence": m["confidence"],
                "needs_review": m["needs_review"],
                "matched_by": m["matched_by"],
                "value": m["value"],
                "unit": m["unit"],
                "values": [
                    {
                        "name": m["field_name"],
                        "value": m["value"],
                        "raw_value": m["raw_value"],
                        "unit": m["unit"],
                        "confidence": m["confidence"],
                        "matched_by": m["matched_by"],
                    }
                ],
            }
        else:
            entry["values"].append({
                "name": m["field_name"],
                "value": m["value"],
                "raw_value": m["raw_value"],
                "unit": m["unit"],
                "confidence": m["confidence"],
                "matched_by": m["matched_by"],
            })
            if m["value"] is not None and entry["value"] is not None and m["value"] != entry["value"]:
                entry["needs_review"] = True
            entry["confidence"] = max(entry["confidence"], m["confidence"])
            entry["needs_review"] = entry["needs_review"] or m["needs_review"]

    result = []
    for code, e in sorted(by_code.items()):
        vals = e["values"]
        if code == "other_indicators":
            # fallback-показатели храним списком в field_data
            field_data = {
                "items": [
                    {"name": v["name"], "value": v["value"], "unit": v["unit"],
                     "raw_value": v["raw_value"], "matched_by": v["matched_by"]}
                    for v in vals
                ]
            }
        else:
            nums = [v["value"] for v in vals if v["value"] is not None]
            raw_value = next((v["raw_value"] for v in vals if v.get("value") is not None), None)
            field_data = {
                "value": e["value"],
                "unit": e.get("unit"),
                "raw_value": raw_value,
                "values": [
                    {"name": v["name"], "value": v["value"],
                     "raw_value": v["raw_value"], "unit": v["unit"]}
                    for v in vals
                ],
            }
            if len(set(nums)) > 1:
                field_data["alt_values"] = sorted(set(nums))
                field_data["conflict"] = True
        result.append({
            "field_code": code,
            "field_data": field_data,
            "confidence": round(e["confidence"], 2),
            "needs_review": bool(e["needs_review"]),
            "extraction_method": EXTRACTION_METHOD,
            "unit": e.get("unit"),
            "values": vals,
        })
    return result


# ---------------------------------------------------------------------------
# Signature-обёртки (XAdES): внутри xmlBody лежит тот же документ.
# ---------------------------------------------------------------------------

def _unwrap_signature(root: ET.Element) -> Tuple[Optional[ET.Element], dict]:
    """Если корень — сценарий подписи (XSLТ/XAdES), ищем xmlBody с документом."""
    local_root = _local(root.tag)
    is_wrapper = local_root in ("stylesheet", "document") or "xsl" in root.tag.lower()
    signatures = [c for c in root.iter() if _local(c.tag) == "Signature"]
    if not is_wrapper and not signatures:
        return None, {}
    if not is_wrapper:
        return None, {
            "signature_file": bool(signatures),
            "signature_count": len(signatures),
        }
    # Документ в обёртке лежит в поле conclusionRawXml как дочерний элемент
    # <Conclusion>/<ExplanatoryNote>/<Document>. Ищем его среди child'ов xmlBody
    # (либо как child элемента-контейнера, либо как текст-строку XML).
    _DOC_ROOTS = ("Conclusion", "ExplanatoryNote", "Document",
                  "Object", "IndustrialObject", "NonIndustrialObject")
    inner = None
    xml_body = next((c for c in root.iter() if _local(c.tag) == "xmlBody"), None)
    if xml_body is not None:
        for c in xml_body:
            # вариант 1: дочерний элемент с известным корнем документации
            for ch in c:
                if _local(ch.tag) in _DOC_ROOTS:
                    inner = ch
                    break
            if inner is not None:
                break
            # вариант 2: текст-строка XML (на случай текстового поля)
            text = (c.text or "").strip()
            if text and text.startswith("<"):
                try:
                    candidate = ET.fromstring(text)
                except ET.ParseError:
                    continue
                if _local(candidate.tag) in _DOC_ROOTS:
                    inner = candidate
                    break
    return inner, {
        "signature_file": True,
        "signature_count": len(signatures),
    }


# ---------------------------------------------------------------------------
# Публичное API (совместимо со старыми именами: parse_xml_file,
# parse_all_xml_in_directory)
# ---------------------------------------------------------------------------

def parse_xml_file(xml_path: str) -> dict:
    """Парсит XML (РНС/ЭПД) и возвращает структуру с секциями для БД/RAG.

    Raises:
        FileNotFoundError: если файла нет.
    """
    path = Path(xml_path)
    if not path.exists():
        raise FileNotFoundError(f"XML file not found: {xml_path}")

    logger.info("Парсинг XML: %s (%d B)", path.name, path.stat().st_size)

    try:
        raw = path.read_bytes()
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        head = raw[:300].decode("utf-8", errors="replace") if raw else ""
        logger.error("XML parse error '%s': %s", path.name, e)
        return {
            "error": "xml_parse_error",
            "message": str(e),
            "source_file": path.name,
            "raw_snippet": head,
        }

    inner, sig_info = _unwrap_signature(root)
    doc_root = inner if inner is not None else root

    warnings: List[str] = []
    result: Dict[str, Any] = {
        "source_file": path.name,
        "root_tag": _local(doc_root.tag),
        "schema": doc_root.attrib.get("noNamespaceSchemaLocation"),
        "document_info": {},
        "object": None,
        "parties": {},
        "used_norms": [],
        "referenced_documents": [],
        "cadastral_numbers": [],
        "tec": [],
        "tec_raw": [],
        "land": {},
        "climate": {},
        "finance": {},
        "requirements": {},
        "signers": [],
        "warnings": warnings,
    }
    if sig_info:
        result.update(sig_info)

    rt = _local(doc_root.tag)
    warnings.append(f"root={rt}")

    # document_info — по типу корня
    if rt == "Conclusion":
        result["document_info"].update({
            "kind": "conclusion",
            "guid": doc_root.attrib.get("ConclusionGUID"),
            "schema_version": doc_root.attrib.get("SchemaVersion"),
            "examination_result": _text(doc_root, "ExaminationResult") or None,
            "examination_type": [ (c.text or "").strip() for c in doc_root if _local(c.tag) == "ExaminationType" and (c.text or "").strip() ],
        })
    elif rt == "ExplanatoryNote":
        result["document_info"].update({
            "kind": "explanatory_note",
            "number": _text(doc_root, "ExplanatoryNoteNumber") or None,
            "year": _text(doc_root, "ExplanatoryNoteYear") or None,
            "schema_version": doc_root.attrib.get("SchemaVersion"),
            "id": doc_root.attrib.get("id"),
        })
    elif rt == "Document":
        req = next((c for c in doc_root if _local(c.tag) == "Requisites"), None)
        result["document_info"].update({
            "kind": "design_assignment",
            "type_code": doc_root.attrib.get("TypeCode"),
            "version_number": doc_root.attrib.get("VersionNumber"),
            "schema_version": doc_root.attrib.get("SchemaVersion"),
            "id": doc_root.attrib.get("Id"),
            "date": _text(req, "Date") if req is not None else None,
            "number": _text(req, "Number") if req is not None else None,
        })

    # object
    for tag in ("Object", "IndustrialObject", "NonIndustrialObject"):
        el = next((c for c in doc_root.iter() if _local(c.tag) == tag and any(
            _local(cc.tag) == "Name" for cc in c)), None)
        if el is not None:
            result["object"] = _read_object(el)
            break

    # land, climate, finance
    result["land"] = _read_land(doc_root)
    result["climate"] = _read_climate(doc_root)
    result["finance"] = _read_finance(doc_root)

    # cadastral numbers: все вхождения, без дублей
    seen = set()
    for el in doc_root.iter():
        v = (el.text or "").strip() if _local(el.tag) == "CadastralNumber" else ""
        if v and v not in seen:
            seen.add(v)
            result["cadastral_numbers"].append(v)
    if result["land"].get("cadastral_number") and result["land"]["cadastral_number"] not in seen:
        result["cadastral_numbers"].append(result["land"]["cadastral_number"])

    # referenced documents + их ФНО-коды
    result["referenced_documents"] = _find_document_lists(doc_root)

    # used norms (ExplanatoryNote): <UsedNorm> — простой текст-лист в обеих формах
    for el in doc_root.iter():
        if _local(el.tag) == "UsedNorm":
            name = (el.text or "").strip()
            if not name:
                name = _text(el, "Name")
            if not name:
                continue
            version = _text(el, "Version", "Number", "Year")
            doc_ref = _text(el, "Document")
            # если есть дочерние — берём из них; если лист — text
            if not doc_ref and not version:
                ver_el = next((c for c in el if _local(c.tag) == "Version"), None)
                if ver_el is not None:
                    version = (ver_el.text or "").strip()
            result["used_norms"].append({
                "name": name,
                "version": version or None,
                "document_ref": doc_ref or None,
            })

    # design assignment requirements (ТЗ)
    if rt == "Document":
        result["requirements"] = _read_requirements(doc_root)

    # parties: организации из doc (Developer / Designer / ExpertOrganization ...)
    for el in doc_root.iter():
        t = _local(el.tag)
        if t in ("Developer", "Declarant", "ProjectDocumentsDeveloper",
                 "ProjectDocumentsTechnicalCustomer", "ExpertOrganization",
                 "EngineeringSurveyDeveloper", "Designer") :
            org = next((c for c in el.iter() if _local(c.tag) == "Organization"), None)
            if org is not None:
                result["parties"].setdefault(t, _read_org(org))

    # signers
    result["signers"] = _read_signers(doc_root)

    # TEI
    tei_raw = _extract_teis(doc_root)
    # из TEI объекта, у которого Measure='-':
    result["tec_raw"] = tei_raw
    # PowerIndicator не ТЭП: уже записан в object
    if result.get("object") and result["object"].get("power_indicators"):
        pi_names = {p["name"] for p in result["object"]["power_indicators"]}
        tei_raw = [t for t in tei_raw if t["name"] not in pi_names]
        result["tec_raw"] = tei_raw
    result["tec"] = _build_tec(tei_raw)

    matched = sum(1 for t in result["tec"] if t["field_code"] != "other_indicators")
    logger.info(
        "XML '%s': kind=%s, TEC-полей=%d (соотв. каталогу %d, review %d), документов=%d",
        path.name, result["document_info"].get("kind"), len(result["tec"]), matched,
        sum(1 for t in result["tec"] if t["needs_review"]), len(result["referenced_documents"]),
    )
    return result


def parse_all_xml_in_directory(dir_path: str, recursive: bool = True) -> List[dict]:
    """Парсит все *.xml в директории (рекурсивно). Файлы-подписи парсятся,
    но помечаются signature_file=True.

    Возвращает: список {'file', 'result'} (и 'error' при ошибке парсинга).
    """
    path = Path(dir_path)
    pattern = "**/*.xml" if recursive else "*.xml"
    files = sorted(p for p in path.glob(pattern) if p.is_file())

    results = []
    errors = 0
    for idx, xml_file in enumerate(files, 1):
        try:
            result = parse_xml_file(str(xml_file))
            results.append({"file": str(xml_file), "result": result})
        except Exception as e:  # noqa: BLE001 — один файел не должен паустить батч
            errors += 1
            results.append({"file": str(xml_file), "error": str(e)})
            logger.error("%d/%d: %s -> %s", idx, len(files), xml_file.name, e)
    logger.info("Директория %s: %d XML, ошибок %d", path, len(files), errors)
    return results
