# -*- coding: utf-8 -*-
"""tests/test_xml_etl.py — проверка xml_etl.py на реальных XML из Documents/.

Послойный уровень 1 (единичный, без БД):
  * маппинг field_name -> field_code (детерминированный);
  * парсинг чисел с точкой/запятой/неразрывным пробелом;
  * разбор всех 7 реальных XML (2 проекта ПД): 5 рабочих + 2 подписанных;
  * раскрутка подписанных обёрток (conclusionRawXml);
  * поле field_code всегда из каталога 93 кодов.

Запуск: .venv/Scripts/python -m pytest tests/test_xml_etl.py -v
"""
import importlib.util
import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

# ------------------------------------------------------------------
# Ресолв проекта (папка с кириллическим именем) динамически
# ------------------------------------------------------------------

def _find_project():
    # 1) env override
    env = os.environ.get("PD_PROJECT_ROOT")
    if env and os.path.isdir(env):
        return Path(env)
    # 2) рядом с tests/
    here = Path(__file__).resolve().parent.parent
    if (here / "architecture" / "04_fixes.sql").exists():
        return here
    # 3) поиск на рабочем столе
    try:
        from desktop import get  # noqa: F401
    except Exception:
        pass
    import subprocess
    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "$d=(Get-ChildItem -Path 'C:\\Users\\egoshinyd\\Desktop' -Directory | ? { Test-Path (Join-Path $_.FullName 'architecture\\04_fixes.sql') }).FullName; if($d){$d}"],
        capture_output=True, text=True, timeout=30,
    )
    out = (r.stdout or "").strip()
    if out and os.path.isdir(out):
        return Path(out)
    raise RuntimeError("не удалось найти корень проекта (architecture/04_fixes.sql)")


PROJECT_ROOT = _find_project()
ETL_DIR = PROJECT_ROOT / "etl"
DOCS_DIR = PROJECT_ROOT / "Documents"

_spec = importlib.util.spec_from_file_location("pd_xml_etl", str(ETL_DIR / "xml_etl.py"))
xetl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(xetl)

VALID_CODES = {c for c, _, _, _ in xetl.FIELD_CATALOG}
assert len(VALID_CODES) == 93, f"каталог должен содержать 93 кода, сейчас {len(VALID_CODES)}"


def _all_xmls():
    return sorted(
        (p for p in DOCS_DIR.rglob("*.xml") if p.suffix.lower() == ".xml"),
        key=lambda p: (p.stat().st_size, str(p)),
    )


def _work_xmls():
    return [p for p in _all_xmls() if "signature" not in p.name.lower()]


def _sig_xmls():
    return [p for p in _all_xmls() if "signature" in p.name.lower()]


# ------------------------------------------------------------------
# 1. Числовый парсер
# ------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("814,4", 814.4),          # русская десятичная запятая
    ("2293.0", 2293.0),        # точка
    ("2 293.0", 2293.0),       # пробелы
    ("0,0827", 0.0827),        # площадь участка, га
    ("", None),
    ("-", None),
    ("б/н", None),
    ("-", None),
    ("18776,2", 18776.2),
    ("19", 19.0),
])
def test_to_number(raw, expected):
    assert xetl._to_number(raw) == expected


# ------------------------------------------------------------------
# 2. Маппинг field_name -> field_code (детерминированный)
# ------------------------------------------------------------------

def _t(name, value="10", measure="м2"):
    return xetl.map_tei_to_field({"name": name, "raw_value": value, "value": xetl._to_number(value),
                                  "measure": None if measure in ("-", "") else measure, "unit": xetl._unit_of(measure)})


@pytest.mark.parametrize("name,code", [
    ("Площадь застройки", "build_area"),
    ("Площадь застройки (п. А.1.1 - СП 54.13330.2022)", "build_area"),
    ("Общая площадь", "total_area"),
    ("Общая площадь объекта, кв.м", "total_area"),
    ("Этажность здания", "floors_count"),
    ("Количество этажей здания", "floors_count"),
    ("Общая площадь здания", "total_area"),
    ("Архитектурная высота здания", "building_height"),
    ("Пожарная высота здания", "building_height"),
    ("Количество двухкомнатных квартир, шт.", "apartments_2k"),
    ("Количество однокомнатных квартир, шт.", "apartments_1k"),
    ("Количество 1-комнатных квартир", "apartments_1k"),
    ("Количество мест хранения автотранспорта в подземной автостоянке, м/м", "parking_spaces_count"),
    ("Количество машино-мест, м/м", "parking_spaces_count"),
    ("Строительный объём здания", "construction_volume_total"),
    ("Строительный объем наземной части, куб.м", "construction_volume_aboveground"),
    ("Класс энергоэффективности", "energy_class"),
    ("Количество секций", "sections_count"),
    ("Количество жилых помещений/квартир", "residential_premises_count"),
])
def test_mapping_rules(name, code):
    r = _t(name)
    assert r["field_code"] == code, f"'{name}' -> {r['field_code']}, ожидалось {code}"
    # confidence в допустимых пределах
    assert 0.0 <= r["confidence"] <= 1.0
    # поле из каталога
    assert r["field_code"] in VALID_CODES


@pytest.mark.parametrize("name,flag", [
    ("в т.ч. площадь застройки на отм. ±0.000", True),       # под-показание
    ("Площадь застройки подземной части, кв.м", True),        # под-показание
    ("Общая площадь объекта, в т.ч.:", True),                 # в т.ч.
    ("наземной части", True),                                  # под-показание
    ("Суммарная поэтажная площадь в габаритах наружных стен", True),
    ("Плотность застройки, тыс.кв.м/Га", True),
    ("Какая-то неизвестная характеристика XYZ", "fallback"),  # fallback
])
def test_subindicators_go_to_other(name, flag):
    r = _t(name, value="10.5", measure="м2")
    if flag == "fallback":
        assert r["field_code"] == "other_indicators"
        assert r["matched_by"] == "fallback"
        assert r["needs_review"] is True
        return
    # под-показания не попадают в скалярное поле (build_area/total_area)
    assert r["field_code"] not in ("build_area", "total_area")
    assert r["needs_review"] is True, f"'{name}' должен идти на review"


def test_catalog_exact():
    """Точное совпадение с названием из каталога — highest confidence."""
    r = _t("Площадь застройки")
    assert r["matched_by"] == "catalog_exact"
    assert r["confidence"] >= 0.95
    assert r["needs_review"] is False

    r = _t("Вид объекта", value="реконструкция", measure="-")
    assert r["matched_by"] == "catalog_exact"
    assert r["field_code"] == "object_kind"


def test_unit_of():
    assert xetl._unit_of("м²") == "м2" or xetl._unit_of("м²") in ("м2", "м²")
    assert xetl._unit_of("кв.м") == "кв.м"
    assert xetl._unit_of("м3") in ("м3", "м³")
    assert xetl._unit_of("шт.") == "шт."
    assert xetl._unit_of("-") is None
    assert xetl._unit_of("") is None


def test_garbage_name_go_to_other():
    r = _t("Случайное значение не из каталога", value="10", measure="шт.")
    assert r["field_code"] == "other_indicators"
    assert r["needs_review"] is True
    assert r["matched_by"] == "fallback"


def test_value_parsed_into_field():
    r = _t("Площадь застройки", value="814,4", measure="кв.м")
    assert r["value"] == 814.4
    assert r["unit"] == "кв.м"


# ------------------------------------------------------------------
# 3. Реальные XML (Documents/)
# ------------------------------------------------------------------

def test_all_work_xml_parse():
    xmls = _work_xmls()
    assert xmls, "не найдено XML в Documents/"
    for p in xmls:
        r = xetl.parse_xml_file(str(p))
        assert "error" not in r, f"{p.name}: {r.get('error')} {r.get('message')}"
        assert r["root_tag"], p.name
        assert r["document_info"].get("kind") in ("conclusion", "explanatory_note", "design_assignment"), \
            f"{p.name}: kind={r['document_info'].get('kind')}"


@pytest.mark.parametrize("p", _work_xmls(), ids=lambda p: p.name)
def test_real_xml_tec_codes_in_catalog(p):
    r = xetl.parse_xml_file(str(p))
    assert "error" not in r
    for t in r["tec"]:
        assert t["field_code"] in VALID_CODES, (
            f"{p.name}: {t['field_code']} не в каталоге (93 кода)"
        )
        assert 0.0 <= t["confidence"] <= 1.0
        assert isinstance(t["needs_review"], bool)
        assert t["extraction_method"] == "xml_parser"


def test_conclusion_has_tec_and_fno():
    """Заключение экспертизы: минимум TEC + ФНО-коды документов."""
    conc = [p for p in _work_xmls() if xetl.parse_xml_file(str(p))["document_info"].get("kind") == "conclusion"]
    assert conc, "нет Conclusion XML"
    for p in conc:
        r = xetl.parse_xml_file(str(p))
        assert r["tec"], f"{p.name}: TEC пуст"
        codes = {d.get("fno_code") for d in r["referenced_documents"]} - {None}
        assert codes, f"{p.name}: нет ФНО-кодов документов"
        # формат ФНО: XX.XX
        for c in codes:
            assert re.fullmatch(r"\d{2}\.\d{2}", c), f"{p.name}: некорректный код {c}"


def test_explanatory_note_has_norms_and_land():
    """Пояснительная записка: нормы + земельные учётки."""
    pnz = [p for p in _work_xmls() if xetl.parse_xml_file(str(p))["document_info"].get("kind") == "explanatory_note"]
    assert pnz, "нет ExplanatoryNote XML"
    for p in pnz:
        r = xetl.parse_xml_file(str(p))
        assert r["used_norms"], f"{p.name}: нет UsedNorm"
        assert r["land"], f"{p.name}: нет LandInfo"


def test_design_assignment_object_and_requirements():
    """ТЗ: объект + таблицы требований."""
    tz = [p for p in _work_xmls() if xetl.parse_xml_file(str(p))["document_info"].get("kind") == "design_assignment"]
    assert tz, "нет DesignAssignment XML"
    for p in tz:
        r = xetl.parse_xml_file(str(p))
        assert r["object"], f"{p.name}: нет object"
        assert r["object"].get("name"), f"{p.name}: object.name пуст"
        assert r["requirements"].get("tables"), f"{p.name}: нет таблиц требований"


def test_signature_wrap_unwraps_inner_document():
    """Подписанная обёртка: signature_file=True + извлечён внутренний документ."""
    sig = _sig_xmls()
    assert sig, "нет _signature.xml"
    for p in sig:
        r = xetl.parse_xml_file(str(p))
        assert "error" not in r, f"{p.name}: {r.get('error')}"
        assert r.get("signature_file") is True, f"{p.name}: не помечен как подпись"
        assert r["document_info"].get("kind") == "conclusion"
        assert r["object"] and r["object"].get("name")
        assert r["tec"], f"{p.name}: TEC не извлечён из обёртки"


def test_signature_not_double_in_work_set():
    """Подписанные файлы не считаются рабочими документами (дубль)."""
    work = {p.name for p in _work_xmls()}
    sig = _sig_xmls()
    for p in sig:
        assert p.name not in work


# ------------------------------------------------------------------
# 4. Ошибки и краешные
# ------------------------------------------------------------------

def test_missing_file():
    with pytest.raises(FileNotFoundError):
        xetl.parse_xml_file("/nonexistent/path.xml")


def test_invalid_xml():
    with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-8") as f:
        f.write("<root><unclosed></root>")
        fp = f.name
    try:
        r = xetl.parse_xml_file(fp)
        assert r.get("error") == "xml_parse_error"
    finally:
        os.unlink(fp)


if __name__ == "__main__":
    import tempfile
    sys.exit(pytest.main([__file__, "-v"]))
