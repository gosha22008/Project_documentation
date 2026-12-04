# -*- coding: utf-8 -*-
"""ER-схема v3 (drawio): актуальная схема БД по живому PostgreSQL (02.12.2026).

12 таблиц (10 канонических + rag_chunks + журнал), все ключевые поля из
information_schema, кластеры: иерархия / документы / ТЭП / RAG.
Генератор идёт в репозитории, чтобы схему можно было пересобрать командой:
    py architecture/generate_er_v3.py
"""
from pathlib import Path
from xml.sax.saxutils import escape

# (имя, x, y, [поля])  h = 34 + 18*len(cols)
TABLES = [
    ("projects", 60, 90, [
        "id uuid PK", "owner_org text", "access_level text",
        "name text", "code text UQ", "oks_type text",
        "fno_group_code text", "fno_classification jsonb",
        "lifecycle_phase text", "location jsonb", "attributes jsonb",
        "created_by uuid", "created_at timestamptz", "updated_at timestamptz"]),
    ("buildings", 60, 430, [
        "id uuid PK", "project_id uuid FK", "parent_building_id uuid FK↑",
        "stilobate_id uuid FK↑", "stage_id uuid FK", "kind text",
        "name text", "code text", "floors_count int", "height_m numeric",
        "attributes jsonb", "created_at timestamptz", "updated_at timestamptz"]),
    ("stages", 60, 760, [
        "id uuid PK", "project_id uuid FK", "stilobate_id uuid FK UQ",
        "name text", "stage_number int", "status text",
        "start_date date", "end_date date", "attributes jsonb",
        "created_at timestamptz", "updated_at timestamptz"]),
    ("entrances", 60, 1030, [
        "id uuid PK", "building_id uuid FK", "entrance_number int",
        "name text", "floors_count int", "apartments_count int",
        "lifts_count int", "attributes jsonb",
        "created_at timestamptz", "updated_at timestamptz"]),
    ("documents", 520, 90, [
        "id uuid PK", "project_id uuid FK", "building_id uuid FK",
        "stage_id uuid FK", "code text", "title text", "doc_type text",
        "section_code text", "fno_group_code text",
        "current_version_id uuid FK", "attributes jsonb",
        "created_at timestamptz", "updated_at timestamptz"]),
    ("document_versions", 520, 430, [
        "id uuid PK", "document_id uuid FK", "project_id uuid FK",
        "building_id uuid FK", "stage_id uuid FK", "version_number int",
        "version_label text", "parent_version_id uuid FK↑", "status text",
        "lifecycle_phase text", "change_reason text", "file_path text",
        "file_hash text", "file_size bigint", "mime_type text",
        "source_kind text", "valid_from timestamptz", "valid_to timestamptz",
        "created_by uuid", "approved_at timestamptz", "approved_by uuid",
        "metadata jsonb", "created_at timestamptz"]),
    ("tec_field_catalog", 1040, 90, [
        "field_code text PK", "field_name text", "field_group text",
        "unit text", "value_type text", "fno_groups text[]",
        "norm_ref text", "description text", "status text (О/У/Р/С)",
        "oks_types text[]", "pd_sections text[]", "created_at timestamptz"]),
    ("tec_fields", 1040, 420, [
        "id uuid PK", "document_version_id uuid FK", "project_id uuid FK",
        "building_id uuid FK", "stage_id uuid FK", "entrance_id uuid FK",
        "field_code text FK", "field_group text", "field_data jsonb",
        "value_type text", "unit text", "confidence numeric",
        "extraction_method text", "source_page int", "source_fragment text",
        "source_bbox jsonb", "needs_review bool", "review_status text",
        "reviewed_by uuid", "reviewed_at timestamptz",
        "embedding vector(1024)", "extraction_run_id uuid",
        "section_code text", "raw_name text",
        "created_at timestamptz", "updated_at timestamptz"]),
    ("tec_field_variants", 1600, 420, [
        "id uuid PK", "tec_field_id uuid FK", "variant_index smallint",
        "value jsonb", "confidence numeric", "extraction_method text",
        "source_document_version_id uuid FK", "source_page int",
        "source_fragment text", "source_bbox jsonb", "model_name text",
        "prompt_version text", "is_selected bool", "created_at timestamptz"]),
    ("tec_field_history", 1600, 780, [
        "id bigserial PK", "tec_field_id uuid (без FK, журнал)",
        "document_version_id uuid (без FK)", "project_id uuid",
        "field_code text", "operation text", "old_data jsonb", "new_data jsonb",
        "changed_fields text[]", "old_confidence numeric", "new_confidence numeric",
        "actor_id uuid", "actor_type text", "change_source text",
        "comment text", "changed_at timestamptz"]),
    ("rag_chunks", 2160, 90, [
        "id text PK (sha1)", "doc_key text (путь ПД)",
        "doc_type text (pdf_page/tep_field/xml)", "project text",
        "page int", "pages jsonb", "field_code text", "field_value jsonb",
        "chunk_text text", "embedding vector(1024)",
        "section_code text", "section_status text", "section_source text",
        "page_sections jsonb", "created_at timestamptz"]),
]

# (source_table, target_table, label, kind)  kind: main | self | logical
EDGES = [
    ("projects", "buildings", "1:N", "main"),
    ("projects", "stages", "1:N", "main"),
    ("projects", "documents", "1:N", "main"),
    ("buildings", "entrances", "1:N", "main"),
    ("buildings", "buildings", "parent (self)", "self"),
    ("buildings", "buildings", "stilobate (self)", "self2"),
    ("stages", "buildings", "стилобат→этап", "stage"),
    ("documents", "document_versions", "1:N", "main"),
    ("documents", "document_versions", "current_version", "current"),
    ("document_versions", "document_versions", "parent (self)", "self"),
    ("document_versions", "tec_fields", "1:N", "main"),
    ("tec_field_catalog", "tec_fields", "1:N код", "main"),
    ("tec_fields", "tec_field_variants", "1:N", "main"),
    ("tec_fields", "tec_field_history", "1:N аудит", "main"),
    ("projects", "rag_chunks", "code (логическая)", "logical"),
    ("documents", "rag_chunks", "doc_key (логическая)", "logical"),
]

CLUSTERS = [
    ("ИЕРАРХИЯ\nпроект → строение/секция → этап → подъезд", 40, 40, 460, 1220, "#e3f2fd", "#1976d2"),
    ("ДОКУМЕНТЫ\nкарточка + версии v1…vN", 500, 40, 460, 1220, "#e8f5e9", "#388e3c"),
    ("ТЭП\nкаталог кодов + значения + варианты + аудит", 1020, 40, 1040, 1220, "#fff3e0", "#ef6c00"),
    ("RAG\nпоисковые чанки (текст + вектор)", 2140, 40, 460, 460, "#f3e5f5", "#7b1fa2"),
]

POS = {name: (x, y) for name, x, y, _ in TABLES}
CELLS = []

# кластерные подложки
for i, (label, x, y, w, h, fill, stroke) in enumerate(CLUSTERS):
    CELLS.append(
        f'<mxCell id="c{i}" value="{escape(label)}" '
        f'style="rounded=1;whiteSpace=wrap;html=1;align=left;verticalAlign=top;spacing=8;'
        f'fillColor={fill};strokeColor={stroke};dashed=1;fontStyle=1;fontSize=14;" '
        f'vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')

for name, x, y, cols in TABLES:
    body = "&lt;br&gt;".join(escape(c) for c in cols)
    h = 34 + 18 * len(cols)
    CELLS.append(
        f'<mxCell id="t_{name}" value="&lt;b&gt;{escape(name)}&lt;/b&gt;&lt;br&gt;{body}" '
        f'style="rounded=0;whiteSpace=wrap;html=1;align=left;verticalAlign=top;spacing=4;'
        f'fillColor=#ffffff;strokeColor=#455a64;fontSize=11;" vertex="1" parent="1">'
        f'<mxGeometry x="{x}" y="{y}" width="360" height="{h}" as="geometry"/></mxCell>')

STYLE = {
    "main": "endArrow=ERmany;startArrow=ERone;strokeColor=#37474f;",
    "self": "endArrow=ERmany;startArrow=ERone;strokeColor=#8e24aa;edgeStyle=orthogonalEdgeStyle;rounded=1;",
    "self2": "endArrow=ERmany;startArrow=ERone;strokeColor=#8e24aa;edgeStyle=orthogonalEdgeStyle;rounded=1;",
    "stage": "endArrow=ERone;startArrow=ERone;strokeColor=#00897b;dashed=1;",
    "current": "endArrow=ERone;startArrow=ERone;strokeColor=#c62828;dashed=1;",
    "logical": "endArrow=ERmany;startArrow=ERone;strokeColor=#6a1b9a;dashed=1;",
}
STYLE.update({"self2": "endArrow=ERmany;startArrow=ERone;strokeColor=#8e24aa;edgeStyle=orthogonalEdgeStyle;rounded=1;"})
for i, (a, b, label, kind) in enumerate(EDGES):
    CELLS.append(
        f'<mxCell id="e{i}" value="{escape(label)}" '
        f'style="edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;{STYLE[kind]}fontSize=10;" '
        f'edge="1" parent="1" source="t_{a}" target="t_{b}">'
        f'<mxGeometry relative="1" as="geometry"/></mxCell>')

# легенда
legend = (
    "&lt;b&gt;Легенда&lt;/b&gt;&lt;br&gt;"
    "PK — первичный ключ&lt;br&gt;FK — внешний ключ&lt;br&gt;"
    "↑ — ссылка на эту же таблицу (self-FK)&lt;br&gt;"
    "UQ — уникальное ограничение&lt;br&gt;"
    "vector(1024) — эмбеддинг BGE-M3 (pgvector, HNSW)&lt;br&gt;"
    "пунктир — триггерная/логическая связь"
)
CELLS.append(
    f'<mxCell id="legend" value="{legend}" '
    f'style="rounded=1;whiteSpace=wrap;html=1;align=left;verticalAlign=top;spacing=8;'
    f'fillColor=#fffde7;strokeColor=#f9a825;fontSize=11;" vertex="1" parent="1">'
    f'<mxGeometry x="2160" y="600" width="420" height="180" as="geometry"/></mxCell>')

xml = f'''<mxfile host="app.diagrams.net" modified="2026-12-03T14:00:00.000Z" agent="Kilo" version="24.0.0">
  <diagram id="er_full_v3" name="ER v3 — актуальная схема БД">
    <mxGraphModel dx="1600" dy="950" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" fold="1" page="1" pageScale="1" pageWidth="2660" pageHeight="1340" math="0" shadow="0">
      <root>
        <mxCell id="0"/>
        <mxCell id="1" parent="0"/>
        {chr(10).join('        ' + c for c in CELLS)}
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
'''
out = Path(__file__).with_name("er_full_v3.drawio")
out.write_text(xml, encoding="utf-8")
print("written", out, len(xml), "bytes")
