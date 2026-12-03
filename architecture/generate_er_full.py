# -*- coding: utf-8 -*-
"""
generate_er_full.py — генератор полной ER-диаграммы er_full.drawio.

Подход: один mxCell на таблицу со вложенной HTML-таabelle (html=1):
заголовок (EN + RU) + строки полей (EN | RU-перевод | тип) с бейджами
PK/FK/FK?/UQ/gen + футер с unique/ограничениями и примечаниями про триггеры.
Связи: orthogonalEdgeStyle + crow's foot (ERmany/ERone/ERoneOpt);
в подписи рёбер — имя FK-колонки и ON DELETE action.

Скрипт сам валидирует: XML, уникальность id, ссылочность рёбер.
Сверка с SQL: verify_er_vs_sql.py (колонки/PK/UQ/FK/таблицы 1:1).
"""
import sys
import datetime
from xml.dom import minidom

# ----------------------------------------------------------------------
# Палитра
# ----------------------------------------------------------------------
COLORS = {
    'hierarchy': ('#dae8fc', '#6c8ebf'),   # иерархия ОКС
    'documents': ('#d5e8d4', '#82b366'),   # документы/версии
    'tec':       ('#fff2cc', '#d6b656'),   # ТЭП
    'audit':     ('#ffe6cc', '#d79b00'),   # аудит
    'view':      ('#f5f5f5', '#999999'),   # view
}

# ----------------------------------------------------------------------
# Таблицы: name -> spec
# Поле: (field_en, field_ru, type, badge)
# badge: PK / FK / FK? / UQ / gen / без FK / -
# ----------------------------------------------------------------------
T = {}

def add(name, ru, x, y, w, color, fields, uq=None):
    T[name] = {'x': x, 'y': y, 'w': w, 'color': color, 'ru': ru,
               'fields': fields, 'uq': uq}

# Ряд 1: иерархия ОКС
add('projects', 'проект (верхний уровень иерархии)', 60, 120, 400, 'hierarchy', [
    ('id',                 'уникальный идентификатор (UUID)',      'uuid',        'PK'),
    ('owner_org',          'организация-владелец (база RLS)',       'text',        ''),
    ('access_level',       'уровень доступа: private/internal/public', 'text',    ''),
    ('name',               'название проекта',                     'text',        ''),
    ('code',               'код проекта',                          'text',        'UQ'),
    ('oks_type',           'тип ОКС: linear/nonlinear/unknown',    'text',        ''),
    ('fno_group_code',     'код группы ФНО (928/пр, напр. 01.02)', 'text',        ''),
    ('fno_classification', 'классификация ФНО (результат 7-зонного алгоритма)', 'jsonb', ''),
    ('lifecycle_phase',    'фаза жизненного цикла (design→operation)', 'text',    ''),
    ('location',           'расположение (адрес, координаты)',     'jsonb',       ''),
    ('attributes',         'дополнительные произвольные атрибуты', 'jsonb',       ''),
    ('created_at',         'дата создания',                        'timestamptz', ''),
    ('updated_at',         'дата обновления (триггер)',            'timestamptz', ''),
    ('created_by',         'создатель (uuid пользователя)',        'uuid',        ''),
], ['UQ (code) — код проекта уникален'])

add('buildings', 'строение / секция / линейный объект; стилобат — строка с kind=\'stilobate\'',
    540, 120, 430, 'hierarchy', [
    ('id',                 'уникальный идентификатор',             'uuid',         'PK'),
    ('project_id',         'принадлежит проекту',                  'uuid',         'FK'),
    ('parent_building_id', 'родитель-строение (секция/часть в составе здания)', 'uuid', 'FK?'),
    ('stilobate_id',       'стилобат, на котором стоит строение',  'uuid',         'FK?'),
    ('stage_id',           'этап строительства (проставляется триггером по стилобату)', 'uuid', 'FK?'),
    ('kind',               'вид: building/section/structure/linear/facility/stilobate', 'text', ''),
    ('name',               'название строения',                    'text',         ''),
    ('code',               'шифр строения (ОКС)',                  'text',         ''),
    ('floors_count',       'количество этажей',                    'int',          ''),
    ('height_m',           'высота здания, м',                     'numeric',      ''),
    ('attributes',         'дополнительные атрибуты',              'jsonb',        ''),
    ('created_at',         'дата создания',                        'timestamptz',  ''),
    ('updated_at',         'дата обновления (триггер)',            'timestamptz',  ''),
], ['UQ (project_id, code) — шифр уникален в проекте',
    "kind='stilobate' — стилобат тоже строка этой таблицы",
    "chk: stilobate_id ≠ id (строение не на самом себе)"])

add('stages', 'этап строительства', 1050, 120, 400, 'hierarchy', [
    ('id',           'уникальный идентификатор',     'uuid',         'PK'),
    ('project_id',   'принадлежит проекту',          'uuid',         'FK'),
    ('stilobate_id', 'стилобат (1 стилобат = 1 этап)', 'uuid',       'FK?'),
    ('name',         'название этапа',               'text',         ''),
    ('stage_number', 'номер этапа (с 1)',            'int',          ''),
    ('status',       'статус: planned/design/expertise/construction/commissioned', 'text', ''),
    ('start_date',   'дата начала',                  'date',         ''),
    ('end_date',     'дата окончания',               'date',         ''),
    ('attributes',   'дополнительные атрибуты',      'jsonb',        ''),
    ('created_at',   'дата создания',                'timestamptz',  ''),
    ('updated_at',   'дата обновления (триггер)',    'timestamptz',  ''),
], ['UQ (project_id, stage_number) — номер unique в проекте',
    'UQ partial (stilobate_id) — 1 стилобат = 1 этап',
    'chk: end_date ≥ start_date'])

add('entrances', 'подъезды / помещения / части', 1530, 120, 400, 'hierarchy', [
    ('id',               'уникальный идентификатор', 'uuid',         'PK'),
    ('building_id',      'принадлежит строению',     'uuid',         'FK'),
    ('entrance_number',  'номер подъезда',           'int',          ''),
    ('name',             'название (напр. «подъезд 1»)', 'text',     ''),
    ('floors_count',     'количество этажей',        'int',          ''),
    ('apartments_count', 'количество квартир',       'int',          ''),
    ('lifts_count',      'количество лифтов',        'int',          ''),
    ('attributes',       'атрибуты (напр. лифты по типам: {"пассажирский":2,"грузовой":1})', 'jsonb', ''),
    ('created_at',       'дата создания',            'timestamptz',  ''),
    ('updated_at',       'дата обновления (триггер)', 'timestamptz', ''),
], ['UQ (building_id, entrance_number) — номер unique в строении'])

# Ряд 2: документы и версии
add('documents', 'карточка документа (шифр/раздел ПД); группирует версии', 540, 540, 450, 'documents', [
    ('id',                 'уникальный идентификатор', 'uuid',         'PK'),
    ('project_id',         'принадлежит проекту',      'uuid',         'FK'),
    ('building_id',        'целевое строение/секция',  'uuid',         'FK?'),
    ('stage_id',           'целевой этап',             'uuid',         'FK?'),
    ('code',               'шифр документа (напр. 123-24-АР)', 'text', ''),
    ('title',              'название документа',       'text',         ''),
    ('doc_type',           'тип: pd_section/cadastral_xml/drawing/expertise_conclusion/permit/contract/other', 'text', ''),
    ('section_code',       'раздел ПД: ПЗ, АР, КР, ИОС, СМ, ПБ, ЭЭ, ГОЧС…', 'text', ''),
    ('fno_group_code',     'код группы ФНО (928/пр)',  'text',         ''),
    ('current_version_id', 'актуальная версия (ставится триггером)', 'uuid', 'FK?'),
    ('attributes',         'дополнительные атрибуты',  'jsonb',        ''),
    ('created_at',         'дата создания',            'timestamptz',  ''),
    ('updated_at',         'дата обновления (триггер)', 'timestamptz', ''),
], ['UQ (project_id, code) — шифр unique в проекте',
    'composite FK (current_version_id, id) → document_versions (04_fixes)',
    'trg_documents_target_check: цель = проект карточки (04_fixes)'])

add('document_versions', 'выпуски ПД: v1, v2, v3… — каждая новая версия автоматически становится актуальной (отката нет)',
    1060, 540, 480, 'documents', [
    ('id',                'уникальный идентификатор',    'uuid',         'PK'),
    ('document_id',       'документ (карточка)',         'uuid',         'FK'),
    ('project_id',        'проект (денормализация для RAG-фильтров и RLS)', 'uuid', 'FK'),
    ('building_id',       'целевое строение/секция',     'uuid',         'FK?'),
    ('stage_id',          'целевой этап',                'uuid',         'FK?'),
    ('version_number',    'номер версии (авто max+1, trg_document_version_number)', 'int', ''),
    ('version_label',     'метка v1/v2/… (generated column)', 'text (gen)', 'gen'),
    ('parent_version_id', 'предыдущая версия (цепочка происхождения)', 'uuid', 'FK?'),
    ('status',            'статус: draft/on_expertise/approved/archive/superseded', 'text', ''),
    ('lifecycle_phase',   'фаза жизненного цикла версии', 'text',        ''),
    ('change_reason',     'причина изменения (почему новая версия)', 'text', ''),
    ('file_path',         'путь к файлу (Supabase Storage, S3)', 'text', ''),
    ('file_hash',         'хеш файла (контроль целостности, дедупликация)', 'text', ''),
    ('file_size',         'размер файла, байт',          'bigint',       ''),
    ('mime_type',         'MIME-тип файла',              'text',         ''),
    ('source_kind',       'исходник: pdf/xml/jpg/other', 'text',         ''),
    ('valid_from',        'действителен с',              'timestamptz',  ''),
    ('valid_to',          'действителен до (ставится при supersede)', 'timestamptz', ''),
    ('created_at',        'дата создания версии',        'timestamptz',  ''),
    ('created_by',        'создатель (uuid)',            'uuid',         ''),
    ('approved_at',       'дата утверждения',            'timestamptz',  ''),
    ('approved_by',       'утвердивший (uuid)',          'uuid',         ''),
    ('metadata',          'дополнительные метаданные',   'jsonb',        ''),
], ['UQ (document_id, version_number) — один номер в документе',
    'composite FK (parent_version_id, document_id) — ON DELETE RESTRICT',
    'авто-номер v1→v2→v3 + parent: trg_document_version_number (advisory lock)',
    'авто-current: trg_document_version_supersede — прошлые approved → superseded'])

add('v_tec_fields_current', 'view (read-only): актуальные поля ТЭП для RAG — поля версии current_version_id',
    1570, 540, 450, 'view', [
    ('',             'view, read-only — запись только в tec_fields', '', ''),
    ('field_code',   'код поля ТЭП',            'text',  ''),
    ('field_name',   'название поля (из каталога)', 'text', ''),
    ('field_data',   'значение: скаляр/массив/объект', 'jsonb', ''),
    ('confidence',   'уверенность (0–1)',       'numeric', ''),
    ('needs_review', 'требует перепроверки (маркер качества)', 'boolean', ''),
    ('document_version_id', 'актуальная версия', 'uuid', ''),
    ('version_number',      'номер версии',      'int', '',),
    ('status',         'статус версии',           'text',  ''),
    ('project_id',   'целевой проект',          'uuid',  ''),
    ('building_id',  'целевое строение',        'uuid',  ''),
    ('stage_id',     'целевой этап',            'uuid',  ''),
    ('entrance_id',  'целевой подъезд',         'uuid',  ''),
], ['все 18 колонок: select dv.*, f.*, c.field_name (объявлены в 04_fixes.sql)',
    'join: documents.current_version_id → document_versions → tec_fields × tec_field_catalog',
    'security_invoker = true (не обходит RLS)'])

# Ряд 3: ТЭП и аудит
add('tec_field_catalog', 'справочник кодов полей ТЭП (93 кода; значения НЕ нормализуются)',
    60, 1250, 420, 'tec', [
    ('field_code',   'код поля (ключ, напр. total_area)', 'text',        'PK'),
    ('field_name',   'название поля',                     'text',        ''),
    ('field_group',  'группа: basic/housing/energy/linear/industry/housing_snip/expertise', 'text', ''),
    ('unit',         'единица измерения (м², м³, кВт·ч/м², руб.…) ', 'text',  ''),
    ('value_type',   'тип значения: scalar/array/object', 'text',        ''),
    ('fno_groups',   'применимость к группам ФНО (76 групп, 928/пр)', 'text[]', ''),
    ('norm_ref',     'нормативное обоснование (ПП 87, 446/пр, 117/пр, 11-01-95)', 'text', ''),
    ('description',  'описание поля',                     'text',        ''),
    ('created_at',   'дата добавления в справочник',      'timestamptz', ''),
], ['93 кода строго из done_work.md §4.1–4.7 (набор фиксирован — LLM не выдумывает поля)'])

add('tec_fields', 'значения ТЭП в разрезе версии ПД и уровня иерархии (снапшот на версию)',
    540, 1250, 480, 'tec', [
    ('id',                  'уникальный идентификатор',  'uuid',           'PK'),
    ('document_version_id', 'версия ПД (снапшот значения)', 'uuid',        'FK'),
    ('project_id',          'проект (= проект версии, trg-проверка)', 'uuid', 'FK'),
    ('building_id',         'строение (уровень иерархии)', 'uuid',         'FK?'),
    ('stage_id',            'этап (уровень иерархии)',    'uuid',          'FK?'),
    ('entrance_id',         'подъезд (уровень иерархии)', 'uuid',          'FK?'),
    ('field_code',          'код поля (из каталога)',     'text',          'FK'),
    ('field_group',         'группа (унаследована из каталога, trg)', 'text', ''),
    ('field_data',          'значение: скаляр, массив [17,17,25], объект {"подъезд_1":2}', 'jsonb', ''),
    ('value_type',          'тип значения (унаследован)', 'text',          ''),
    ('unit',                'единица измерения (унаследована)', 'text',    ''),
    ('confidence',          'уверенность извлечения (0–1); <0.70 → needs_review', 'numeric(3,2)', ''),
    ('extraction_method',   'метод: llm/manual/ocr/xml_parser/vlm/import', 'text', ''),
    ('source_page',         'страница источника',         'int',           ''),
    ('source_fragment',     'фрагмент исходного текста',  'text',          ''),
    ('source_bbox',         'координаты фрагмента (jsonb)', 'jsonb',       ''),
    ('needs_review',        'требует перепроверки (маркер машинного качества)', 'boolean', ''),
    ('review_status',       'статус: pending/accepted/rejected/edited', 'text', ''),
    ('reviewed_by',         'кто перепроверил (uuid)',    'uuid',          ''),
    ('reviewed_at',         'дата перепроверки',          'timestamptz',   ''),
    ('embedding',           'вектор BGE-M3 (1024d, поисковый)', 'vector(1024)', ''),
    ('extraction_run_id',   'идентификатор прогона пайплайна (идемпотентность)', 'uuid', ''),
    ('created_at',          'дата создания',              'timestamptz',   ''),
    ('updated_at',          'дата обновления (триггер)',  'timestamptz',   ''),
], ['UQ NULLS NOT DISTINCT (document_version_id, field_code, building_id, entrance_id) — одно значение на цель',
    'trg: project/building/stage/entrance цели = проект версии (03/04_fixes)',
    'HNSW по embedding (BGE-M3) · GIN по field_data (jsonb_path_ops)',
    'needs_review при confidence<0.70: trg_tec_fields_defaults'])

add('tec_field_variants', 'варианты значения поля от LLM (2–3 строки на поле; авто-выбор max confidence)',
    1090, 1250, 450, 'tec', [
    ('id',                           'уникальный идентификатор', 'uuid',        'PK'),
    ('tec_field_id',                 'каноническое поле',        'uuid',        'FK'),
    ('variant_index',                'номер варианта (1–20)',    'smallint',    ''),
    ('value',                        'значение-вариант (jsonb)', 'jsonb',       ''),
    ('confidence',                   'уверенность варианта',     'numeric',     ''),
    ('extraction_method',            'метод извлечения',         'text',        ''),
    ('source_document_version_id',   'версия-источник (того же документа)', 'uuid', 'FK?'),
    ('source_page',                  'страница источника',       'int',         ''),
    ('source_fragment',              'фрагмент-основание',       'text',        ''),
    ('source_bbox',                  'координаты (jsonb)',       'jsonb',       ''),
    ('model_name',                   'модель (напр. qwen2.5vl:32b)', 'text',    ''),
    ('prompt_version',               'версия промпта (воспроизводимость)', 'text', ''),
    ('is_selected',                  'выбран (ровно один; применяется к полю)', 'boolean', ''),
    ('created_at',                   'дата создания',            'timestamptz', ''),
], ['UQ (tec_field_id, variant_index) — номер варианта unique',
    'UQ partial (tec_field_id where is_selected) — ровно один выбранный',
    'выбранный вариант → tec_fields.field_data (trg_variant_apply_selected, в т.ч. на INSERT)',
    'trg_variants_source_version_check: источник = версия того же документа (04_fixes)'])

add('tec_field_history', 'append-only журнал правок (llm/manual/ocr/xml/vlm/import)',
    1570, 1250, 450, 'audit', [
    ('id',                'уникальный идентификатор',   'bigserial',  'PK'),
    ('tec_field_id',      'поле (без FK — журнал переживает удаление)', 'uuid', 'без FK'),
    ('document_version_id','версия ПД (без FK)',        'uuid',       'без FK'),
    ('project_id',        'проект',                     'uuid',       ''),
    ('field_code',        'код поля (значение дублируется — журнал самодостаточен)', 'text', ''),
    ('operation',         'операция: insert/update/delete/review/select_variant', 'text', ''),
    ('old_data',          'старое значение (jsonb-снапшот строки, без embedding)', 'jsonb', ''),
    ('new_data',          'новое значение (jsonb-снапшот)', 'jsonb',  ''),
    ('changed_fields',    'список изменённых колонок',  'text[]',     ''),
    ('old_confidence',    'уверенность до изменения',   'numeric',    ''),
    ('new_confidence',    'уверенность после изменения','numeric',    ''),
    ('actor_id',          'кто изменил (user/llm uuid)', 'uuid',      ''),
    ('actor_type',        'тип актора: user/llm/system/import', 'text', ''),
    ('change_source',     'источник: llm/manual/ocr/xml_parser/vlm/import/system', 'text', ''),
    ('comment',           'комментарий к изменению',    'text',       ''),
    ('changed_at',        'дата изменения',             'timestamptz', ''),
], ['append-only: trg_history_append_only запрещает UPDATE/DELETE',
    'аудит ведёт trg_tec_fields_audit (AFTER INSERT/UPDATE/DELETE)',
    'id поля/версии остаётся в old_data после их удаления — история не теряется'])

# ----------------------------------------------------------------------
# Связи: (source_table, target_table, label, kind, exit, entry, style_extra)
# kind: many (N:1) / many_opt (N:0..1) / self / self_loop / one_one_opt / dashed
# Итого 27 связей = таблице §1.2 ARCHITECTURE.md
# ----------------------------------------------------------------------
EDGES = [
    ('buildings', 'projects', 'project_id · ON DELETE CASCADE', 'many',
     dict(exX=0, exY=0.5), dict(enX=1, enY=0.5)),
    ('buildings', 'buildings', 'parent_building_id · SET NULL (секция/часть в здании)', 'self_loop',
     dict(exX=0, exY=0.12), dict(enX=0, enY=0.26)),
    ('buildings', 'buildings', 'stilobate_id · SET NULL (строение на стилобате)', 'self_loop',
     dict(exX=1, exY=0.82), dict(enX=1, enY=0.94)),
    ('buildings', 'stages', 'stage_id · SET NULL (триггер по стилобату)', 'many_opt',
     dict(exX=1, exY=0.5), dict(enX=0, enY=0.5)),
    ('stages', 'projects', 'project_id · CASCADE', 'many',
     dict(exX=0, exY=0.8), dict(enX=1, enY=0.85)),
    ('stages', 'buildings', 'stilobate_id · SET NULL, partial UQ (1 стилобат = 1 этап)', 'one_one_opt',
     dict(exX=0, exY=0.2), dict(enX=1, enY=0.2)),
    ('entrances', 'buildings', 'building_id · CASCADE', 'many',
     dict(exX=0, exY=0.5), dict(enX=1, enY=0.65)),
    ('documents', 'projects', 'project_id · CASCADE', 'many',
     dict(exX=0, exY=0.5), dict(enX=1, enY=0.95)),
    ('documents', 'buildings', 'building_id · SET NULL', 'many_opt',
     dict(exX=0.5, exY=0), dict(enX=0.5, enY=1)),
    ('documents', 'stages', 'stage_id · SET NULL', 'many_opt',
     dict(exX=0.9, exY=0), dict(enX=0.1, enY=1)),
    ('document_versions', 'documents', 'document_id · CASCADE (выпуски v1, v2…)', 'many',
     dict(exX=0, exY=0.2), dict(enX=1, enY=0.2)),
    ('documents', 'document_versions', 'current_version_id · SET NULL (триггер, без отката)', 'one_one_opt',
     dict(exX=1, exY=0.5), dict(enX=0, enY=0.5)),
    ('document_versions', 'buildings', 'building_id · SET NULL', 'many_opt',
     dict(exX=0.2, exY=0), dict(enX=0.9, enY=1)),
    ('document_versions', 'stages', 'stage_id · SET NULL', 'many_opt',
     dict(exX=0.45, exY=0), dict(enX=0.5, enY=1)),
    ('document_versions', 'document_versions', 'parent_version_id · RESTRICT (линейная цепочка)', 'self_loop',
     dict(exX=0.95, exY=0), dict(enX=0.8, enY=0)),
    ('document_versions', 'projects', 'project_id · CASCADE (денормализация: RAG-фильтры / RLS)', 'many',
     dict(exX=0, exY=0.92), dict(enX=1, enY=0.9)),
    ('tec_fields', 'document_versions', 'document_version_id · CASCADE (снапшот)', 'many',
     dict(exX=1, exY=0.1), dict(enX=0.5, enY=1)),
    ('tec_fields', 'projects', 'project_id · CASCADE (денормализация)', 'many',
     dict(exX=0, exY=0.1), dict(enX=0, enY=1)),
    ('tec_fields', 'buildings', 'building_id · CASCADE', 'many_opt',
     dict(exX=0.3, exY=0), dict(enX=0.3, enY=1)),
    ('tec_fields', 'stages', 'stage_id · SET NULL', 'many_opt',
     dict(exX=0.6, exY=0), dict(enX=0.9, enY=1)),
    ('tec_fields', 'entrances', 'entrance_id · SET NULL', 'many_opt',
     dict(exX=1, exY=0.3), dict(enX=0.9, enY=1)),
    ('tec_fields', 'tec_field_catalog', 'field_code (каталог: набор полей фиксирован)', 'many',
     dict(exX=0, exY=0.5), dict(enX=1, enY=0.5)),
    ('tec_field_variants', 'tec_fields', 'tec_field_id · CASCADE', 'many',
     dict(exX=0, exY=0.5), dict(enX=1, enY=0.7)),
    ('tec_field_variants', 'document_versions', 'source_document_version_id · SET NULL', 'many_opt',
     dict(exX=0.5, exY=0), dict(enX=0.9, enY=1)),
    ('tec_field_history', 'tec_fields', 'tec_field_id · без FK (журнал переживает удаление)', 'dashed',
     dict(exX=0.5, exY=1), dict(enX=0.9, enY=1)),
    ('tec_field_history', 'document_versions', 'document_version_id · без FK', 'dashed',
     dict(exX=0, exY=0.3), dict(enX=0.65, enY=1)),
    ('v_tec_fields_current', 'documents', 'view-join: поля версии current_version_id', 'dashed',
     dict(exX=0, exY=0.5), dict(enX=1, enY=0.8)),
]

# ----------------------------------------------------------------------
# HTML таблицы
# ----------------------------------------------------------------------
BADGE_STYLE = {
    'PK':     'color:#b03000;font-weight:bold',
    'FK':     'color:#1a5276;font-weight:bold',
    'FK?':    'color:#2e86c1',
    'UQ':     'color:#7d6608;font-weight:bold',
    'gen':    'color:#6c3483;font-style:italic',
    'без FK': 'color:#922b21;font-style:italic',
}

def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

def esc_attr(s):
    return esc(s).replace('"', '&quot;')

def render_table(name, spec):
    fill, stroke = COLORS[spec['color']]
    rows = []
    for i, (f, ru, t, badge) in enumerate(spec['fields']):
        if spec['color'] == 'audit':
            bg = '#ffffff' if i % 2 == 0 else '#fdf3e7'
        elif spec['color'] == 'view':
            bg = '#ffffff' if i % 2 == 0 else '#f2f2f2'
        else:
            bg = '#ffffff' if i % 2 == 0 else '#f6f9fd'
        badge_html = ''
        if badge:
            st = BADGE_STYLE.get(badge, 'color:#555')
            badge_html = ' <span style="%s;font-size:9px;">[%s]</span>' % (st, esc(badge))
        t_html = ('<td style="color:#888;font-size:10px;white-space:nowrap;">%s</td>' % esc(t)) if t else '<td></td>'
        ru_html = ('<td style="color:#444444;font-size:10px;">%s</td>' % esc(ru)) if ru else '<td></td>'
        f_html = ('<td style="font-family:monospace;font-size:11px;white-space:nowrap;font-weight:bold;">%s%s</td>'
                  % (esc(f), badge_html)) if f else '<td></td>'
        rows.append(
            '<tr style="background:%s;">%s%s%s</tr>' % (bg, f_html, ru_html, t_html)
        )
    footer = ''
    if spec['uq']:
        ftr = ''.join('<div style="font-size:9px;color:#555;">&bull; %s</div>' % esc(u) for u in spec['uq'])
        footer = ('<tr><td colspan="3" style="border-top:1px solid #bbb;padding:3px 8px;">%s</td></tr>' % ftr)
    header = esc(name) + (' — ' + esc(spec['ru']) if spec['ru'] else '')
    return (
        '<div style="font-family:Arial;">'
        '<table style="border-collapse:collapse;width:100%%;">'
        '<tr><td colspan="3" style="background:%s;color:#212f3d;font-weight:bold;font-size:13px;'
        'padding:7px 10px;border-bottom:2px solid %s;">%s%s</td></tr>'
        % (fill, stroke, header,
           ' (view)' if spec['color'] == 'view' else '')
        + ''.join(rows) + footer + '</table></div>'
    )

def node_height(spec):
    h = 32 + 22 * len(spec['fields']) + 6
    if spec['uq']:
        h += 15 * len(spec['uq']) + 8
    return h

# ----------------------------------------------------------------------
# Сборка drawio
# ----------------------------------------------------------------------
def build():
    now = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    cells = []

    # заголовок
    cells.append(
        '<mxCell id="title" value="%s" '
        'style="text;html=1;fontSize=20;fontStyle=1;align=left;" vertex="1" parent="1">'
        '<mxGeometry x="60" y="40" width="1900" height="40" as="geometry"/></mxCell>' %
        esc_attr('Схема БД RAG-системы по ПД — 10 таблиц + 1 view, 27 связей (PostgreSQL 15+/16, Supabase, pgvector)'))
    cells.append(
        '<mxCell id="subtitle" value="%s" '
        'style="text;html=1;fontSize=12;align=left;fontColor=#555555;" vertex="1" parent="1">'
        '<mxGeometry x="60" y="70" width="1900" height="30" as="geometry"/></mxCell>' %
        esc_attr('Переводы: каждое англоязычное имя поля — с русским пояснением; подписи рёбер — FK-колонка + ON DELETE. '
                 'Связь 1:1 с таблицей §1.2 ARCHITECTURE.md и схемами 01_schema/04_fixes.sql.'))

    for name, spec in T.items():
        h = node_height(spec)
        style = ('rounded=0;whiteSpace=wrap;html=1;verticalAlign=top;align=left;'
                 'fillColor=%s;strokeColor=%s;' % COLORS[spec['color']])
        if spec['color'] == 'view':
            style = 'rounded=0;whiteSpace=wrap;html=1;verticalAlign=top;align=left;' \
                    'fillColor=#f5f5f5;strokeColor=#999999;dashed=1;dashPattern=8 4;'
        cells.append(
            '<mxCell id="n_%s" value="%s" style="%s" vertex="1" parent="1">'
            '<mxGeometry x="%d" y="%d" width="%d" height="%d" as="geometry"/></mxCell>' %
            (name, esc_attr(render_table(name, spec)), style, spec['x'], spec['y'], spec['w'], h)
        )

    edge_n = 0
    for src, tgt, label, kind, ex, en in EDGES:
        edge_n += 1
        dashed = kind == 'dashed'
        opt = kind in ('many_opt', 'one_one_opt')
        if kind == 'one_one_opt':
            start_arrow = 'erOne;startFill=0;startSize=8;'
            end_arrow = 'erOneOpt;endFill=0;endSize=8;'
        elif kind == 'self_loop':
            start_arrow = 'ERmany;startFill=0;startSize=8;'
            end_arrow = 'ERone;endFill=0;endSize=8;'
        else:
            start_arrow = 'ERmany;startFill=0;startSize=6;'
            end_arrow = 'erOneOpt;endFill=0;endSize=6;' if opt else 'erOne;endFill=0;endSize=6;'

        style = ('edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;exitX=%s;exitY=%s;exitDx=0;exitDy=0;'
                 'entryX=%s;entryY=%s;entryDx=0;entryDy=0;'
                 'startArrow=%s;endArrow=%s;strokeColor=%s;strokeWidth=1.5;labelBackgroundColor=#ffffff;'
                 'fontStyle=2;fontSize=10;' %
                 (ex['exX'], ex['exY'], en['enX'], en['enY'],
                  start_arrow, end_arrow,
                  '#922b21' if dashed else '#666666'))
        if dashed:
            style += 'dashed=1;dashPattern=6 3;'

        cells.append(
            '<mxCell id="e%d" value="%s" style="%s" edge="1" parent="1" '
            'source="n_%s" target="n_%s">'
            '<mxGeometry relative="1" as="geometry"/></mxCell>' %
            (edge_n, esc_attr(label), style, src, tgt)
        )

    # легенда
    legend = (
        '<div style="font-family:Arial;font-size:12px;">'
        '<b>Легенда</b> (27 связей = таблица §1.2 ARCHITECTURE.md)<br/>'
        '• <b>Crow\'s foot:</b> <span style="font-family:monospace;">ERmany</span> — «многие», '
        '<span style="font-family:monospace;">ERone</span> — «один» (NOT NULL FK); '
        '«0..1» (ERoneOpt) — nullable FK<br/>'
        '• <b style="color:#922b21;">Пунктир</b> — связь без FK (журнал аудита переживает удаление) / view-join<br/>'
        '• Цвета: <span style="background:#dae8fc;padding:0 4px;">иерархия ОКС</span> '
        '<span style="background:#d5e8d4;padding:0 4px;">документы/версии</span> '
        '<span style="background:#fff2cc;padding:0 4px;">ТЭП</span> '
        '<span style="background:#ffe6cc;padding:0 4px;">аудит</span> '
        '<span style="background:#f0f0f0;padding:0 4px;">view</span><br/>'
        '• Бейджи: <span style="color:#b03000;font-weight:bold;">[PK]</span> primary key · '
        '<span style="color:#1a5276;font-weight:bold;">[FK]</span> foreign key (NOT NULL) · '
        '<span style="color:#2e86c1;">[FK?]</span> nullable FK · '
        '<span style="color:#7d6608;font-weight:bold;">[UQ]</span> unique · '
        '<span style="color:#6c3483;font-style:italic;">[gen]</span> generated column · '
        '<span style="color:#922b21;font-style:italic;">[без FK]</span> осознанно без FK (аудит)<br/>'
        '• Авто-связи триггерами: v1→v2→v3 и parent (trg_document_version_number); '
        'documents.current_version_id (trg_document_version_supersede — отката нет); '
        'buildings.stage_id по стилобату (trg_buildings_sync_stage / trg_stage_backfill_buildings); '
        'is_selected ровно один (trg_variant_select_single) и применяется к tec_fields (trg_variant_apply_selected)'
        '</div>')
    cells.append(
        '<mxCell id="legend" value="%s" style="rounded=0;whiteSpace=wrap;html=1;align=left;'
        'fillColor=#ffffff;strokeColor=#cccccc;fontColor=#333333;" vertex="1" parent="1">'
        '<mxGeometry x="60" y="1980" width="1400" height="190" as="geometry"/></mxCell>' % esc_attr(legend))

    xml = (
        '<mxfile host="app.diagrams.net" modified="%s" agent="generate_er_full.py" '
        'version="24.7.7">'
        '<diagram id="er-full-v2" name="ER full (все таблицы, поля RU, 27 связей)">'
        '<mxGraphModel dx="2200" dy="2000" grid="1" gridSize="10" guides="1" tooltips="1" '
        'connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="2100" pageHeight="2230" '
        'math="0" shadow="0">'
        '<root>'
        '<mxCell id="0"/>'
        '<mxCell id="1" parent="0"/>'
        '%s'
        '</root>'
        '</mxGraphModel>'
        '</diagram>'
        '</mxfile>' % (now, ''.join(cells))
    )
    return xml

def validate(xml, expected_tables, expected_edges):
    doc = minidom.parseString(xml)
    cells = doc.getElementsByTagName('mxCell')
    ids = [c.getAttribute('id') for c in cells if c.getAttribute('id')]
    assert len(ids) == len(set(ids)), 'duplicate mxCell ids'
    ids_set = set(ids)

    vertices = [c for c in cells if c.getAttribute('vertex') == '1']
    edges = [c for c in cells if c.getAttribute('edge') == '1']
    assert len(vertices) >= expected_tables + 3, 'vertices %d < %d' % (len(vertices), expected_tables + 3)
    assert len(edges) == expected_edges, 'edges %d != %d' % (len(edges), expected_edges)
    for e in edges:
        s, t = e.getAttribute('source'), e.getAttribute('target')
        assert s in ids_set, 'edge source missing: %s' % s
        assert t in ids_set, 'edge target missing: %s' % t

    # RU-перевод обязателен у каждого поля (кроме служебных строк view)
    for v in vertices:
        vid = v.getAttribute('id')
        if vid.startswith('n_'):
            val = v.getAttribute('value')
            name = vid[2:]
            spec = T[name]
            for f, ru, t, badge in spec['fields']:
                if not f:
                    continue
                if not ru:
                    raise AssertionError('нет RU-перевода: %s.%s' % (name, f))
    print('validate: OK — cells=%d, vertices=%d, edges=%d, xml parsed, RU-переводы у всех полей' %
          (len(cells), len(vertices), len(edges)))

def main():
    xml = build()
    validate(xml, len(T), len(EDGES))
    out = r'C:\Users\egoshinyd\Desktop\Проектаня документация\architecture\er_full.drawio'
    with open(out, 'w', encoding='utf-8') as f:
        f.write(xml)
    print('written: %s (%d bytes)' % (out, len(xml.encode('utf-8'))))

if __name__ == '__main__':
    main()
