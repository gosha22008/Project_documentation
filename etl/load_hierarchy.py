# -*- coding: utf-8 -*-
"""load_hierarchy.py — наполнение иерархии (buildings/stages) из данных ТЭП.

Для каждого проекта берёт наиболее достоверные `floors_count`/`building_height`
из rag_chunks, создаёт основное строение и этап, привязывает к ним документы,
версии и ТЭПы. Идемпотентно.
Запуск: python -m etl.load_hierarchy
"""
import sys

import psycopg2

from etl.config import DB


def _project_code(folder: str) -> str:
    parts = (folder or "").split("_")
    return parts[1].split("-")[0] if len(parts) > 1 else "OTHER"


def _best(cur, folder, code):
    cur.execute("""
        select (field_value->>'value')::float as v,
               max((field_value->>'confidence')::float) as conf,
               count(*) as n
        from rag_chunks
        where doc_type='tep_field' and project=%s and field_code=%s
          and field_value ? 'value'
          and (field_value->>'value') ~ '^[0-9]+([.][0-9]+)?$'
        group by 1
        order by conf desc nulls last, n desc, v desc
        limit 1
    """, (folder, code))
    row = cur.fetchone()
    return row[0] if row else None


def main() -> int:
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    cur.execute("select distinct project from rag_chunks order by 1")
    folders = [r[0] for r in cur.fetchall()]
    stats = {"projects": 0, "buildings": 0, "stages": 0, "tec_linked": 0}

    for folder in folders:
        code = _project_code(folder)
        cur.execute("select id, name, oks_type from projects where code=%s", (code,))
        row = cur.fetchone()
        if not row:
            continue
        pid, name, oks = row
        if code == "OTHER":
            name = "ПД (объект 77:02:0007002)"
            cur.execute("update projects set name=%s, updated_at=now() where id=%s", (name, pid))

        floors = _best(cur, folder, "floors_count")
        height = _best(cur, folder, "building_height")
        kind = "linear" if oks == "linear" else "building"
        cur.execute("""
            insert into public.buildings (project_id, kind, name, code, floors_count, height_m)
            values (%s, %s, %s, 'B1', %s, %s)
            on conflict (project_id, code) do update
              set name=excluded.name, kind=excluded.kind,
                  floors_count=excluded.floors_count, height_m=excluded.height_m,
                  updated_at=now()
            returning id
        """, (pid, kind, name[:256], int(floors) if floors else None, height))
        bid = cur.fetchone()[0]
        stats["buildings"] += 1

        cur.execute("""
            insert into public.stages (project_id, name, stage_number, status)
            values (%s, 'Этап 1', 1, 'design')
            on conflict (project_id, stage_number) do update
              set name=excluded.name, updated_at=now()
            returning id
        """, (pid,))
        sid = cur.fetchone()[0]
        stats["stages"] += 1
        cur.execute("update public.buildings set stage_id=%s where id=%s", (sid, bid))

        cur.execute("update public.documents set building_id=%s, stage_id=%s, updated_at=now() "
                    "where project_id=%s and building_id is null", (bid, sid, pid))
        cur.execute("update public.document_versions set building_id=%s, stage_id=%s "
                    "where project_id=%s and building_id is null", (bid, sid, pid))
        cur.execute("update public.tec_fields set building_id=%s, stage_id=%s, updated_at=now() "
                    "where project_id=%s and building_id is null", (bid, sid, pid))
        stats["tec_linked"] += cur.rowcount
        stats["projects"] += 1

    conn.commit()
    cur.execute("select (select count(*) from buildings), (select count(*) from stages), "
                "(select count(*) from tec_fields where building_id is not null)")
    b, s, t = cur.fetchone()
    conn.close()
    print(f"load_hierarchy: {stats}; buildings={b}, stages={s}, tec_fields_with_building={t}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
