# -*- coding: utf-8 -*-
"""Извлечение ТЭП из PDF-текста (etl.pdf_tep) + якорь page/sheet/bbox."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from etl.pdf_tep import (
    extract_teps_from_text,
    _page_text,
    _sheet_from_text,
    tep_chunk,
)


def test_land_area_from_pdf_text():
    text = ("6. Исходные данные для проектирования\n"
            "Земельный участок: 77:03:0007004:1003\n"
            "Общая площадь земельного участка – 50 876 кв.м.")
    got = {t["field_code"]: t for t in extract_teps_from_text(text, page=3)}
    assert "land_area_ha" in got
    assert got["land_area_ha"]["value"] == 50876.0
    assert got["land_area_ha"]["unit"] == "м²"
    assert got["land_area_ha"]["page"] == 3


def test_unit_strict_no_floor_leak():
    # баг был: «Площадь застройки 1836,07 м2 … Этажность 1» → build_area = 1 эт.
    text = ("Площадь застройки – 1836,07 м2. "
            "Общий строительный объём – 18776,2 м3. "
            "Этажность – 1. Высота здания – 59,15 м")
    got = {t["field_code"]: t for t in extract_teps_from_text(text, page=2)}
    assert got["build_area"]["value"] == 1836.07
    assert got["build_area"]["unit"] == "м²"
    assert got["construction_volume_total"]["value"] == 18776.2
    assert got["construction_volume_total"]["unit"] == "м³"
    assert got["floors_count"]["value"] == 1.0
    assert not got["floors_count"]["unit"].startswith("м")  # не «1 м»
    # с явной единицей
    g2 = {t["field_code"]: t for t in extract_teps_from_text("Количество этажей — 5 эт.", page=1)}
    assert g2["floors_count"]["value"] == 5.0
    assert g2["floors_count"]["unit"].startswith("эт")
    assert got["building_height"]["value"] == 59.15
    assert got["building_height"]["unit"] == "м"


def test_tep_carry_sheet_and_match():
    text = ("Лист 4 / 12\n"
            "Площадь застройки – 814,4 кв.м")
    got = {t["field_code"]: t for t in extract_teps_from_text(text, page=7)}
    t = got["build_area"]
    assert t["sheet"] == "4"          # «Лист 4 / 12» → лист 4
    assert t["match"] and "814,4" in t["match"]


def test_sheet_variants():
    assert _sheet_from_text("ЛИСТ 12 / 40. АР") == "12"
    assert _sheet_from_text("Л.3.") == "3"
    assert _sheet_from_text("лист 5 из 20") == "5"
    assert _sheet_from_text("строительный объём") is None


def test_tep_chunk_anchor_fields():
    t = {"field_code": "build_area", "field_name": "Площадь застройки",
         "value": 814.4, "unit": "м²", "items": None,
         "confidence": 0.85, "needs_review": False,
         "page": 2, "sheet": "4",
         "bbox": [10.0, 20.5, 90.2, 30.1]}
    c = tep_chunk("Documents/P/ПЗ.pdf", "P", t)
    fv = c["field_value"]
    assert fv["bbox"] == [10.0, 20.5, 90.2, 30.1]
    assert fv["sheet"] == "4"
    assert c["page"] == 2 and c["pages"] == [2]
    assert "стр. 2, лист 4" in c["chunk_text"]
    assert c["doc_key"] == "Documents/P/ПЗ.pdf"


def test_tep_chunk_cadastral_items_bbox():
    t = {"field_code": "cadastral_number", "field_name": "Кадастровый номер",
         "value": None, "unit": "",
         "items": [{"name": "Кадастровый номер (объект)", "value": "77:01:0002022:117",
                    "unit": "", "page": 1, "bbox": None}],
         "confidence": 0.9, "needs_review": False,
         "page": 1, "sheet": None, "bbox": [1.0, 2.0, 3.0, 4.0]}
    c = tep_chunk("Documents/P/x.pdf", "P", t)
    assert c["field_value"]["items"][0]["bbox"] == [1.0, 2.0, 3.0, 4.0]
    assert "77:01:0002022:117" in c["chunk_text"]


def test_page_text_ocr_fallback(tmp_path, monkeypatch):
    from etl import pdf_tep
    base = tmp_path / "ocr" / "d123"
    base.mkdir(parents=True)
    (base / "page_2.ocr.json").write_text(
        json.dumps({"text": "Площадь застройки – 814,4 кв.м"}), encoding="utf-8")
    monkeypatch.setattr(pdf_tep.etl_config, "ETL_OUTPUT_DIR", tmp_path)
    result = {"idempotency_key": "d123"}
    assert _page_text(2, "", result) == "Площадь застройки – 814,4 кв.м"
    # не-скан: markdown-текст приоритетен
    assert _page_text(2, "свой текст", result) == "свой текст"
    # кэша нет → None (не ошибка)
    assert _page_text(9, "", result) is None


def test_cadastral_labels_and_dedup():
    text = ("Земельный участок: 77:03:0007004:1003. "
            "Здание с кадастровым номером 77:03:0007004:1044. "
            "Повтор 77:03:0007004:1003.")
    got = {t["field_code"]: t for t in extract_teps_from_text(text, page=1)}
    items = got["cadastral_number"]["items"]
    values = [i["value"] for i in items]
    assert values.count("77:03:0007004:1003") == 1
    labels = {i["value"]: i["name"] for i in items}
    assert "земельный участок" in labels["77:03:0007004:1003"]
