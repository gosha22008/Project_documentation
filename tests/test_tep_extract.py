# -*- coding: utf-8 -*-
"""tests/test_tep_extract.py — проверки детектора ОКС и полного извлечения ТЭП."""
from etl.oks_type import detect_oks_kind
from etl.tep_audit import load_catalog
from etl.tep_extract import (_is_te, _row_from_cells, _rows_for_page,
                             infer_section, rows_from_text)


def test_oks_types():
    assert detect_oks_kind("Жилой комплекс с подземной автостоянкой")["kind"] == "Н"
    assert detect_oks_kind("Завод по выпуску продукции из пластика")["kind"] == "П"
    assert detect_oks_kind("Реконструкция нежилого здания очистных сооружений")["kind"] == "П"
    assert detect_oks_kind("Строительство автомобильной дороги")["kind"] == "Л"
    assert detect_oks_kind("Прочее", ["Дошкольное образовательное учреждение"])["kind"] == "Н"


def test_infer_section():
    assert infer_section("Documents/X/Раздел 2 _ПЗУ_/2_ПЗУ.pdf") == "2"
    assert infer_section("Documents/ПД/01-05-03-01-04 ИОС3.1.pdf") == "5"
    assert infer_section("Documents/X/Раздел 10 _Требования к безопасной эксплуатации_/a.pdf") == "10.1"
    assert infer_section("Documents/X/Раздел 11 _ОДИ_/a.pdf") == "10"


def test_row_from_cells():
    r = _row_from_cells(["1", "Площадь застройки", "м²", "814,4*"])
    assert r["name"] == "Площадь застройки"
    assert r["value"] == "814,4"
    assert r["unit"] == "м²"


def test_rows_from_text_wrapped_table():
    text = (
        "Площадь участка в границах ГПЗУ\nм²\n827,0\n"
        "1\nПлощадь застройки в надземной части здания,\nв т.ч.:\nм²\n814,4*\n"
    )
    rows = rows_from_text(text)
    assert len(rows) == 2
    assert rows[0]["name"] == "Площадь участка в границах ГПЗУ"
    assert rows[0]["value"] == "827,0"
    assert rows[1]["value"] == "814,4"
    assert "застройки" in rows[1]["name"]


def test_not_a_tep():
    assert not _is_te("Содержание тома")
    assert not _is_te("1")
    assert _is_te("Площадь застройки")


class _CadMatcher:
    codes = {"cadastral_number": {"name": "Кадастровый номер ЗУ/ОКС", "unit": "—"}}

    def match(self, name):
        return "cadastral_number", False


def test_cadastral_number_not_page_number():
    """Числовой парсер строки не должен выдавать номер страницы за кадастр."""
    text = "Кадастровый номер земельного участка: 77:01:0002022\n117.0 —"
    rows = _rows_for_page(text, _CadMatcher())
    vals = [r["value"] for r in rows if r["field_code"] == "cadastral_number"]
    assert "77:01:0002022" in vals
    assert 117.0 not in vals and "117" not in vals


def test_catalog_markdown_complete():
    cat = load_catalog()
    assert len(cat) >= 300
    assert cat["total_area"]["status"] == "О"
    assert "Н" in cat["total_area"]["applies"]
    assert "5" in cat["electricity_consumption_total"]["sections"]
