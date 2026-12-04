# -*- coding: utf-8 -*-
"""Схема архитектуры БД и размещения компонентов (drawio, задача 1).

Два листа:
  1) «Размещение компонентов» — источники, ETL, кэши, БД (dev/prod), embeddings, UI.
  2) «Поток данных» — порядок прохождения документа до ТЭП и RAG.

Пересборка: py architecture/generate_deployment.py
"""
from pathlib import Path
from xml.sax.saxutils import escape

W, H = 150, 64


def box(cid, label, x, y, w=W, h=H, fill="#ffffff", stroke="#455a64", fs=12, bold=False, dashed=False):
    st = (f"rounded=1;whiteSpace=wrap;html=1;align=center;verticalAlign=middle;spacing=6;"
          f"fillColor={fill};strokeColor={stroke};fontSize={fs};"
          f"{'dashed=1;' if dashed else ''}{'fontStyle=1;' if bold else ''}")
    return (f'<mxCell id="{cid}" value="{escape(label)}" style="{st}" vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')


def lane(cid, label, x, y, w, h, fill, stroke):
    return (f'<mxCell id="{cid}" value="{escape(label)}" '
            f'style="rounded=0;whiteSpace=wrap;html=1;align=left;verticalAlign=top;spacing=8;'
            f'fillColor={fill};strokeColor={stroke};dashed=1;fontStyle=1;fontSize=14;" '
            f'vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')


def edge(cid, a, b, label="", dashed=False, color="#37474f"):
    st = f"edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;startArrow=none;strokeColor={color};fontSize=10;"
    if dashed:
        st += "dashed=1;"
    return (f'<mxCell id="{cid}" value="{escape(label)}" style="{st}" edge="1" parent="1" '
            f'source="{a}" target="{b}"><mxGeometry relative="1" as="geometry"/></mxCell>')


# ---------- Лист 1: размещение ----------
p1 = []
p1.append(lane("l1", "ИСТОЧНИКИ\n(файловый сервер, только чтение)", 40, 40, 320, 640, "#eceff1", "#607d8b"))
p1.append(box("src_docs", "Documents/<проект>/\nоригиналы ПД: PDF, XML, сканы", 80, 110, 240, 90, "#ffffff", "#607d8b", 12, True))
p1.append(box("src_load", "Загрузка проекта\n/api/upload → Documents/", 80, 260, 240, 90, "#ffffff", "#607d8b"))

p1.append(lane("l2", "ETL-ХОСТ (python)\nидемпотентный конвейер", 400, 40, 360, 900, "#e8f5e9", "#388e3c"))
etl = [
    ("etl_pdf", "pdf_etl\nтекст + таблицы (PyMuPDF)", 440, 110),
    ("etl_ocr", "ocr_etl\nRapidOCR (сканы)", 440, 210),
    ("etl_vlm", "vlm_etl\nописания чертежей", 440, 310),
    ("etl_tep", "pdf_tep / tep_extract\nТЭП + bbox", 440, 410),
    ("etl_rag", "rag_build\nчанки + эмбеддинги", 440, 510),
    ("etl_load", "load_schema / load_hierarchy\nзагрузка в целевую схему", 440, 610),
    ("etl_audit", "storage_audit\nаудит сирот", 440, 710),
    ("etl_oks", "oks_type / section_classify\nвид ОКС + раздел ПД", 440, 810),
]
for cid, label, x, y in etl:
    p1.append(box(cid, label, x, y, 280, 80, "#ffffff", "#388e3c"))

p1.append(lane("l3", "ФАЙЛОВЫЙ КЭШ (data/processed/etl_output)\nпересоздаваемый", 800, 40, 340, 500, "#fff3e0", "#ef6c00"))
cache = [
    ("c_pdf", "pdf/{results,images}\n+ manifest.json (sha1)", 840, 110),
    ("c_ocr", "ocr/<doc_id>/page_N.ocr.json", 840, 240),
    ("c_vlm", "vlm/<doc_id>/*.vlm.json", 840, 360),
]
for cid, label, x, y in cache:
    p1.append(box(cid, label, x, y, 260, 80, "#ffffff", "#ef6c00"))
p1.append(box("c_tmp", "временные / scratch\n(можно удалять)", 840, 440, 260, 70, "#ffffff", "#ef6c00", 11, False, True))

p1.append(lane("l4", "СУБД PostgreSQL 16 + pgvector\nсхема public", 1180, 40, 520, 900, "#e3f2fd", "#1565c0"))
p1.append(box("db_dev", "DEV: Docker pd-pg-test\nlocalhost:55432 / pdtest\nPG16 + pgvector", 1220, 110, 440, 90, "#ffffff", "#1565c0", 12, True))
p1.append(box("db_prod", "PROD: Supabase / managed PG\nте же миграции 01→04\n(развёртывание — следующий шаг)", 1220, 240, 440, 90, "#ffffff", "#1565c0", 12))
p1.append(box("db_t01", "01_schema.sql\n10 таблиц, индексы, RLS, каталог", 1220, 380, 210, 70, "#ffffff", "#1565c0", 11))
p1.append(box("db_t02", "02_versioning\nверсии + diff (демо)", 1450, 380, 210, 70, "#ffffff", "#1565c0", 11))
p1.append(box("db_t03", "03_fixes / 04_fixes\nцелостность связей", 1220, 470, 210, 70, "#ffffff", "#1565c0", 11))
p1.append(box("db_t04", "05_tep_sections / 06_page_sections\nразделы ПД", 1450, 470, 210, 70, "#ffffff", "#1565c0", 11))
p1.append(box("db_rag", "rag_chunks\nтекст + field_value + вектор", 1220, 600, 440, 80, "#ffffff", "#1565c0", 12, True))
p1.append(box("db_tec", "целевая схема\nprojects…tec_fields (+view)", 1220, 710, 440, 80, "#ffffff", "#1565c0", 12, True))
p1.append(box("db_env", "подключение только через env\nPD_DB_HOST/PORT/NAME/USER/PASSWORD", 1220, 820, 440, 60, "#fffde7", "#f9a825", 10))

p1.append(lane("l5", "СЕРВИСЫ", 1740, 40, 340, 500, "#f3e5f5", "#7b1fa2"))
p1.append(box("svc_embed", "BGE-M3 embeddings\nPD_EMBED_API (HTTP)", 1780, 110, 260, 80, "#ffffff", "#7b1fa2", 12, True))
p1.append(box("svc_ui", "UI-дашборд\ndashboard_server :8765", 1780, 230, 260, 80, "#ffffff", "#7b1fa2", 12))
p1.append(box("svc_bench", "A/B-стенд (опц.)\nstage/bench :8790", 1780, 350, 260, 80, "#ffffff", "#7b1fa2", 11))
p1.append(box("svc_vlm_api", "LLM/VLM API\n(VLM_API_URL)", 1780, 460, 260, 70, "#ffffff", "#7b1fa2", 11))

p1.append(edge("a1", "src_docs", "etl_pdf", "чтение"))
p1.append(edge("a2", "etl_pdf", "c_pdf", "markdown+manifest"))
p1.append(edge("a3", "etl_ocr", "c_ocr", "OCR-кэш"))
p1.append(edge("a4", "etl_vlm", "c_vlm", "VLM-кэш"))
p1.append(edge("a5", "c_ocr", "etl_tep", "", True))
p1.append(edge("a6", "etl_tep", "etl_rag", "поле+bbox"))
p1.append(edge("a7", "etl_rag", "db_rag", "upsert чанков"))
p1.append(edge("a8", "etl_tep", "db_tec", "ТЭП", True))
p1.append(edge("a9", "etl_load", "db_tec", "upsert", True))
p1.append(edge("a10", "etl_rag", "svc_embed", "эмбеддинги", True, "#7b1fa2"))
p1.append(edge("a11", "db_rag", "svc_ui", "RAG-поиск", True, "#7b1fa2"))
p1.append(edge("a12", "etl_vlm", "svc_vlm_api", "", True, "#7b1fa2"))
p1.append(edge("a13", "db_dev", "db_prod", "миграции 01→04", True, "#1565c0"))

# ---------- Лист 2: поток данных ----------
p2 = []
flow = [
    ("f0", "Оригинал ПД\n(PDF/XML/скан)", 60, 60, "#eceff1", "#607d8b"),
    ("f1", "pdf_etl\nтекст + таблицы", 280, 60, "#e8f5e9", "#388e3c"),
    ("f2", "ocr_etl\nсканы → текст", 500, 60, "#e8f5e9", "#388e3c"),
    ("f3", "vlm_etl\nчертежи → описание", 720, 60, "#e8f5e9", "#388e3c"),
    ("f4", "rag_build\nчанки + эмбеддинги", 940, 60, "#e8f5e9", "#388e3c"),
    ("f5", "rag_chunks\n(БД)", 1160, 60, "#e3f2fd", "#1565c0"),
    ("f6", "pdf_tep / tep_extract\nТЭП + раздел + bbox", 940, 240, "#fff3e0", "#ef6c00"),
    ("f7", "kanon каталога\nсопоставление кодов", 720, 240, "#fff3e0", "#ef6c00"),
    ("f8", "load_schema / load_hierarchy\nцелевая схема", 500, 240, "#e3f2fd", "#1565c0"),
    ("f9", "tec_fields + tec_field_catalog\n(БД)", 280, 240, "#e3f2fd", "#1565c0"),
    ("f10", "UI-дашборд / RAG-ответ\nсо ссылкой на лист+bbox", 60, 240, "#f3e5f5", "#7b1fa2"),
]
for cid, label, x, y, fill, stroke in flow:
    p2.append(box(cid, label, x, y, 190, 90, fill, stroke, 12, True))
pairs = [("f0", "f1"), ("f0", "f2"), ("f0", "f3"), ("f1", "f4"), ("f2", "f4"),
         ("f3", "f4"), ("f4", "f5"), ("f1", "f6"), ("f2", "f6"), ("f6", "f7"),
         ("f7", "f8"), ("f8", "f9"), ("f5", "f10"), ("f9", "f10")]
for i, (a, b) in enumerate(pairs):
    p2.append(edge(f"fa{i}", a, b))
p2.append(box("fnote", "Порядок: pdf_etl → ocr_etl → vlm_etl → pdf_tep(+backfill) → rag_build → load_schema/load_hierarchy.\n"
                       "Повторный прогон идемпотентен: кэш по content-key, upsert по id/FK.",
              60, 400, 1290, 70, "#fffde7", "#f9a825", 12))


def sheet(diag_id, name, cells, pw, ph):
    return (f'  <diagram id="{diag_id}" name="{escape(name)}">\n'
            f'    <mxGraphModel dx="1500" dy="900" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" fold="1" '
            f'page="1" pageScale="1" pageWidth="{pw}" pageHeight="{ph}" math="0" shadow="0">\n'
            f'      <root>\n        <mxCell id="0"/>\n        <mxCell id="1" parent="0"/>\n        '
            + chr(10).join('        ' + c for c in cells)
            + '\n      </root>\n    </mxGraphModel>\n  </diagram>\n')


xml = ('<mxfile host="app.diagrams.net" modified="2026-12-03T14:00:00.000Z" agent="Kilo" version="24.0.0">\n'
       + sheet("deploy", "1. Размещение компонентов", p1, 2140, 1000)
       + sheet("flow", "2. Поток данных", p2, 1400, 620)
       + '</mxfile>\n')
out = Path(__file__).with_name("deployment_components.drawio")
out.write_text(xml, encoding="utf-8")
print("written", out, len(xml), "bytes")
