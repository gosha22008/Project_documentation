# -*- coding: utf-8 -*-
"""Проверки поиска/резолвера дашборда (без БД): кадастр и источник ТЭП."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ui.dashboard_server import _cad_digits, _extract_cadastrals, _xml_snippet_html


def test_extract_cadastrals_colon_form():
    q = "общая площадь земельного участка 77:03:0007004:1003 по проекту"
    assert _extract_cadastrals(q) == ["77:03:0007004:1003"]


def test_extract_cadastrals_known_forms():
    assert _extract_cadastrals("ЖК 77:01:0002022:117") == ["77:01:0002022:117"]
    assert _extract_cadastrals("завод 77:16:0060101:341") == ["77:16:0060101:341"]


def test_cad_digits_compare():
    assert _cad_digits("77:03:0007004:1003") == _cad_digits("770300070041003")


def test_xml_snippet_falls_back_to_value():
    xml = (
        "<x>"
        "<TEI><Name>Площадь участка</Name><Measure>м²</Measure><Value>12345</Value></TEI>"
        "<TEI><Name>Площадь земельного участка  в границах ГПЗУ</Name>"
        "<Measure>м²</Measure><Value>50100</Value></TEI>"
        "</x>"
    )
    # имя из каталога не совпадает дословно — выручает совпадение по значению
    html = _xml_snippet_html("doc.xml", xml, "Площадь земельного участка (га)", value="50100")
    assert "открыть весь файл XML" in html
    mark = html.split("<mark>", 1)[1].split("</mark>", 1)[0]
    assert "в границах ГПЗУ" in mark and "50100" in mark


def test_xml_snippet_float_value_matches_int():
    xml = ("<x><TEI><Name>Площадь покрытий</Name><Measure>м²</Measure>"
           "<Value>1174</Value></TEI></x>")
    html = _xml_snippet_html("d.xml", xml, "Площадь покрытий", value=1174.0)
    mark = html.split("<mark>", 1)[1].split("</mark>", 1)[0]
    assert "1174" in mark
