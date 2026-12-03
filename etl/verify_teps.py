# -*- coding: utf-8 -*-
"""Проверка полноты и целостности извлечённых ТЭП.

Проверяет: все ли custom-коды есть в каталоге, все ли документы привязаны,
нет ли потерь между rag_chunks и tec_fields, покрытие обязательных по разделам.
Пишет agent/reports/tep_verification.md; код возврата 1 при провале.
"""
import sys
from pathlib import Path

import psycopg2

from etl.config import DB, PROJECT_ROOT

REPORT = PROJECT_ROOT / "agent" / "reports" / "tep_verification.md"
KIND = {"П": ["Н", "П"], "Л": ["Л"], "Н": ["Н"]}


def main() -> int:
    con = psycopg2.connect(**DB)
    cur = con.cursor()
    checks = []

    def check(name, ok, detail):
        checks.append((name, bool(ok), detail))

    cur.execute("select count(*) from rag_chunks where doc_type='tep_field'")
    chunks = cur.fetchone()[0]
    cur.execute("select count(*) from rag_chunks c where c.doc_type='tep_field' "
                "and not exists (select 1 from tec_field_catalog k where k.field_code=c.field_code)")
    orphan_codes = cur.fetchone()[0]
    check("Все field_code есть в каталоге (custom добавлены)", orphan_codes == 0, f"сирот: {orphan_codes}")
    cur.execute("select count(*) from rag_chunks c where c.doc_type='tep_field' "
                "and not exists (select 1 from document_versions dv where dv.file_path=c.doc_key)")
    orphan_docs = cur.fetchone()[0]
    check("Все документы ТЭП привязаны к версиям (document_versions)", orphan_docs == 0, f"сирот: {orphan_docs}")
    cur.execute("select count(*) from rag_chunks c where c.doc_type='tep_field' "
                "and c.section_code is null and c.field_value->>'section_code' is null")
    no_sec = cur.fetchone()[0]
    check("У ТЭП указан раздел ПД", no_sec == 0, f"без раздела: {no_sec}")

    cur.execute("select p.code, p.attributes->>'oks_kind' from projects p order by 1")
    projects = cur.fetchall()
    cur.execute("select count(*) from tec_fields")
    tf_total = cur.fetchone()[0]

    lines = ["# Проверка ТЭП", "", f"Всего структурных ТЭП-чанков: **{chunks}**, строк `tec_fields`: **{tf_total}**.", "",
             "| Проверка | Статус | Детали |", "| :--- | :-: | :--- |"]
    for name, ok, detail in checks:
        lines.append(f"| {name} | {'OK' if ok else 'FAIL'} | {detail} |")

    lines += ["", "## По проектам", "",
              "| Проект | Вид ОКС | Чанков | Кодов | tec_fields | Обязат. | Разделы |",
              "| :--- | :-: | ---: | ---: | ---: | :--- | :--- |"]
    for code, kind in projects:
        cur.execute("select count(*), count(distinct field_code) from rag_chunks "
                    "where doc_type='tep_field' and project like %s", (f"%{code}%",))
        n, ncodes = cur.fetchone()
        if code == "OTHER":
            cur.execute("select count(*), count(distinct field_code) from rag_chunks "
                        "where doc_type='tep_field' and project='Прочее'")
            n, ncodes = cur.fetchone()
        cur.execute("select count(*), count(distinct field_code) from tec_fields f "
                    "join projects p on p.id=f.project_id where p.code=%s", (code,))
        tf, tfc = cur.fetchone()
        arr = KIND.get(kind or "Н", ["Н"])
        cur.execute("select count(distinct field_code) from tec_field_catalog where status='О' and oks_types && %s", (arr,))
        mt = cur.fetchone()[0]
        cur.execute("select count(distinct c.field_code) from rag_chunks c "
                    "join tec_field_catalog k on k.field_code=c.field_code "
                    "where c.doc_type='tep_field' and c.project like %s and k.status='О' and k.oks_types && %s",
                    (f"%{code}%" if code != "OTHER" else "Прочее", arr))
        mf = cur.fetchone()[0]
        cur.execute("select string_agg(s, ', ' order by s) from (select distinct section_code s from rag_chunks "
                    "where doc_type='tep_field' and project like %s and section_code is not null) q",
                    (f"%{code}%" if code != "OTHER" else "Прочее",))
        secs = cur.fetchone()[0] or ""
        lines.append(f"| {code} | {kind or 'Н'} | {n} | {ncodes} | {tf} | {mf}/{mt} | {secs} |")

    cur.execute("select field_group, count(*) from tec_field_catalog group by 1 order by 1")
    lines += ["", "## Каталог", "", "| Группа | Кодов |", "| :--- | ---: |"]
    for g, n in cur.fetchall():
        lines.append(f"| {g} | {n} |")

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    bad = [c for c in checks if not c[1]]
    print(f"checks: {len(checks) - len(bad)}/{len(checks)} OK; report -> {REPORT}")
    for name, ok, detail in checks:
        print(("OK  " if ok else "FAIL") + f" {name} {detail}")
    con.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
