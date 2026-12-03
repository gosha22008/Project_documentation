# -*- coding: utf-8 -*-
"""Синхронизация каталога ТЭП из markdown в tec_field_catalog.

Добавляет новые коды (210) и метаданные: статус О/У/Р/С, применимые виды ОКС,
разделы ПД. Существующие 93 кода не переименовываются, field_group не затирается.
Запуск: python -m etl.load_catalog
"""
import sys

import psycopg2

from etl.config import DB
from etl.tep_audit import load_catalog as load_md

_HOUSING = ("квартир", "жил", "балкон", "мкд", "секци", "подъезд", "комнат", "студи")


def infer_group(name: str, applies: set, sections: set) -> str:
    low = name.lower()
    if any(k in low for k in _HOUSING):
        return "housing"
    if applies == {"П"} or "6" in sections:
        return "industry"
    if "Л" in applies and "3" in sections:
        return "linear"
    if "энерго" in low or "тепловой" in low:
        return "energy"
    return "basic"


def main() -> int:
    cat = load_md()
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    cur.execute("select field_code from tec_field_catalog")
    existing = {r[0] for r in cur.fetchall()}
    inserted = updated = 0
    for code, d in cat.items():
        applies = sorted(d["applies"])
        sections = sorted(d["sections"])
        if code in existing:
            cur.execute(
                "update tec_field_catalog set field_name=%s, status=%s, oks_types=%s, pd_sections=%s, "
                "unit=coalesce(unit,%s) where field_code=%s",
                (d["name"], d["status"], applies, sections, d["unit"], code))
            updated += 1
        else:
            cur.execute(
                "insert into tec_field_catalog "
                "(field_code, field_name, field_group, unit, value_type, norm_ref, status, oks_types, pd_sections) "
                "values (%s,%s,%s,%s,'scalar','catalog_2026',%s,%s,%s)",
                (code, d["name"], infer_group(d["name"], d["applies"], d["sections"]),
                 d["unit"], d["status"], applies, sections))
            inserted += 1
    conn.commit()
    cur.execute("select count(*), count(*) filter (where status='О') from tec_field_catalog")
    total, mandatory = cur.fetchone()
    conn.close()
    print(f"load_catalog: inserted={inserted}, updated={updated}, total={total}, mandatory={mandatory}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
