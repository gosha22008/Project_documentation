# -*- coding: utf-8 -*-
"""Классификация страниц по разделам ПД + разметка чанков."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from etl.rag_build import pdf_pages_to_chunks
from etl.section_classify import classify_page

TEXT = "Текст страницы с достаточным количеством символов для чанка."


def _result(pages, head=""):
    return {"markdown": head, "pages": pages}


def _page(no, code=None, status="classified", source="document"):
    return {"page": no, "section_code": code,
            "section_label": "", "section_status": status, "section_source": source}


def test_folder_section_wins():
    r = classify_page("обычный текст", r"Documents\РНС_X\Раздел 5 _ИО\Раздел 5.2 _Водоснабжение_\a.pdf")
    assert r["section_code"] == "5"
    assert r["section_status"] == "classified"
    assert r["section_source"] == "document"


def test_folder_numbers_mapped_to_pp87():
    assert classify_page("", r"Documents\X\Раздел 10 _ТБЭ_\a.pdf")["section_code"] == "10.1"
    assert classify_page("", r"Documents\X\Раздел 11 _ОДИ_\a.pdf")["section_code"] == "10"
    assert classify_page("", r"Documents\X\Раздел 13 _Иная_\a.pdf")["section_code"] == "12"


def test_file_code_in_flat_pd_folder():
    assert classify_page("", "Documents/ПД/01-05-01-01-08 ИОС1.1 (3).pdf")["section_code"] == "5"
    assert classify_page("", "Documents/ПД/01-03-00-01-07 АР (8).pdf")["section_code"] == "3"


def test_page_title_fallback_when_path_unknown():
    r = classify_page("Раздел 9. Мероприятия по обеспечению пожарной безопасности", "scan.pdf")
    assert r["section_code"] == "9"
    assert r["section_source"] == "page"


def test_unclassified_is_marked():
    r = classify_page("Подпись руководителя", "Documents/Подписи/scan.pdf")
    assert r["section_code"] is None
    assert r["section_status"] == "unclassified"


def test_chunk_gets_section_mark():
    result = _result([_page(1, "5")], head=f"## Страница 1\n{TEXT}")
    chunks = pdf_pages_to_chunks(result, "Documents/РНС_X/Раздел 5 _ИО_/a.pdf")
    assert chunks[0]["section_code"] == "5"
    assert chunks[0]["section_status"] == "classified"
    assert chunks[0]["page_sections"]["1"]["section_code"] == "5"


def test_mixed_pages_marked_mixed():
    result = _result(
        [_page(1, "1"), _page(2, "2")],
        head=f"## Страница 1\n{TEXT}\n## Страница 2\n{TEXT}",
    )
    chunks = pdf_pages_to_chunks(result, "Documents/ПД/a.pdf")
    assert len(chunks) == 1
    assert chunks[0]["section_status"] == "mixed"
    assert chunks[0]["section_code"] is None
    assert chunks[0]["page_sections"]["1"]["section_code"] == "1"
    assert chunks[0]["page_sections"]["2"]["section_code"] == "2"
