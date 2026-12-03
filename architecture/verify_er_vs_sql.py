# -*- coding: utf-8 -*-
"""verify_er_vs_sql.py — сверка er_full (generate_er_full.py) с архитектур/*.sql.

Проверки (без БД, статический разбор SQL-текста):
  1. Таблицы: набор таблиц в 01/04 SQL == набор T в генераторе (+ view).
  2. Колонки: столбцы каждой таблицы в SQL == поля в генераторе.
  3. FK: каждый foreign key в SQL представлен рёбром EDGES.
  4. PK: первичные ключи SQL == бейджи [PK] в генераторе.
  5. UQ: unique-ограничения SQL отражены в uq-футере генератора.
  6. View: колонки view в генераторе ⊆ колонок view в SQL (последняя
     `create or replace view`, в 04_fixes.sql).
Выходной код: 0 = PASS, 1 = есть расхождения.
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

ARCH = Path(__file__).resolve().parent
sys.path.insert(0, str(ARCH))
import generate_er_full as gen  # noqa: E402

SQL_FILES = ['01_schema.sql', '04_fixes.sql']


def split_declarations(body: str):
    """Режет тело CREATE TABLE на декларации, разделённые запятыми (depth 0)."""
    decls, depth, cur = [], 0, []
    for ch in body:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        if ch == ',' and depth == 0:
            decls.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if ''.join(cur).strip():
        decls.append(''.join(cur).strip())
    return decls


def parse_table(name: str, body: str):
    cols, pk, uq, fks, notnull_cols = [], set(), set(), [], set()
    body = re.sub(r'--[^\n]*', '', body)
    for d in split_declarations(body):
        low = re.sub(r'\s+', ' ', d.lower()).strip()
        notnull = bool(re.search(r'\bnot\s+null\b', low))
        if low.startswith('constraint ') or low.startswith('unique') or low.startswith('primary') or low.startswith('foreign'):
            fm = re.search(r'foreign\s+key\s*\(([^)]+)\)\s*references\s+public\.(\w+)', low)
            if fm:
                for col in re.findall(r'\w+', fm.group(1)):
                    fks.append((col, fm.group(2)))
            um = re.search(r'\bunique\s*\(([^)]+)\)', low)
            if um:
                uq.add(' '.join(um.group(1).split()))
            pm = re.search(r'primary\s+key\s*\(([^)]+)\)', low)
            if pm:
                pk.update(re.findall(r'\w+', pm.group(1)))
        else:
            colm = re.match(r'^(\w+)\s+', d)
            if colm:
                col = colm.group(1)
                cols.append(col)
                if notnull:
                    notnull_cols.add(col)
                if re.search(r'\bprimary\s+key\b', low):
                    pk.add(col)
                if re.search(r'\bunique\b\s*$', low):
                    uq.add(col)
                rm = re.search(r'references\s+public\.(\w+)', low)
                if rm:
                    fks.append((col, rm.group(1)))
    return {'cols': cols, 'pk': pk, 'uq': uq, 'fks': fks, 'notnull': notnull_cols}


def parse_all_tables(sql: str):
    tables = {}
    for m in re.finditer(r'create\s+table\s+if\s+not\s+exists\s+public\.(\w+)\s*\((.*?)\n\);', sql, re.S | re.I):
        tables[m.group(1)] = parse_table(m.group(1), m.group(2))
    # FK, добавленные ALTER TABLE ADD CONSTRAINT (напр. fk_buildings_stage в 01)
    for m in re.finditer(r'alter\s+table\s+public\.(\w+)\s+add\s+constraint\s+\w+\s+foreign\s+key\s*\(\s*(\w+)\s*\)\s+references\s+public\.(\w+)', sql, re.S | re.I):
        t, col, ref = m.group(1), m.group(2), m.group(3)
        if t in tables:
            tables[t]['fks'].append((col, ref))
    # Уникальность через create [unique] index (UQ (project_id, code), uq_stage_stilobate, uq_variant_selected ...)
    for m in re.finditer(r'create\s+(unique\s+)?index\s+if\s+not\s+exists\s+(\w+)\s+on\s+public\.(\w+)\s*\(([^)]+)\)', sql, re.I):
        unique, idx, t, cols = m.group(1), m.group(2), m.group(3), m.group(4)
        if t in tables and unique:
            tables[t]['uq'].add(' '.join(re.findall(r'\w+', cols)))
        if t in tables and re.match(r'uq_', idx) and not unique:
            # named unique constraint через index (e.g. uq_version_id_document в 01 как constraint;
            # но если встречается как index — тоже UQ)
            tables[t]['uq'].add(' '.join(re.findall(r'\w+', cols)))
    return tables


def view_columns(sql: str):
    """Колонки последней `create or replace view public.v_tec_fields_current`."""
    ms = list(re.finditer(r'create\s+or\s+replace\s+view\s+public\.v_tec_fields_current\s+as\s+(.*?);', sql, re.S | re.I))
    if not ms:
        return set()
    body = re.search(r'select\s+(.*?)\s+from\s+public\.', ms[-1].group(1), re.S | re.I)
    if not body:
        return set()
    cols = set()
    for line in body.group(1).split('\n'):
        line = line.strip().rstrip(',')
        if not line or line.startswith('--'):
            continue
        am = re.search(r'\bas\s+(\w+)\s*$', line)
        if am:
            cols.add(am.group(1))
        else:
            nm = re.match(r'^(?:\w+\.)?(\w+)\s*$', line)
            if nm:
                cols.add(nm.group(1))
    return cols


def main():
    sql = ''.join((ARCH / f).read_text(encoding='utf-8') + '\n' for f in SQL_FILES)
    sql_tables = parse_all_tables(sql)
    err = 0

    print('=' * 74)
    print('1. НАБОР ТАБЛИЦ')
    print('=' * 74)
    gen_tables = set(gen.T.keys()) - {'v_tec_fields_current'}
    print(f"  SQL: {len(sql_tables)} таблиц; генератор: {len(gen_tables)} + view")
    miss, extra = set(sql_tables) - gen_tables, gen_tables - set(sql_tables)
    if miss:
        err += 1
        print(f"  FAIL: таблицы в SQL, но нет в генераторе: {sorted(miss)}")
    if extra:
        err += 1
        print(f"  FAIL: в генераторе, но нет в SQL: {sorted(extra)}")
    if not miss and not extra:
        print('  PASS: наборы совпадают')
    if 'v_tec_fields_current' not in gen.T:
        err += 1
        print('  FAIL: view v_tec_fields_current есть в SQL, нет в генераторе')
    else:
        print('  PASS: view v_tec_fields_current — есть в обоих')
    # RU-переводы
    ru_fail = []
    for t in set(sql_tables) & gen_tables:
        for row in gen.T[t]['fields']:
            if row[0] and not row[1]:
                ru_fail.append(f"{t}.{row[0]}")
    if ru_fail:
        err += 1
        print(f"  FAIL: поля без RU-перевода: {ru_fail}")
    else:
        print('  PASS: RU-перевод у всех полей 10 таблиц')

    print()
    print('=' * 74)
    print('2. КОЛОНКИ ТАБЛИЦ')
    print('=' * 74)
    for t in sorted(set(sql_tables) & gen_tables):
        s_cols, g_cols = set(sql_tables[t]['cols']), {f[0] for f in gen.T[t]['fields']}
        miss, extra = s_cols - g_cols, g_cols - s_cols
        if miss or extra:
            err += 1
            print(f"  FAIL {t}: нет в генераторе: {sorted(miss)}; лишних в генераторе: {sorted(extra)}")
        else:
            print(f"  PASS {t}: {len(s_cols)} колонок совпадает 1:1")

    print()
    print('=' * 74)
    print('3. FOREIGN KEY -> РЕБРА EDGES')
    print('=' * 74)
    edges = {(s, tg, lab) for s, tg, lab, *_ in gen.EDGES}
    fk_fail = []
    for t in sorted(sql_tables):
        for col, ref in sql_tables[t]['fks']:
            ok = any(s == t and tg == ref and col in lab for s, tg, lab in edges) or \
                 any(s == t and tg == ref for s, tg, lab in edges)
            if not ok:
                fk_fail.append(f"{t}.{col} -> {ref}")
            else:
                print(f"  PASS {t}.{col} -> {ref}.id")
    if fk_fail:
        err += 1
        print(f"  FAIL: FK без ребра: {fk_fail}")
    if not fk_fail:
        print(f"  ИТОГО: все FK покрыты рёбрами")

    print()
    print('=' * 74)
    print('3B. NULLABILITY FK (SQL NOT NULL <-> бейдж [FK]/[FK?])')
    print('=' * 74)
    nn_fail = []
    for t in sorted(sql_tables):
        if t not in gen.T:
            continue
        badges = {f[0]: f[3] for f in gen.T[t]['fields']}
        nn = sql_tables[t]['notnull']
        for col, ref in sql_tables[t]['fks']:
            col_nn = col in nn
            badge = badges.get(col)
            if badge not in ('FK', 'FK?'):
                continue  # не FK-бейдж — не проверяем
            badge_nn = badge == 'FK'
            if col_nn != badge_nn:
                nn_fail.append(f"{t}.{col}: SQL NOT NULL={col_nn}, бейдж={badge}")
            else:
                print(f"  PASS {t}.{col}: NOT NULL={col_nn} ({badge})")
    if nn_fail:
        err += 1
        for f in nn_fail:
            print(f"  FAIL {f}")
    if not nn_fail:
        print('  ИТОГО: nullability всех FK совпадает')

    print()
    print('=' * 74)
    print('4. PRIMARY KEY')
    print('=' * 74)
    pk_fail = []
    for t in sorted(set(sql_tables) & gen_tables):
        s_pk, g_pk = sql_tables[t]['pk'], {f[0] for f in gen.T[t]['fields'] if f[3] == 'PK'}
        if s_pk != g_pk:
            pk_fail.append(f"{t}: SQL={sorted(s_pk)} GEN={sorted(g_pk)}")
        else:
            print(f"  PASS {t}: PK {sorted(s_pk)}")
    if pk_fail:
        err += 1
        for p in pk_fail:
            print(f"  FAIL {p}")

    print()
    print('=' * 74)
    print('5. UNIQUE (SQL -> футер генератора)')
    print('=' * 74)
    uq_fail = []
    for t in sorted(set(sql_tables) & gen_tables):
        footer = ' | '.join(gen.T[t]['uq'] or [])
        for uq in sql_tables[t]['uq']:
            cols = re.findall(r'\w+', uq)
            if cols and not all(c in footer for c in cols):
                uq_fail.append(f"{t}.uq({uq})")
        if not any(f.startswith(f"{t}.") for f in uq_fail):
            print(f"  PASS {t}: {len(sql_tables[t]['uq'])} UQ отражены в футере")
    if uq_fail:
        err += 1
        for f in uq_fail:
            print(f"  FAIL: UQ из SQL без отражения в футере: {f}")
            print(f"        футер: {gen.T[f.split('.')[0]]['uq']}")

    print()
    print('=' * 74)
    print('6. VIEW-КОЛОНКИ (генератор ⊆ SQL)')
    print('=' * 74)
    real = view_columns(sql)
    view_gen = {f[0] for f in gen.T['v_tec_fields_current']['fields'] if f[0] != '(view, read-only)' and f[0] != ''}
    miss_view = view_gen - real
    if miss_view:
        err += 1
        print(f"  FAIL: в генераторе есть, в SQL view нет: {sorted(miss_view)}")
        print(f"  SQL view: {sorted(real)}")
    else:
        print(f"  PASS: {len(view_gen)} ключевых колонок генератора ⊆ {len(real)} колонок view в SQL")

    print()
    print('=' * 74)
    print('ИТОГ:', f'FAIL ({err} расхождений)' if err else 'PASS — er_full точен по 01/04 SQL')
    print('=' * 74)
    return 1 if err else 0


if __name__ == '__main__':
    sys.exit(main())
