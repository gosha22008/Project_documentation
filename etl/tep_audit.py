# -*- coding: utf-8 -*-
"""Аудит наличия ТЭП: вид ОКС -> требуемый перечень -> что реально есть.

Читает каталог `Каталог_ТЭП_по_разделам_ПД.md`, определяет вид ОКС по названию
проекта и заголовкам документов, затем сверяет требуемые коды с:
  * уже извлечёнными (`tec_fields` / `rag_chunks.field_code`);
  * упоминаниями в тексте RAG-чанков (оценка потенциала).
Пишет отчёт `agent/reports/tep_availability.md`.

Запуск:
  python -m etl.tep_audit
  python -m etl.tep_audit --write   # заполнить projects.oks_type (только unknown)
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import psycopg2

from etl.config import DB, PROJECT_ROOT
from etl.oks_type import detect_oks_kind, to_schema_oks_type
from etl.rag_search import SYNONYMS

CATALOG = PROJECT_ROOT / "Каталог_ТЭП_по_разделам_ПД.md"
REPORT = PROJECT_ROOT / "agent" / "reports" / "tep_availability.md"

STATUS_RANK = {"О": 4, "У": 3, "Р": 2, "С": 1}
GENERIC_TOKENS = {
    "стоимость", "мощность", "участка", "квартир", "этажей", "напряжение",
    "освещенность", "финансирование", "участок", "площадь", "объем", "здания",
    "количество", "материалы", "системы", "тип", "число", "прочие", "иные",
}
SECTION_ORDER = {str(i): i for i in range(1, 13)}
SECTION_ORDER["10.1"] = 10.5

# Дополнение к SYNONYMS из rag_search (короткие/типовые формулировки ПД).
EXTRA_SYNONYMS = {
    "vat_amount": ["ндс", "налог на добавленную стоимость"],
    "return_amounts": ["возвратные суммы"],
    "estimated_cost_equipment": ["сметная стоимость оборудования", "стоимость оборудования"],
    "estimated_cost_other": ["сметная стоимость прочих", "прочие затраты"],
    "estimated_cost_smr": ["сметная стоимость смр", "стоимость смр", "строительно монтажных работ"],
    "financing_amount": ["размер финансирования", "объем финансирования"],
    "designer_name": ["генеральный проектировщик", "генпроектировщик", "проектировщик"],
    "developer_name": ["застройщик", "технический заказчик"],
    "object_address": ["адрес", "местоположение"],
    "object_name": ["наименование объекта капитального строительства", "наименование объекта"],
    "land_area_ha": ["площадь земельного участка"],
    "nonresidential_area": ["площадь нежилых помещений", "нежилые помещения"],
    "nonresidential_premises_count": ["количество нежилых помещений"],
    "residential_premises_count": ["количество квартир", "количество жилых помещений"],
    "structural_system": ["конструктивная система", "конструктивная схема"],
    "foundation_type": ["тип фундамента", "фундамент"],
    "specific_heat_consumption": ["удельный расход тепловой энергии", "удельный расход тепла"],
    "heat_consumption_total": ["тепловая нагрузка", "расход тепла", "теплопотребление"],
    "electricity_consumption_total": ["расход электроэнергии", "электропотребление"],
    "electricity_demand": ["электрическая нагрузка", "расчетная электрическая нагрузка"],
    "power_supply_source": ["источник электроснабжения", "электроснабжение"],
    "power_supply_reliability_category": ["категория надежности", "категория электроснабжения"],
    "water_supply_source": ["источник водоснабжения", "водоснабжение"],
    "water_consumption_total": ["расход воды", "водопотребление"],
    "heat_energy_source": ["источник теплоснабжения", "теплоснабжение"],
    "evacuation_exits_count": ["эвакуационные выходы", "эвакуационный выход"],
    "fire_water_consumption": ["расход воды на пожаротушение", "пожаротушение"],
    "fire_alarm_system": ["пожарная сигнализация", "апс"],
    "fire_extinguishing_system": ["пожаротушение", "аупт"],
    "accessible_parking_spaces_count": ["машино места для инвалидов", "машино места для мгн"],
    "fire_resistance_degree": ["степень огнестойкости"],
    "functional_fire_class": ["класс функциональной пожарной опасности"],
    "energy_class": ["класс энергоэффективности"],
    "length_km": ["протяженность", "длина трассы"],
    "density_coefficient": ["плотность застройки"],
    "parking_area": ["площадь парковочных мест", "площадь стоянки"],
    "construction_volume_aboveground": ["объем надземной части", "объем наземной части"],
    "construction_volume_underground": ["объем подземной части"],
    "build_area": ["площадь застройки"],
    "total_area": ["общая площадь объекта"],
    "residential_area": ["площадь жилых помещений", "общая площадь квартир"],
}

# Жилищные показатели неприменимы к промышленным объектам.
HOUSING_KEYWORDS = ("квартир", "жилых", "жилая", "жилое", "балкон", "секци", "подъезд", "мкд", "общего имущества", "комнат", "студи")


def is_housing(code: str, name: str, db_housing: set) -> bool:
    return code in db_housing or any(k in name.lower() for k in HOUSING_KEYWORDS)


def _synonyms(code: str) -> list:
    return [*SYNONYMS.get(code, []), *EXTRA_SYNONYMS.get(code, [])]


def norm(s: str) -> str:
    s = (s or "").lower().replace("ё", "е")
    return " ".join(re.sub(r"[^0-9a-zа-я]+", " ", s).split())


def load_catalog() -> dict:
    """code -> {name, unit, status, applies:set, sections:set}."""
    out: dict[str, dict] = {}
    section = None
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^# Раздел ([\d.]+)", line)
        if m:
            section = m.group(1)
            continue
        if line.startswith("# Приложение"):
            section = None
            continue
        if not section or not line.startswith("| `"):
            continue
        parts = [p.strip() for p in line.strip().strip("|").split("|")]
        if len(parts) < 7 or parts[0].count("`") < 2:
            continue
        applies = {k for k, i in (("Н", 3), ("П", 4), ("Л", 5)) if parts[i] == "●"}
        if not applies:
            continue
        code = parts[0].strip("`")
        status = next((s for s in STATUS_RANK if parts[6].startswith(s)), "С")
        d = out.setdefault(code, {"name": parts[1], "unit": parts[2], "status": status, "applies": set(), "sections": set()})
        d["applies"] |= applies
        d["sections"].add(section)
        if STATUS_RANK[status] > STATUS_RANK[d["status"]]:
            d["status"] = status
    return out


def required_for(catalog: dict, kind: str, db_housing: set) -> dict:
    if kind == "Л":
        return {c: d for c, d in catalog.items() if "Л" in d["applies"]}
    if kind == "П":
        return {c: d for c, d in catalog.items()
                if d["applies"] & {"Н", "П"} and not is_housing(c, d["name"], db_housing)}
    return {c: d for c, d in catalog.items() if "Н" in d["applies"]}


def phrases_for(code: str, name: str) -> list[str]:
    raw = [name, re.sub(r"\([^)]*\)", "", name), *_synonyms(code)]
    out = set()
    for p in raw:
        n = norm(p)
        if len(n) >= 3 and not all(t in GENERIC_TOKENS for t in n.split()):
            out.add(n)
    return sorted(out)


def main(write: bool = False) -> None:
    catalog = load_catalog()
    con = psycopg2.connect(**DB)
    cur = con.cursor()
    cur.execute("select field_code from tec_field_catalog where field_group like 'housing%'")
    db_housing = {r[0] for r in cur.fetchall()}
    cur.execute("select distinct project from rag_chunks")
    rag_keys = [r[0] for r in cur.fetchall()]

    cur.execute("select id, code, name, oks_type from projects order by code")
    projects = cur.fetchall()

    rows, details = [], []
    for pid, code, name, oks_type in projects:
        cur.execute("select title from documents where project_id=%s", (pid,))
        titles = [r[0] or "" for r in cur.fetchall()]
        kind_info = detect_oks_kind(name, titles)
        kind = kind_info["kind"]
        req = required_for(catalog, kind, db_housing)

        rag_key = next((k for k in rag_keys if (code and code in k) or k == name), None)
        cur.execute("select distinct field_code from tec_fields where project_id=%s", (pid,))
        structured = {r[0] for r in cur.fetchall() if r[0]}
        if rag_key:
            cur.execute("select distinct field_code from rag_chunks where project=%s and field_code is not null", (rag_key,))
            structured |= {r[0] for r in cur.fetchall() if r[0]}

        corpus = ""
        if rag_key:
            cur.execute("select chunk_text from rag_chunks where project=%s", (rag_key,))
            corpus = " \n ".join(norm(r[0]) for r in cur.fetchall())

        found_text = {c for c, d in req.items() if any(p in corpus for p in phrases_for(c, d["name"]))}
        found = structured | found_text
        mandatory = {c for c, d in req.items() if d["status"] == "О"}

        rows.append({
            "project": code, "kind": kind, "confidence": kind_info["confidence"], "scores": kind_info["scores"],
            "required": len(req), "found_text": len(found_text & set(req)), "structured": len(structured & set(req)),
            "found": len(found & set(req)), "mandatory": len(mandatory), "mandatory_found": len(mandatory & found),
            "rag_key": rag_key,
        })
        details.append((code, kind, req, found, mandatory))

        if write:
            cur.execute(
                "update projects set oks_type=%s, attributes=coalesce(attributes,'{}'::jsonb) || %s::jsonb "
                "where id=%s and oks_type='unknown'",
                (to_schema_oks_type(kind), json.dumps({"oks_kind": kind, "oks_confidence": kind_info["confidence"]}), pid),
            )
    if write:
        con.commit()

    # отчёт
    lines = ["# Наличие ТЭП по проектам", "", "Вид ОКС: Н — нелинейный, П — промышленный, Л — линейный. "
             "«Найдено» = извлечено в БД или встречается в тексте чанков (оценка).", "",
             "| Проект | Вид ОКС | Увер. | Требуется | Найдено в тексте | Извлечено | Итого | Покрытие | Обязат. найдено |",
             "| :--- | :-: | :--- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in rows:
        cov = 100 * r["found"] / r["required"] if r["required"] else 0
        lines.append(
            f"| {r['project']} | {r['kind']} | {r['confidence']} | {r['required']} | {r['found_text']} | "
            f"{r['structured']} | {r['found']} | {cov:.0f}% | {r['mandatory_found']}/{r['mandatory']} |"
        )
    lines += ["", "## Детали по разделам", ""]
    for code, kind, req, found, mandatory in details:
        lines += [f"### {code} ({kind})", "", "| Раздел | Требуется | Найдено |", "| :--- | ---: | ---: |"]
        sections = sorted({s for d in req.values() for s in d["sections"]}, key=lambda s: SECTION_ORDER.get(s, 99))
        for s in sections:
            req_s = {c for c, d in req.items() if s in d["sections"]}
            found_s = req_s & found
            lines.append(f"| {s} | {len(req_s)} | {len(found_s)} |")
        missing = sorted((c for c in mandatory if c not in found), key=lambda c: (min(SECTION_ORDER.get(s, 99) for s in req[c]["sections"]), c))
        lines += ["", f"**Не найдено обязательных ({len(missing)}):** " + (", ".join(f"`{c}`" for c in missing) or "—"), ""]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines), encoding="utf-8")

    print(f"{'project':10} {'type':4} {'req':>4} {'text':>5} {'struct':>6} {'found':>5} {'mand':>7}")
    for r in rows:
        print(f"{r['project']:10} {r['kind']:4} {r['required']:4} {r['found_text']:5} {r['structured']:6} {r['found']:5} {r['mandatory_found']}/{r['mandatory']}")
    print(f"\nreport -> {REPORT}")
    con.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="заполнить projects.oks_type для unknown")
    main(ap.parse_args().write)
