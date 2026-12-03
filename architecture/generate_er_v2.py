# -*- coding: utf-8 -*-
"""Генерация ER-схемы v2 (drawio): 10 таблиц + новые поля ТЭП/каталога."""
from pathlib import Path
from xml.sax.saxutils import escape

TABLES = [
    ("projects", 40, 40, [
        "id uuid PK", "owner_org text", "name text", "code text UNIQUE",
        "oks_type text CHECK", "attributes jsonb  ← oks_kind", "created_at timestamptz"]),
    ("buildings", 40, 260, [
        "id uuid PK", "project_id uuid FK", "parent_building_id uuid FK",
        "stilobate_id uuid", "stage_id uuid FK", "kind text", "floors_count int", "height_m numeric"]),
    ("stages", 40, 470, [
        "id uuid PK", "project_id uuid FK", "stilobate_id uuid UNIQUE", "name text"]),
    ("entrances", 40, 650, [
        "id uuid PK", "building_id uuid FK", "name text", "attributes jsonb"]),
    ("documents", 400, 40, [
        "id uuid PK", "project_id uuid FK", "code text", "title text",
        "doc_type text", "section_code text  ← раздел ПД", "current_version_id uuid"]),
    ("document_versions", 400, 280, [
        "id uuid PK", "document_id uuid FK", "project_id uuid FK",
        "version_number int", "status text", "file_path text", "source_kind text"]),
    ("tec_fields", 760, 240, [
        "id uuid PK", "document_version_id uuid FK", "project_id uuid FK",
        "field_code text FK → catalog", "field_data jsonb", "confidence numeric",
        "section_code text  ← NEW", "raw_name text  ← NEW", "needs_review bool"]),
    ("tec_field_catalog", 1120, 40, [
        "field_code text PK", "field_name text", "field_group text (…, custom)",
        "unit text", "value_type text", "status text  ← NEW (О/У/Р/С)",
        "oks_types text[]  ← NEW", "pd_sections text[]  ← NEW", "norm_ref text"]),
    ("tec_field_variants", 1120, 360, [
        "id uuid PK", "tec_field_id uuid FK", "variant_data jsonb", "confidence numeric"]),
    ("tec_field_history", 760, 640, [
        "id uuid PK", "tec_field_id uuid FK", "project_id uuid FK",
        "operation text", "old_data jsonb", "new_data jsonb", "changed_at timestamptz"]),
]

EDGES = [
    ("projects", "documents", "1:N"),
    ("projects", "buildings", "1:N"),
    ("projects", "stages", "1:N"),
    ("buildings", "stages", "N:1"),
    ("buildings", "entrances", "1:N"),
    ("documents", "document_versions", "1:N"),
    ("document_versions", "tec_fields", "1:N"),
    ("tec_field_catalog", "tec_fields", "1:N код"),
    ("tec_fields", "tec_field_variants", "1:N"),
    ("tec_fields", "tec_field_history", "1:N"),
]

POS = {name: (x, y) for name, x, y, _ in TABLES}
CELLS = []
for name, x, y, cols in TABLES:
    body = "&lt;br&gt;".join(escape(c) for c in cols)
    h = 34 + 18 * len(cols)
    CELLS.append(
        f'<mxCell id="t_{name}" value="&lt;b&gt;{escape(name)}&lt;/b&gt;&lt;br&gt;{body}" '
        f'style="rounded=0;whiteSpace=wrap;html=1;align=left;verticalAlign=top;spacing=4;'
        f'fillColor=#dae8fc;strokeColor=#6c8ebf;fontSize=11;" vertex="1" parent="1">'
        f'<mxGeometry x="{x}" y="{y}" width="300" height="{h}" as="geometry"/></mxCell>')
for i, (a, b, label) in enumerate(EDGES):
    CELLS.append(
        f'<mxCell id="e{i}" value="{escape(label)}" style="edgeStyle=orthogonalEdgeStyle;rounded=0;'
        f'html=1;endArrow=ERmany;startArrow=ERone;strokeColor=#666666;" edge="1" parent="1" '
        f'source="t_{a}" target="t_{b}"><mxGeometry relative="1" as="geometry"/></mxCell>')

xml = f'''<mxfile host="app.diagrams.net" modified="2026-12-02T18:30:00.000Z" agent="Kilo" version="24.0.0">
  <diagram id="er_full_v2" name="ER v2 — ТЭП и разделы ПД">
    <mxGraphModel dx="1400" dy="900" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" fold="1" page="1" pageScale="1" pageWidth="1600" pageHeight="1100" math="0" shadow="0">
      <root>
        <mxCell id="0"/>
        <mxCell id="1" parent="0"/>
        {chr(10).join('        ' + c for c in CELLS)}
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
'''
out = Path(__file__).with_name("er_full_v2.drawio")
out.write_text(xml, encoding="utf-8")
print("written", out, len(xml), "bytes")
