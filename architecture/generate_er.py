"""Генератор ER-диаграммы draw.io (2 листа) для схемы Supabase.

Запуск: py generate_er.py
Результат: er_model.drawio (рядом со скриптом).
"""
from pathlib import Path
import xml.etree.ElementTree as ET

OUT = Path(__file__).with_name("er_model.drawio")

PALETTE = {
    "hier": ("#dae8fc", "#6c8ebf"),
    "docs": ("#d5e8d4", "#82b366"),
    "stilobate": ("#f8cecc", "#b85450"),
    "versions": ("#e1d5e7", "#9673a6"),
    "tec": ("#fff2cc", "#d6b656"),
    "audit": ("#ffe6cc", "#d79b00"),
}


def table_style(color: str) -> str:
    fill, stroke = PALETTE[color]
    return (
        "rounded=0;whiteSpace=wrap;html=1;"
        f"fillColor={fill};strokeColor={stroke};"
        "fontSize=11;align=left;verticalAlign=top;spacingLeft=8;spacingTop=6;"
    )


def edge_style() -> str:
    return (
        "edgeStyle=orthogonalEdgeStyle;rounded=0;orthogonalLoop=1;"
        "jettySize=auto;html=1;endArrow=block;endFill=1;"
        "strokeColor=#6c8ebf;fontSize=10;"
    )


class Page:
    def __init__(self, root: ET.Element, name: str, page_id: str):
        self.diagram = ET.SubElement(root, "diagram", {"id": page_id, "name": name})
        model = ET.SubElement(
            self.diagram,
            "mxGraphModel",
            {
                "dx": "1600", "dy": "1200", "grid": "1", "gridSize": "10",
                "guides": "1", "tooltips": "1", "connect": "1", "arrows": "1",
                "fold": "1", "page": "1", "pageScale": "1",
                "pageWidth": "1800", "pageHeight": "1400",
            },
        )
        self.root = ET.SubElement(model, "root")
        ET.SubElement(self.root, "mxCell", {"id": "0"})
        ET.SubElement(self.root, "mxCell", {"id": "1", "parent": "0"})
        self.nodes: dict[str, str] = {}

    def title(self, cell_id: str, text: str, x: int = 40, y: int = 20, w: int = 1400, h: int = 40):
        c = ET.SubElement(
            self.root, "mxCell",
            {"id": cell_id, "value": f"<b>{text}</b>",
             "style": "text;html=1;fontSize=16;fontStyle=1;align=left;verticalAlign=middle;",
             "vertex": "1", "parent": "1"},
        )
        ET.SubElement(c, "mxGeometry", {"x": str(x), "y": str(y), "width": str(w), "height": str(h), "as": "geometry"})

    def table(self, key: str, title: str, fields: list[str], x: int, y: int,
              color: str = "hier", width: int = 300):
        body = "<br>".join(fields)
        value = f"<b>{title}</b><br>{body}"
        height = 28 + 16 * (len(fields) + 1)
        c = ET.SubElement(
            self.root, "mxCell",
            {"id": key, "value": value, "style": table_style(color),
             "vertex": "1", "parent": "1"},
        )
        ET.SubElement(c, "mxGeometry", {"x": str(x), "y": str(y), "width": str(width),
                                        "height": str(height), "as": "geometry"})
        self.nodes[key] = key

    def edge(self, key: str, src: str, dst: str, label: str,
             style_extra: str = ""):
        e = ET.SubElement(
            self.root, "mxCell",
            {"id": key, "style": edge_style() + style_extra,
             "edge": "1", "parent": "1", "source": src, "target": dst},
        )
        ET.SubElement(e, "mxGeometry", {"relative": "1", "as": "geometry"})
        if label:
            lab = ET.SubElement(
                e, "mxCell",
                {"id": f"{key}_label", "value": label,
                 "style": "edgeLabel;html=1;align=center;verticalAlign=middle;resizable=0;points=[];",
                 "vertex": "1", "connectable": "0", "parent": key},
            )
            ET.SubElement(lab, "mxGeometry", {"x": "-0.05", "relative": "1", "as": "geometry"})

    def note(self, key: str, text: str, x: int, y: int, w: int = 1400, h: int = 110,
             color: str = "tec"):
        fill, stroke = PALETTE[color]
        c = ET.SubElement(
            self.root, "mxCell",
            {"id": key, "value": text,
             "style": f"rounded=1;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};"
                      "fontSize=11;align=left;verticalAlign=top;spacingLeft=10;spacingTop=8;",
             "vertex": "1", "parent": "1"},
        )
        ET.SubElement(c, "mxGeometry", {"x": str(x), "y": str(y), "width": str(w), "height": str(h), "as": "geometry"})


def build() -> ET.ElementTree:
    mxfile = ET.Element("mxfile", {"host": "app.diagrams.net", "version": "24.0.0"})

    # ---------------- Лист 1: иерархия + версии ----------------
    p1 = Page(mxfile, "Иерархия + версии", "page_hierarchy")
    p1.title("t1", "Supabase: иерархия ОКС и версионность ПД (проектирование → экспертиза → стройка → ввод)")

    p1.table("projects", "projects — проект", [
        "id uuid [PK]",
        "owner_org text",
        "access_level text",
        "code text [UQ]",
        "name text",
        "oks_type text",
        "fno_group_code text",
        "lifecycle_phase text",
        "attributes jsonb",
    ], 40, 100)

    p1.table("buildings", "buildings — ОКС/секция/линейный", [
        "id uuid [PK]",
        "project_id uuid [FK]",
        "parent_building_id uuid [FK]",
        "stilobate_id uuid [FK → buildings]",
        "stage_id uuid [FK → stages]",
        "kind text (stilobate/section/…)",
        "name text",
        "code text [UQ в проекте]",
        "floors_count int",
        "height_m numeric",
        "attributes jsonb",
    ], 380, 100, color="hier")

    p1.table("stages", "stages — этап строительства", [
        "id uuid [PK]",
        "project_id uuid [FK]",
        "stilobate_id uuid [FK → buildings]",
        "name text",
        "stage_number int [UQ в проекте]",
        "status text",
        "start_date / end_date date",
        "attributes jsonb",
    ], 720, 100, color="hier")

    p1.table("entrances", "entrances — подъезды/помещения", [
        "id uuid [PK]",
        "building_id uuid [FK]",
        "entrance_number int",
        "floors_count int",
        "apartments_count int",
        "lifts_count int",
        "attributes jsonb (лифты по типам)",
    ], 1060, 100, color="hier")

    p1.table("stilobate", "buildings (kind = stilobate)", [
        "id uuid [PK]",
        "project_id uuid [FK]",
        "kind = 'stilobate'",
        "name text",
        "floors_count int",
        "height_m numeric",
        "→ на него ссылаются секции",
        "→ stages.stilobate_id",
    ], 1060, 520, color="stilobate")

    p1.table("documents", "documents — карточка документа", [
        "id uuid [PK]",
        "project_id uuid [FK]",
        "building_id uuid [FK]",
        "stage_id uuid [FK]",
        "code text (шифр) [UQ в проекте]",
        "title text",
        "doc_type text",
        "section_code text (АР/КР/…)",
        "current_version_id uuid [FK]",
        "attributes jsonb",
    ], 40, 560, color="docs")

    p1.table("document_versions", "document_versions — версии ПД", [
        "id uuid [PK]",
        "document_id uuid [FK]",
        "project_id uuid [FK] (денорм.)",
        "building_id uuid [FK]",
        "stage_id uuid [FK]",
        "version_number int [UQ с document_id]",
        "version_label text (v1, v2…)",
        "parent_version_id uuid [FK → self]",
        "status text (draft/on_expertise/approved/archive/superseded)",
        "lifecycle_phase text",
        "change_reason text",
        "file_path text (Storage)",
        "file_hash / mime_type",
        "valid_from / valid_to timestamptz",
        "created_by / approved_by uuid",
    ], 380, 560, color="versions", width=320)

    p1.edge("e_proj_build", "projects", "buildings", "1:N")
    p1.edge("e_proj_stage", "projects", "stages", "1:N")
    p1.edge("e_build_entr", "buildings", "entrances", "1:N")
    p1.edge("e_build_parent", "buildings", "buildings", "parent_building_id (секция в составе)",
            "exitX=1;exitY=0.8;entryX=1;entryY=0.6;")
    p1.edge("e_build_stage", "buildings", "stages", "stilobate_id → один этап",
            "exitX=0.5;exitY=0;entryX=0.5;entryY=1;")
    p1.edge("e_build_stilobate", "buildings", "stilobate", "stilobate_id",
            "exitX=1;exitY=0.15;entryX=0.5;entryY=0;dashed=1;")
    p1.edge("e_proj_doc", "projects", "documents", "1:N",
            "exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
    p1.edge("e_doc_versions", "documents", "document_versions", "1:N; current_version_id",
            "exitX=1;exitY=0.5;entryX=0;entryY=0.5;")
    p1.edge("e_ver_parent", "document_versions", "document_versions",
            "parent_version_id: v2 → v1",
            "exitX=1;exitY=0.85;entryX=1;entryY=0.65;")

    p1.note("n1",
           "<b>Стилобат.</b> Отдельной таблицы нет: строка buildings с kind='stilobate'. "
           "Секции ссылаются на неё через stilobate_id, этап — через stages.stilobate_id. "
           "Триггер проставляет stage_id всем строениям стилобата (один стилобат = один этап).<br>"
           "<b>Версии.</b> Документ = карточка (documents), выпуски = document_versions. "
            "Номер версии и parent_version_id ставит триггер; каждая новая версия автоматически "
            "становится current_version_id (отката нет — прошлые approved → superseded).<br>"
           "<b>Цвета:</b> синий — иерархия, зелёный — документы, фиолетовый — версии, красный — стилобат.",
           40, 1000, 1320, 130)

    # ---------------- Лист 2: поля ТЭП + аудит ----------------
    p2 = Page(mxfile, "Поля ТЭП + аудит", "page_tec")
    p2.title("t2", "Supabase: поля ТЭП (jsonb), варианты LLM и аудит правок")

    p2.table("catalog", "tec_field_catalog — справочник", [
        "field_code text [PK]",
        "field_name text",
        "field_group text",
        "unit text",
        "value_type text",
        "fno_groups text[]",
        "norm_ref text",
        "description text",
    ], 40, 100, color="tec")

    p2.table("fields", "tec_fields — значения ТЭП", [
        "id uuid [PK]",
        "document_version_id uuid [FK]",
        "project_id uuid [FK]",
        "building_id uuid [FK]",
        "stage_id uuid [FK]",
        "entrance_id uuid [FK]",
        "field_code text [FK → catalog]",
        "field_group text",
        "field_data jsonb (скаляр/массив/объект)",
        "confidence numeric(3,2)",
        "extraction_method text (llm/vlm/ocr/xml_parser/…)",
        "source_page / source_fragment",
        "needs_review bool",
        "review_status text",
        "embedding vector(1024)",
    ], 380, 100, color="tec", width=320)

    p2.table("variants", "tec_field_variants — варианты LLM", [
        "id uuid [PK]",
        "tec_field_id uuid [FK]",
        "variant_index smallint",
        "value jsonb",
        "confidence numeric(3,2)",
        "extraction_method text",
        "source_page / source_fragment",
        "model_name / prompt_version",
        "is_selected bool [UQ partial]",
    ], 760, 100, color="audit")

    p2.table("buildings_ctx", "buildings — цель атрибуции", [
        "id uuid [PK]",
        "project_id uuid [FK]",
        "name text",
        "floors_count int",
    ], 40, 560, color="hier", width=260)

    p2.table("versions_ctx", "document_versions — контекст", [
        "id uuid [PK]",
        "document_id uuid [FK]",
        "version_number int",
        "status text",
    ], 380, 560, color="versions")

    p2.table("history", "tec_field_history — аудит", [
        "id bigserial [PK]",
        "tec_field_id uuid (без FK — журнал переживает удаление поля)",
        "document_version_id uuid",
        "project_id uuid",
        "field_code text",
        "operation text (insert/update/…)",
        "old_data / new_data jsonb",
        "changed_fields text[]",
        "old/new_confidence numeric",
        "actor_id uuid / actor_type text",
        "change_source text (llm/vlm/ocr/xml_parser/…)",
        "changed_at timestamptz",
    ], 760, 560, color="audit", width=320)

    p2.table("entrances_ctx", "entrances — цель атрибуции", [
        "id uuid [PK]",
        "building_id uuid [FK]",
        "entrance_number int",
        "lifts_count int",
    ], 40, 760, color="hier", width=260)

    p2.edge("e_cat_fields", "catalog", "fields", "field_code (1:N)",
            "exitX=1;exitY=0.3;entryX=0;entryY=0.3;")
    p2.edge("e_ver_fields", "versions_ctx", "fields", "1:N",
            "exitX=0.5;exitY=0;entryX=0.5;entryY=1;")
    p2.edge("e_fields_var", "fields", "variants", "1:N (2–3 варианта)",
            "exitX=1;exitY=0.4;entryX=0;entryY=0.4;")
    p2.edge("e_fields_hist", "fields", "history", "1:N (append-only)",
            "exitX=1;exitY=0.8;entryX=0;entryY=0.3;")
    p2.edge("e_build_fields", "buildings_ctx", "fields", "building_id (уровень секции)",
            "exitX=1;exitY=0.3;entryX=0.2;entryY=1;")
    p2.edge("e_entr_fields", "entrances_ctx", "fields", "entrance_id (лифты по подъездам)",
            "exitX=1;exitY=0.5;entryX=0.2;entryY=1;dashed=1;")

    p2.note("n2",
           "<b>Почему так.</b> field_data = выбранное значение (jsonb; массивы допустимы: "
           "{'floors':[17,17,25]}, {'lifts':{'подъезд_1':2}}).<br>"
            "Варианты LLM = отдельные строки tec_field_variants с confidence, моделью и источником; "
            "выбор автоматический (max confidence) — вариант применяется к field_data и пишется в аудит.<br>"
            "История = append-only tec_field_history: кто (actor_id/actor_type), когда, что "
            "(old_data/new_data/changed_fields), из какого источника (change_source: llm/vlm/ocr/xml_parser/…).",
           380, 930, 1020, 140)

    return ET.ElementTree(mxfile)


def validate(tree: ET.ElementTree):
    root = tree.getroot()
    diagrams = root.findall("diagram")
    assert len(diagrams) == 2, f"ожидалось 2 листа, получено {len(diagrams)}"
    for d in diagrams:
        cells = d.findall(".//mxCell")
        ids = [c.get("id") for c in cells]
        assert len(ids) == len(set(ids)), f"дубли id на листе {d.get('name')}"
        idset = set(ids)
        for c in cells:
            if c.get("edge") == "1":
                assert c.get("source") in idset, f"edge {c.get('id')}: нет source"
                assert c.get("target") in idset, f"edge {c.get('id')}: нет target"
        print(f"OK лист '{d.get('name')}': {len(cells)} mxCell")


if __name__ == "__main__":
    tree = build()
    validate(tree)
    tree.write(OUT, encoding="UTF-8", xml_declaration=True)
    print(f"written {OUT} ({OUT.stat().st_size} bytes)")
    ET.parse(OUT)
    print("XML re-parse OK")
