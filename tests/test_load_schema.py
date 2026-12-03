# -*- coding: utf-8 -*-
"""Чистые хелперы backfill'а целевой схемы (без БД)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from etl.load_schema import (
    _bbox, _conf, _doc_type, _method, _project_code, _rel_doc, _source_kind,
)


def test_project_code():
    assert _project_code("РНС_IH8568-12-0001-000_..._ПД") == "IH8568"
    assert _project_code("Прочее") == "OTHER"


def test_rel_doc():
    assert _rel_doc("Documents/Proj/Раздел 1/a.xml") == "Раздел 1/a.xml"


def test_doc_type_and_kind():
    assert _doc_type("Documents/P/Заключение экспертизы/x_signature.xml") == "expertise_conclusion"
    assert _doc_type("Documents/P/Раздел 2/plan.pdf") == "pd_section"
    assert _source_kind("a.xml") == "xml"
    assert _source_kind("b.PDF") == "pdf"
    assert _method("a.xml") == "xml_parser"


def test_conf_clamped():
    assert _conf({"confidence": 0.82}) == 0.82
    assert _conf({"confidence": 2}) == 1.0
    assert _conf({}) == 0.5


def test_bbox_extraction():
    assert _bbox({"bbox": [1.2, 3.4, 5.6, 7.8]}) == [1.2, 3.4, 5.6, 7.8]
    assert _bbox({"items": [{"bbox": [2, 3, 4, 5]}, {"bbox": [9, 9, 9, 9]}]}) == [2.0, 3.0, 4.0, 5.0]
    assert _bbox({}) is None
    assert _bbox({"bbox": [1, 2, 3]}) is None
    assert _bbox(None) is None
