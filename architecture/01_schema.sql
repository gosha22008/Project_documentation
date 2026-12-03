-- =====================================================================
-- RAG-система по проектной документации: схема хранения ПД (Supabase / PG15)
-- Файл: 01_schema.sql
-- Запуск: Supabase SQL Editor (или psql -f 01_schema.sql)
-- Состав: иерархия ОКС + версионность ПД + поля ТЭП (jsonb) + аудит + RLS
-- Нормативная основа полей: ПП РФ 87, приказы 446/пр, 117/пр, 341/пр,
-- 928/пр, СНиП 11-01-95 (перечень — done_work.md, раздел 4).
-- =====================================================================

create extension if not exists vector;

-- ---------------------------------------------------------------------
-- 0. Служебное: updated_at
-- ---------------------------------------------------------------------
create or replace function public.fn_set_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

-- ---------------------------------------------------------------------
-- 1. projects — проект (верхний уровень иерархии)
-- ---------------------------------------------------------------------
create table if not exists public.projects (
  id                  uuid primary key default gen_random_uuid(),
  owner_org           text not null,
  access_level        text not null default 'internal'
                      check (access_level in ('private','internal','public')),
  name                text not null,
  code                text not null unique,
  oks_type            text not null default 'unknown'
                      check (oks_type in ('linear','nonlinear','unknown')),
  fno_group_code      text check (fno_group_code is null or fno_group_code ~ '^[0-9]{2}\.[0-9]{2}$'),
  fno_classification  jsonb not null default '{}'::jsonb,  -- результат 7-зонного алгоритма (done_work.md §5)
  lifecycle_phase     text not null default 'design'
                      check (lifecycle_phase in ('design','expertise','construction','commissioning','operation','archive')),
  location            jsonb not null default '{}'::jsonb,
  attributes          jsonb not null default '{}'::jsonb,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  created_by          uuid
);

-- ---------------------------------------------------------------------
-- 2. buildings — ОКС / строение / секция / линейный объект.
--    Стилобат — тоже строка buildings с kind='stilobate'.
--    Секции ссылаются на неё через stilobate_id.
-- ---------------------------------------------------------------------
create table if not exists public.buildings (
  id                  uuid primary key default gen_random_uuid(),
  project_id          uuid not null references public.projects(id) on delete cascade,
  parent_building_id  uuid references public.buildings(id) on delete set null,
  stilobate_id        uuid references public.buildings(id) on delete set null,
  stage_id            uuid,  -- FK на stages добавим ALTER-ом (циклическая ссылка)
  kind                text not null
                      check (kind in ('stilobate','building','section','structure','linear','facility')),
  name                text not null,
  code                text,
  floors_count        int check (floors_count is null or floors_count > 0),
  height_m            numeric(8,2) check (height_m is null or height_m > 0),
  attributes          jsonb not null default '{}'::jsonb,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  unique (project_id, code),
  constraint chk_building_not_own_stilobate check (stilobate_id is null or stilobate_id <> id)
);

-- ---------------------------------------------------------------------
-- 3. stages — этапы строительства. Стилобат связывает строения в один этап.
-- ---------------------------------------------------------------------
create table if not exists public.stages (
  id             uuid primary key default gen_random_uuid(),
  project_id     uuid not null references public.projects(id) on delete cascade,
  stilobate_id   uuid references public.buildings(id) on delete set null,
  name           text not null,
  stage_number   int not null check (stage_number > 0),
  status         text not null default 'planned'
                 check (status in ('planned','design','expertise','construction','commissioned')),
  start_date     date,
  end_date       date,
  attributes     jsonb not null default '{}'::jsonb,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  unique (project_id, stage_number),
  constraint chk_stage_dates check (end_date is null or start_date is null or end_date >= start_date)
);

-- Циклическая FK: building.stage_id -> stages.id
do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'fk_buildings_stage'
  ) then
    alter table public.buildings
      add constraint fk_buildings_stage
      foreign key (stage_id) references public.stages(id) on delete set null;
  end if;
end;
$$;

-- ---------------------------------------------------------------------
-- 4. entrances — подъезды / помещения / части
-- ---------------------------------------------------------------------
create table if not exists public.entrances (
  id                uuid primary key default gen_random_uuid(),
  building_id       uuid not null references public.buildings(id) on delete cascade,
  entrance_number   int not null check (entrance_number > 0),
  name              text,
  floors_count      int check (floors_count is null or floors_count > 0),
  apartments_count  int check (apartments_count is null or apartments_count >= 0),
  lifts_count       int check (lifts_count is null or lifts_count >= 0),
  attributes        jsonb not null default '{}'::jsonb,  -- напр. {"lifts_by_type":{"пассажирский":2,"грузовой":1}}
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  unique (building_id, entrance_number)
);

-- ---------------------------------------------------------------------
-- 5. documents — карточка документа (шифр/раздел ПД).
--    Нужна для UNIQUE(document_id, version_number) и группировки версий.
-- ---------------------------------------------------------------------
create table if not exists public.documents (
  id                  uuid primary key default gen_random_uuid(),
  project_id          uuid not null references public.projects(id) on delete cascade,
  building_id         uuid references public.buildings(id) on delete set null,
  stage_id            uuid references public.stages(id) on delete set null,
  code                text not null,   -- шифр, напр. 123-24-АР
  title               text not null,
  doc_type            text not null
                      check (doc_type in ('pd_section','cadastral_xml','drawing','expertise_conclusion','permit','contract','other')),
  section_code        text,            -- ПЗ, АР, КР, ИОС, ПОКР, ООД, СМ, ПБ, ЭЭ, ГОЧС
  fno_group_code      text check (fno_group_code is null or fno_group_code ~ '^[0-9]{2}\.[0-9]{2}$'),
  current_version_id  uuid,            -- FK добавим после document_versions
  attributes          jsonb not null default '{}'::jsonb,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  unique (project_id, code)
);

-- ---------------------------------------------------------------------
-- 6. document_versions — версии ПД (v1, v2, v3...)
--    version_number заполняется триггером; parent_version_id — цепочка.
--    Каждая новая версия автоматически становится актуальной
--    (documents.current_version_id, триггер C); отката нет — история
--    не изменяется, все версии хранятся.
-- ---------------------------------------------------------------------
create table if not exists public.document_versions (
  id                        uuid primary key default gen_random_uuid(),
  document_id               uuid not null references public.documents(id) on delete cascade,
  project_id                uuid not null references public.projects(id) on delete cascade,
  building_id               uuid references public.buildings(id) on delete set null,
  stage_id                  uuid references public.stages(id) on delete set null,
  version_number            int not null check (version_number > 0),
   version_label             text generated always as ('v' || version_number) stored,
   parent_version_id         uuid,
   status                    text not null default 'draft'
                            check (status in ('draft','on_expertise','approved','archive','superseded')),
  lifecycle_phase           text not null default 'design'
                            check (lifecycle_phase in ('design','expertise','construction','commissioning','operation','archive')),
  change_reason             text,
  file_path                 text not null,
  file_hash                 text,
  file_size                 bigint check (file_size is null or file_size >= 0),
  mime_type                 text,
  source_kind               text check (source_kind in ('pdf','xml','jpg','other')),
  valid_from                timestamptz not null default now(),
  valid_to                  timestamptz,
  created_at                timestamptz not null default now(),
  created_by                uuid,
  approved_at               timestamptz,
  approved_by               uuid,
  metadata                  jsonb not null default '{}'::jsonb,
  constraint uq_document_version unique (document_id, version_number),
  constraint uq_version_id_document unique (id, document_id),
  constraint fk_parent_same_document
    foreign key (parent_version_id, document_id)
    references public.document_versions(id, document_id) on delete restrict,
   constraint chk_parent_not_self check (parent_version_id is null or parent_version_id <> id),
   constraint chk_valid_interval check (valid_to is null or valid_to >= valid_from)
);

-- для БД, созданных до удаления колонки (идемпотентный drop)
alter table public.document_versions drop column if exists restored_from_version_id;

do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'fk_documents_current_version'
  ) then
    alter table public.documents
      add constraint fk_documents_current_version
      foreign key (current_version_id) references public.document_versions(id) on delete set null;
  end if;
end;
$$;

-- ---------------------------------------------------------------------
-- 7. tec_field_catalog — справочник кодов полей ТЭП.
--    Значения НЕ нормализуются: справочник только запрещает выдумывать поля.
-- ---------------------------------------------------------------------
create table if not exists public.tec_field_catalog (
  field_code    text primary key,
  field_name    text not null,
  field_group   text not null
                check (field_group in ('basic','housing','energy','linear','industry','housing_snip','expertise')),
  unit          text,
  value_type    text not null default 'scalar'
                check (value_type in ('scalar','array','object')),
  fno_groups    text[] not null default '{}',  -- применимость к 76 группам ФНО (928/пр)
  norm_ref      text,
  description   text,
  created_at    timestamptz not null default now()
);

-- ---------------------------------------------------------------------
-- 8. tec_fields — значения ТЭП в разрезе версии ПД и уровня иерархии.
--    field_data — jsonb: скаляр, массив ([17,17,25]) или объект.
-- ---------------------------------------------------------------------
create table if not exists public.tec_fields (
  id                    uuid primary key default gen_random_uuid(),
  document_version_id   uuid not null references public.document_versions(id) on delete cascade,
  project_id            uuid not null references public.projects(id) on delete cascade,
  building_id           uuid references public.buildings(id) on delete cascade,
  stage_id              uuid references public.stages(id) on delete set null,
  entrance_id           uuid references public.entrances(id) on delete set null,
  field_code            text not null references public.tec_field_catalog(field_code),
  field_group           text,
  field_data            jsonb not null,
  value_type            text,
  unit                  text,
  confidence            numeric(3,2) not null default 0 check (confidence >= 0 and confidence <= 1),
  extraction_method     text not null
                        check (extraction_method in ('llm','manual','ocr','xml_parser','vlm','import')),
  source_page           int check (source_page is null or source_page > 0),
  source_fragment       text,
  source_bbox           jsonb,
  needs_review          boolean not null default false,
  review_status         text not null default 'pending'
                        check (review_status in ('pending','accepted','rejected','edited')),
  reviewed_by           uuid,
  reviewed_at           timestamptz,
  embedding             vector(1024),   -- BGE-M3 (done_work.md §2)
  extraction_run_id     uuid,           -- идемпотентность пайплайна
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);

-- ---------------------------------------------------------------------
-- 9. tec_field_variants — варианты значения от LLM (2-3 строки на поле).
--    Отдельные строки, а не jsonb-массив: нужны confidence/модель/источник
--    на каждый вариант и выбор победителя.
-- ---------------------------------------------------------------------
create table if not exists public.tec_field_variants (
  id                          uuid primary key default gen_random_uuid(),
  tec_field_id                uuid not null references public.tec_fields(id) on delete cascade,
  variant_index               smallint not null check (variant_index between 1 and 20),
  value                       jsonb not null,
  confidence                  numeric(3,2) not null default 0 check (confidence >= 0 and confidence <= 1),
  extraction_method           text not null
                              check (extraction_method in ('llm','manual','ocr','xml_parser','vlm','import')),
  source_document_version_id  uuid references public.document_versions(id) on delete set null,
  source_page                 int,
  source_fragment             text,
  source_bbox                 jsonb,
  model_name                  text,   -- напр. qwen2.5vl:32b
  prompt_version              text,
  is_selected                 boolean not null default false,
  created_at                  timestamptz not null default now(),
  unique (tec_field_id, variant_index)
);

-- ---------------------------------------------------------------------
-- 10. tec_field_history — append-only аудит правок (llm / manual / ocr / xml / import)
-- ---------------------------------------------------------------------
create table if not exists public.tec_field_history (
  id                   bigserial primary key,
  tec_field_id         uuid,  -- без FK: журнал переживает удаление поля (id сохраняется в old_data)
  document_version_id  uuid,
  project_id           uuid,
  field_code           text,
   operation            text not null
                        check (operation in ('insert','update','delete','review','select_variant')),
  old_data             jsonb,
  new_data             jsonb,
  changed_fields       text[],
  old_confidence       numeric(3,2),
  new_confidence       numeric(3,2),
  actor_id             uuid,
  actor_type           text not null default 'system'
                       check (actor_type in ('user','llm','system','import')),
   change_source        text not null default 'system'
                        check (change_source in ('llm','manual','ocr','xml_parser','vlm','import','system')),
  comment              text,
  changed_at           timestamptz not null default now()
);

-- =====================================================================
-- ИНДЕКСЫ
-- =====================================================================
-- btree по FK
create index if not exists idx_buildings_project          on public.buildings(project_id);
create index if not exists idx_buildings_parent           on public.buildings(parent_building_id);
create index if not exists idx_buildings_stilobate        on public.buildings(stilobate_id);
create index if not exists idx_buildings_stage            on public.buildings(stage_id);
create index if not exists idx_stages_project             on public.stages(project_id);
create index if not exists idx_stages_stilobate           on public.stages(stilobate_id);
create index if not exists idx_entrances_building         on public.entrances(building_id);
create index if not exists idx_documents_project          on public.documents(project_id);
create index if not exists idx_documents_building         on public.documents(building_id);
create index if not exists idx_documents_stage            on public.documents(stage_id);
create index if not exists idx_documents_type             on public.documents(project_id, doc_type);
create index if not exists idx_versions_document          on public.document_versions(document_id);
create index if not exists idx_versions_parent            on public.document_versions(parent_version_id);
create index if not exists idx_versions_project_created   on public.document_versions(project_id, created_at desc);
create index if not exists idx_tec_fields_version         on public.tec_fields(document_version_id);
create index if not exists idx_tec_fields_project         on public.tec_fields(project_id);
create index if not exists idx_tec_fields_building        on public.tec_fields(building_id);
create index if not exists idx_tec_fields_stage           on public.tec_fields(stage_id);
create index if not exists idx_tec_fields_entrance        on public.tec_fields(entrance_id);
create index if not exists idx_tec_fields_code            on public.tec_fields(field_code);
create index if not exists idx_variants_field             on public.tec_field_variants(tec_field_id);
create index if not exists idx_history_field              on public.tec_field_history(tec_field_id, changed_at desc);
create index if not exists idx_history_version            on public.tec_field_history(document_version_id);
create index if not exists idx_history_changed            on public.tec_field_history(changed_at desc);

-- GIN по jsonb
create index if not exists idx_projects_location_gin      on public.projects using gin (location);
create index if not exists idx_projects_attributes_gin    on public.projects using gin (attributes);
create index if not exists idx_buildings_attributes_gin   on public.buildings using gin (attributes);
create index if not exists idx_documents_attributes_gin   on public.documents using gin (attributes);
create index if not exists idx_tec_fields_data_gin        on public.tec_fields using gin (field_data jsonb_path_ops);
create index if not exists idx_variants_value_gin         on public.tec_field_variants using gin (value jsonb_path_ops);
create index if not exists idx_versions_metadata_gin      on public.document_versions using gin (metadata);

-- частичные и составные
create index if not exists idx_tec_fields_needs_review    on public.tec_fields(needs_review) where needs_review;
create index if not exists idx_versions_approved          on public.document_versions(document_id) where status = 'approved';
create index if not exists idx_history_actor              on public.tec_field_history(actor_id) where actor_id is not null;
create index if not exists idx_tec_fields_review_queue    on public.tec_fields(field_code, confidence desc) where needs_review;
create index if not exists idx_projects_owner             on public.projects(owner_org);

-- одно значение поля на цель (версия + поле + строение + подъезд)
create unique index if not exists uq_tec_field_target
  on public.tec_fields(document_version_id, field_code, building_id, entrance_id) nulls not distinct;

-- один стилобат = один этап
create unique index if not exists uq_stage_stilobate
  on public.stages(stilobate_id) where stilobate_id is not null;

-- выбранный вариант — ровно один
create unique index if not exists uq_variant_selected
  on public.tec_field_variants(tec_field_id) where is_selected;

-- векторный поиск по извлечённым полям (done_work.md §2)
create index if not exists idx_tec_fields_embedding
  on public.tec_fields using hnsw (embedding vector_cosine_ops);

-- =====================================================================
-- ТРИГГЕРЫ
-- =====================================================================

-- updated_at
drop trigger if exists trg_projects_updated on public.projects;
create trigger trg_projects_updated before update on public.projects
  for each row execute function public.fn_set_updated_at();

drop trigger if exists trg_buildings_updated on public.buildings;
create trigger trg_buildings_updated before update on public.buildings
  for each row execute function public.fn_set_updated_at();

drop trigger if exists trg_stages_updated on public.stages;
create trigger trg_stages_updated before update on public.stages
  for each row execute function public.fn_set_updated_at();

drop trigger if exists trg_entrances_updated on public.entrances;
create trigger trg_entrances_updated before update on public.entrances
  for each row execute function public.fn_set_updated_at();

drop trigger if exists trg_documents_updated on public.documents;
create trigger trg_documents_updated before update on public.documents
  for each row execute function public.fn_set_updated_at();

drop trigger if exists trg_tec_fields_updated on public.tec_fields;
create trigger trg_tec_fields_updated before update on public.tec_fields
  for each row execute function public.fn_set_updated_at();

-- B. Автонумерация версий: v1 -> v2 -> v3; parent = последняя версия
create or replace function public.fn_document_version_number()
returns trigger
language plpgsql
as $$
declare
  v_next   int;
  v_parent uuid;
begin
  if new.version_number is null or new.version_number <= 0 then
    -- защита от гонки при параллельной вставке версий одного документа
    perform pg_advisory_xact_lock(hashtext(new.document_id::text));

    select coalesce(max(version_number), 0) + 1
      into v_next
      from public.document_versions
     where document_id = new.document_id;

    new.version_number := v_next;
  end if;

  if new.parent_version_id is null then
    select id
      into v_parent
      from public.document_versions
     where document_id = new.document_id
     order by version_number desc
     limit 1;

    new.parent_version_id := v_parent;  -- для v1 останется null
  end if;

  return new;
end;
$$;

drop trigger if exists trg_document_version_number on public.document_versions;
create trigger trg_document_version_number
  before insert on public.document_versions
  for each row execute function public.fn_document_version_number();

-- C. Автоактуализация: каждая новая версия сразу становится текущей.
--    documents.current_version_id = новая версия; прежние approved —
--    superseded с valid_to. Отката нет: история версий не изменяется.
create or replace function public.fn_document_version_supersede()
returns trigger
language plpgsql
as $$
begin
  update public.document_versions
     set status   = 'superseded',
         valid_to = coalesce(valid_to, new.valid_from)
   where document_id = new.document_id
     and id <> new.id
     and status = 'approved';

  update public.documents
     set current_version_id = new.id
   where id = new.document_id;
  return new;
end;
$$;

drop trigger if exists trg_document_version_supersede on public.document_versions;
create trigger trg_document_version_supersede
  after insert on public.document_versions
  for each row execute function public.fn_document_version_supersede();

-- D. Стилобат -> этап: строения на одном стилобате попадают в один этап
create or replace function public.fn_buildings_sync_stage()
returns trigger
language plpgsql
as $$
begin
  if new.stilobate_id is not null and new.stage_id is null then
    select s.id
      into new.stage_id
      from public.stages s
     where s.stilobate_id = new.stilobate_id
     order by s.stage_number
     limit 1;
  end if;
  return new;
end;
$$;

drop trigger if exists trg_buildings_sync_stage on public.buildings;
create trigger trg_buildings_sync_stage
  before insert or update of stilobate_id on public.buildings
  for each row execute function public.fn_buildings_sync_stage();

-- D2. Обратная синхронизация: этап создан позже строений
create or replace function public.fn_stage_backfill_buildings()
returns trigger
language plpgsql
as $$
begin
  if new.stilobate_id is not null then
    update public.buildings
       set stage_id = new.id
     where stilobate_id = new.stilobate_id
       and stage_id is null;
  end if;
  return new;
end;
$$;

drop trigger if exists trg_stage_backfill_buildings on public.stages;
create trigger trg_stage_backfill_buildings
  after insert or update of stilobate_id on public.stages
  for each row execute function public.fn_stage_backfill_buildings();

-- E. Наследование цели/каталога + автопометка needs_review
create or replace function public.fn_tec_fields_defaults()
returns trigger
language plpgsql
as $$
declare
  v_catalog public.tec_field_catalog%rowtype;
  v_dv      public.document_versions%rowtype;
begin
  select * into v_catalog from public.tec_field_catalog where field_code = new.field_code;
  if found then
    new.field_group := coalesce(new.field_group, v_catalog.field_group);
    new.value_type  := coalesce(new.value_type, v_catalog.value_type);
    new.unit        := coalesce(new.unit, v_catalog.unit);
  end if;

  -- цель поля наследуется от версии документа, если не задана явно
  select * into v_dv from public.document_versions where id = new.document_version_id;
  if found then
    new.project_id  := coalesce(new.project_id, v_dv.project_id);
    new.building_id := coalesce(new.building_id, v_dv.building_id);
    new.stage_id    := coalesce(new.stage_id, v_dv.stage_id);
  end if;

  -- политика качества: низкая уверенность -> на проверку
  if new.confidence < 0.70 and new.review_status = 'pending' then
    new.needs_review := true;
  end if;

  return new;
end;
$$;

drop trigger if exists trg_tec_fields_defaults on public.tec_fields;
create trigger trg_tec_fields_defaults
  before insert or update on public.tec_fields
  for each row execute function public.fn_tec_fields_defaults();

-- F. Аудит правок ТЭП -> tec_field_history
create or replace function public.fn_tec_fields_audit()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  v_old     jsonb;
  v_new     jsonb;
  v_changed text[];
  v_actor   uuid;
  v_actor_type text;
  v_source  text;
  v_op      text;
  v_field   uuid;
  v_doc     uuid;
  v_project uuid;
  v_code    text;
  v_method  text;
  v_old_conf numeric(3,2);
  v_new_conf numeric(3,2);
begin
  v_actor := nullif(current_setting('request.jwt.claim.sub', true), '')::uuid;

  if tg_op = 'DELETE' then
    v_old := to_jsonb(old) - 'embedding';
    v_new := null;
    v_op  := 'delete';
    v_field := null;  -- строки tec_fields уже нет: id останется в old_data
    v_doc := old.document_version_id;
    v_project := old.project_id;
    v_code := old.field_code;
    v_method := old.extraction_method;
    v_old_conf := old.confidence;
    v_new_conf := null;
  elsif tg_op = 'INSERT' then
    v_old := null;
    v_new := to_jsonb(new) - 'embedding';
    v_op  := 'insert';
    v_field := new.id;
    v_doc := new.document_version_id;
    v_project := new.project_id;
    v_code := new.field_code;
    v_method := new.extraction_method;
    v_old_conf := null;
    v_new_conf := new.confidence;
  else
    v_old := to_jsonb(old) - 'embedding';
    v_new := to_jsonb(new) - 'embedding';
    v_op  := 'update';
    v_field := new.id;
    v_doc := new.document_version_id;
    v_project := new.project_id;
    v_code := new.field_code;
    v_method := new.extraction_method;
    v_old_conf := old.confidence;
    v_new_conf := new.confidence;

    select coalesce(array_agg(k order by k), '{}')
      into v_changed
      from (
        select key as k from jsonb_each(v_old)
        union
        select key as k from jsonb_each(v_new)
      ) keys
     where (v_old -> k) is distinct from (v_new -> k)
       and k not in ('updated_at', 'embedding');

    -- только служебное поле updated_at — не засоряем журнал
    if coalesce(array_length(v_changed, 1), 0) = 0 then
      return new;
    end if;
  end if;

  v_actor_type := case
    when v_actor is not null then 'user'
    when v_method in ('llm','vlm') then 'llm'
    else 'system'
  end;

  v_source := coalesce(
    nullif(current_setting('app.change_source', true), ''),
    case
      when v_actor is not null then 'manual'
      when v_method = 'llm' then 'llm'
      when v_method = 'vlm' then 'vlm'
      when v_method = 'ocr' then 'ocr'
      when v_method = 'xml_parser' then 'xml_parser'
      when v_method = 'import' then 'import'
      else 'system'
    end
  );

  insert into public.tec_field_history (
    tec_field_id, document_version_id, project_id, field_code, operation,
    old_data, new_data, changed_fields, old_confidence, new_confidence,
    actor_id, actor_type, change_source, comment
  )
  values (
    v_field, v_doc, v_project, v_code, v_op,
    v_old, v_new, v_changed, v_old_conf, v_new_conf,
    v_actor, v_actor_type, v_source,
    nullif(current_setting('app.change_comment', true), '')
  );

  if tg_op = 'DELETE' then
    return old;
  end if;
  return new;
end;
$$;

drop trigger if exists trg_tec_fields_audit on public.tec_fields;
create trigger trg_tec_fields_audit
  after insert or update or delete on public.tec_fields
  for each row execute function public.fn_tec_fields_audit();

-- G. Ровно один выбранный вариант значения
create or replace function public.fn_variant_select_single()
returns trigger
language plpgsql
as $$
begin
  if new.is_selected then
    update public.tec_field_variants
       set is_selected = false
     where tec_field_id = new.tec_field_id
       and id is distinct from new.id
       and is_selected;
  end if;
  return new;
end;
$$;

drop trigger if exists trg_variant_select_single on public.tec_field_variants;
create trigger trg_variant_select_single
  before insert or update of is_selected on public.tec_field_variants
  for each row execute function public.fn_variant_select_single();

-- G2. Выбор варианта применяется к каноническому полю.
--     В автономном режиме выбор делает пайплайн: is_selected=true
--     у варианта с max(confidence). Ручной выбор (ре-экстракция,
--     редкий сценарий) использует тот же механизм.
--     Аудит изменения tec_fields делает trg_tec_fields_audit.
create or replace function public.fn_variant_apply_selected()
returns trigger
language plpgsql
as $$
declare
  v_actor uuid;
begin
  if new.is_selected then
    v_actor := nullif(current_setting('request.jwt.claim.sub', true), '')::uuid;
    update public.tec_fields
       set field_data       = new.value,
           confidence       = new.confidence,
           extraction_method = new.extraction_method,
           needs_review     = false,
           review_status    = 'edited',
           reviewed_by      = v_actor,
           reviewed_at      = now()
     where id = new.tec_field_id;
  end if;
  return new;
end;
$$;

drop trigger if exists trg_variant_apply_selected on public.tec_field_variants;
create trigger trg_variant_apply_selected
  after update of is_selected on public.tec_field_variants
  for each row execute function public.fn_variant_apply_selected();

-- H. Журнал аудита append-only
create or replace function public.fn_history_append_only()
returns trigger
language plpgsql
as $$
begin
  raise exception 'tec_field_history is append-only';
end;
$$;

drop trigger if exists trg_history_append_only on public.tec_field_history;
create trigger trg_history_append_only
  before update or delete on public.tec_field_history
  for each row execute function public.fn_history_append_only();

-- =====================================================================
-- RLS (Supabase): доступ по owner_org / access_level
-- Вне Supabase auth.jwt() отсутствует — это нормально для SQL Editor.
-- =====================================================================
create or replace function public.fn_project_allowed(p_project_id uuid)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
      from public.projects p
     where p.id = p_project_id
       and (
         p.access_level = 'public'
         or p.owner_org = coalesce(auth.jwt() ->> 'org_id', '')
       )
  );
$$;

alter table public.projects            enable row level security;
alter table public.buildings           enable row level security;
alter table public.stages              enable row level security;
alter table public.entrances           enable row level security;
alter table public.documents           enable row level security;
alter table public.document_versions   enable row level security;
alter table public.tec_field_catalog   enable row level security;
alter table public.tec_fields          enable row level security;
alter table public.tec_field_variants  enable row level security;
alter table public.tec_field_history   enable row level security;

drop policy if exists projects_read on public.projects;
create policy projects_read on public.projects for select
  using (access_level = 'public' or owner_org = coalesce(auth.jwt() ->> 'org_id', ''));
drop policy if exists projects_write on public.projects;
create policy projects_write on public.projects for all
  using (owner_org = coalesce(auth.jwt() ->> 'org_id', ''))
  with check (owner_org = coalesce(auth.jwt() ->> 'org_id', ''));

drop policy if exists buildings_all on public.buildings;
create policy buildings_all on public.buildings for all
  using (public.fn_project_allowed(project_id))
  with check (public.fn_project_allowed(project_id));

drop policy if exists stages_all on public.stages;
create policy stages_all on public.stages for all
  using (public.fn_project_allowed(project_id))
  with check (public.fn_project_allowed(project_id));

drop policy if exists documents_all on public.documents;
create policy documents_all on public.documents for all
  using (public.fn_project_allowed(project_id))
  with check (public.fn_project_allowed(project_id));

drop policy if exists versions_all on public.document_versions;
create policy versions_all on public.document_versions for all
  using (public.fn_project_allowed(project_id))
  with check (public.fn_project_allowed(project_id));

drop policy if exists entrances_all on public.entrances;
create policy entrances_all on public.entrances for all
  using (exists (
    select 1 from public.buildings b
     where b.id = building_id and public.fn_project_allowed(b.project_id)
  ))
  with check (exists (
    select 1 from public.buildings b
     where b.id = building_id and public.fn_project_allowed(b.project_id)
  ));

drop policy if exists tec_fields_all on public.tec_fields;
create policy tec_fields_all on public.tec_fields for all
  using (public.fn_project_allowed(project_id))
  with check (public.fn_project_allowed(project_id));

drop policy if exists variants_all on public.tec_field_variants;
create policy variants_all on public.tec_field_variants for all
  using (exists (
    select 1 from public.tec_fields f
     where f.id = tec_field_id and public.fn_project_allowed(f.project_id)
  ))
  with check (exists (
    select 1 from public.tec_fields f
     where f.id = tec_field_id and public.fn_project_allowed(f.project_id)
  ));

drop policy if exists history_read on public.tec_field_history;
create policy history_read on public.tec_field_history for select
  using (public.fn_project_allowed(project_id));

drop policy if exists catalog_read on public.tec_field_catalog;
create policy catalog_read on public.tec_field_catalog for select
  using (true);
-- =====================================================================
-- SEED: справочник полей ТЭП (done_work.md, раздел 4)
-- =====================================================================
insert into public.tec_field_catalog
  (field_code, field_name, field_group, unit, value_type, fno_groups, norm_ref)
values
  -- 4.1 Базовые (ПП 87 п.10 «м»)
  ('build_area',                     'Площадь застройки',                                       'basic',        'м²',      'scalar', '{}', 'ПП РФ 87 п.10 «м»'),
  ('total_area',                     'Общая площадь',                                           'basic',        'м²',      'scalar', '{}', 'ПП РФ 87 п.10 «м»'),
  ('construction_volume_total',      'Строительный объём всего',                                'basic',        'м³',      'scalar', '{}', 'ПП РФ 87 п.10 «м»'),
  ('construction_volume_aboveground','Строительный объём надземной части',                      'basic',        'м³',      'scalar', '{}', 'ПП РФ 87 п.10 «м»'),
  ('floors_count',                   'Количество этажей',                                       'basic',        'эт.',     'scalar', '{}', '446/пр Разд.6'),
  ('floors_underground_count',       'Количество подземных этажей',                             'basic',        'эт.',     'scalar', '{}', '446/пр Разд.6'),
  ('building_height',                'Высота здания',                                           'basic',        'м',       'scalar', '{}', '446/пр Разд.6'),
  ('object_kind',                    'Вид объекта',                                             'basic',        null,      'scalar', '{}', 'ПП РФ 87 п.10'),
  ('object_purpose',                 'Назначение объекта',                                      'basic',        null,      'scalar', '{}', 'ПП РФ 87 п.10'),
  ('cadastral_number',               'Кадастровый номер',                                       'basic',        null,      'scalar', '{}', 'ПП РФ 87 п.10'),
  ('nonresidential_area',            'Площадь нежилых помещений',                               'basic',        'м²',      'scalar', '{}', '446/пр Разд.6'),
  ('nonresidential_premises_count',  'Количество нежилых помещений',                            'basic',        'шт.',     'scalar', '{}', '446/пр Разд.6'),
  ('builtin_attached_area',          'Площадь встроенно-пристроенных помещений',                'basic',        'м²',      'scalar', '{}', '446/пр Разд.6'),
  ('buildings_count',                'Количество зданий/сооружений',                            'basic',        'шт.',     'scalar', '{}', 'ПП РФ 87 п.10 «м»'),
  ('ito_systems',                    'Сети и системы ИТО (лифты, эскалаторы, подъёмники)',      'basic',        null,      'object', '{}', '446/пр Разд.6'),
  ('foundation_materials',           'Материалы фундаментов',                                   'basic',        null,      'scalar', '{}', 'ПП РФ 87 п.10 «м»'),
  ('wall_materials',                 'Материалы стен',                                          'basic',        null,      'scalar', '{}', 'ПП РФ 87 п.10 «м»'),
  ('floor_materials',                'Материалы перекрытий',                                    'basic',        null,      'scalar', '{}', 'ПП РФ 87 п.10 «м»'),
  ('roof_materials',                 'Материалы кровли',                                        'basic',        null,      'scalar', '{}', 'ПП РФ 87 п.10 «м»'),
  ('other_indicators',               'Иные показатели',                                         'basic',        null,      'object', '{}', 'ПП РФ 87 п.10 «м»'),
  ('tech_plan_date',                 'Дата подготовки техплана',                                'basic',        null,      'scalar', '{}', '446/пр'),
  ('cadastral_engineer_snils',       'СНИЛС кадастрового инженера',                             'basic',        null,      'scalar', '{}', '446/пр'),

  -- 4.2 Жильё и общественные (446/пр Разд.6, 117/пр Разд.II)
  ('residential_area',               'Общая площадь жилых помещений',                           'housing',      'м²',      'scalar', '{01.02,03.02}', '446/пр Разд.6, 117/пр Разд.II'),
  ('residential_area_with_balcony',  'Общая площадь жилых помещений с балконами',               'housing',      'м²',      'scalar', '{01.02}', '446/пр Разд.6'),
  ('residential_area_without_balcony','Общая площадь жилых помещений без балконов',             'housing',      'м²',      'scalar', '{01.02}', '446/пр Разд.6'),
  ('residential_premises_count',     'Количество жилых помещений/квартир',                      'housing',      'шт.',     'scalar', '{01.02,03.02}', '446/пр Разд.6'),
  ('apartments_1k',                  'Количество 1-комнатных квартир',                          'housing',      'шт.',     'scalar', '{01.02}', '446/пр Разд.6'),
  ('apartments_2k',                  'Количество 2-комнатных квартир',                          'housing',      'шт.',     'scalar', '{01.02}', '446/пр Разд.6'),
  ('apartments_3k',                  'Количество 3-комнатных квартир',                          'housing',      'шт.',     'scalar', '{01.02}', '446/пр Разд.6'),
  ('apartments_4k',                  'Количество 4-комнатных квартир',                          'housing',      'шт.',     'scalar', '{01.02}', '446/пр Разд.6'),
  ('apartments_5plus',               'Количество квартир 5+ комнат',                            'housing',      'шт.',     'scalar', '{01.02}', '446/пр Разд.6'),
  ('sections_count',                 'Количество секций',                                       'housing',      'шт.',     'scalar', '{01.02}', '446/пр Разд.6'),
  ('nonresidential_total_area',      'Общая площадь нежилых помещений (в т.ч. общее имущество МКД)','housing',  'м²',      'scalar', '{01.02}', '446/пр Разд.6'),
  ('common_property_area',           'Площадь общего имущества МКД',                            'housing',      'м²',      'scalar', '{01.02}', '446/пр Разд.6'),
  ('seats_count',                    'Количество мест',                                         'housing',      'шт.',     'scalar', '{02.03,02.04,03.01,03.02,03.03,03.04}', '446/пр Разд.6'),
  ('parking_spaces_count',           'Количество машино-мест',                                  'housing',      'шт.',     'scalar', '{01.02,01.04,01.05}', '446/пр Разд.6'),

  -- 4.3 Энергоэффективность (117/пр п.5, 446/пр п.6)
  ('energy_class',                   'Класс энергоэффективности',                               'energy',       null,      'scalar', '{01.02,02.03,03.01}', '117/пр п.5'),
  ('specific_heat_consumption',      'Удельный расход тепловой энергии на 1 кв. м',             'energy',       'кВт·ч/м²','scalar', '{01.02}', '117/пр п.5, 446/пр п.6'),
  ('insulation_materials',           'Материалы утепления наружных ограждающих конструкций',    'energy',       null,      'scalar', '{}', '117/пр п.5'),
  ('light_openings_filling',         'Заполнение световых проёмов',                             'energy',       null,      'scalar', '{}', '117/пр п.5'),

  -- 4.4 Линейные (ПП 87 п.34 «е», 446/пр Разд.7)
  ('length_km',                      'Протяжённость',                                           'linear',       'км',      'scalar', '{04.01,04.02,04.03,04.04,04.06,04.07,05.05,12.01,12.02}', 'ПП РФ 87 п.34 «е»'),
  ('section_length_m',               'Протяжённость участка/части',                             'linear',       'м',       'scalar', '{04.01,04.02,04.03,04.04,04.06,04.07,05.05,12.01,12.02}', '446/пр Разд.7'),
  ('category_class',                 'Категория (класс)',                                       'linear',       null,      'scalar', '{04.01,04.04}', '446/пр Разд.7'),
  ('design_capacity',                'Проектная мощность',                                      'linear',       null,      'scalar', '{04.01,04.02,04.03,04.04,04.05,04.07,12.01,12.02}', '446/пр Разд.7'),
  ('throughput',                     'Пропускная способность',                                  'linear',       null,      'scalar', '{04.01,04.02,04.03,04.04,12.01}', '446/пр Разд.7'),
  ('freight_intensity',              'Грузонапряжённость',                                      'linear',       null,      'scalar', '{04.04}', '446/пр Разд.7'),
  ('traffic_intensity',              'Интенсивность движения',                                  'linear',       null,      'scalar', '{04.01}', '446/пр Разд.7'),
  ('power_line_type',                'Тип ЛЭП (КЛ/ВЛ/КВЛ)',                                     'linear',       null,      'scalar', '{05.05,12.01}', '446/пр Разд.7'),
  ('voltage_level',                  'Уровень напряжения ЛЭП',                                  'linear',       'кВ',      'scalar', '{05.05,12.01}', '446/пр Разд.7'),
  ('pipe_diameter',                  'Диаметры трубопроводов',                                  'linear',       'мм',      'array',  '{04.07,12.01,12.02}', '446/пр Разд.7'),
  ('pipes_count',                    'Количество трубопроводов',                                'linear',       'шт.',     'scalar', '{04.07,12.01,12.02}', '446/пр Разд.7'),
  ('pipe_material',                  'Материалы труб',                                          'linear',       null,      'scalar', '{04.07,12.01,12.02}', '446/пр Разд.7'),
  ('uds_element_name',               'Наименование элемента УДС',                               'linear',       null,      'scalar', '{04.01}', '446/пр Разд.7'),
  ('uds_building_type_number',       'Тип и номер здания УДС',                                  'linear',       null,      'scalar', '{04.01}', '446/пр Разд.7'),

  -- 4.5 Промышленность (СНиП 11-01-95 Прил. В)
  ('enterprise_capacity',            'Мощность предприятия',                                    'industry',     null,      'scalar', '{05.01,05.02,05.03,05.04,06.01,06.02,06.03,06.04,07.01,07.02,07.03,07.04,07.05,07.06,07.07,07.08,07.09,07.10,07.11,08.01,08.02,08.03,08.04,08.05,08.06,08.07,09.01,09.02,10.01,10.02,10.03,10.04,10.05,10.06,10.07,10.08,10.09,11.01,11.02,11.03,11.04,11.05}', 'СНиП 11-01-95 Прил. В'),
  ('annual_output_natural',          'Годовой выпуск продукции (натуральный)',                  'industry',     null,      'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('annual_output_value',            'Годовой выпуск продукции (стоимостной)',                  'industry',     'руб.',    'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('specific_electricity_consumption','Удельный расход электроэнергии',                          'industry',     'кВт·ч',   'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('specific_water_consumption',     'Удельный расход воды',                                    'industry',     'м³',      'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('specific_gas_consumption',       'Удельный расход газа',                                    'industry',     'м³',      'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('specific_mazut_consumption',     'Удельный расход мазута',                                  'industry',     'т',       'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('specific_coal_consumption',      'Удельный расход угля',                                    'industry',     'т',       'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('build_coefficient',              'Коэффициент застройки',                                   'industry',     'доли',    'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('land_area_ha',                   'Общая площадь участка',                                   'industry',     'га',      'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('output_per_worker_value',        'Годовой выпуск на работающего (стоимостной)',             'industry',     'руб./чел.','scalar','{}', 'СНиП 11-01-95 Прил. В'),
  ('output_per_worker_natural',      'Годовой выпуск на работающего (натуральный)',             'industry',     null,      'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('specific_capex',                 'Удельные капитальные вложения',                           'industry',     'руб.',    'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('opf_cost',                       'Стоимость основных производственных фондов',              'industry',     'руб.',    'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('production_cost',                'Себестоимость продукции',                                 'industry',     'руб.',    'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('balance_profit',                 'Балансовая прибыль',                                      'industry',     'руб.',    'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('net_profit',                     'Чистая прибыль',                                          'industry',     'руб.',    'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('profitability',                  'Рентабельность',                                          'industry',     '%',       'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('npv',                            'Внутренняя норма доходности (ВНД)',                       'industry',     '%',       'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('payback_period',                 'Срок окупаемости',                                        'industry',     'лет',     'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('loan_repayment_period',          'Срок погашения кредита',                                  'industry',     'лет',     'scalar', '{}', 'СНиП 11-01-95 Прил. В'),
  ('employees_count',                'Численность работающих',                                  'industry',     'чел.',    'scalar', '{}', 'СНиП 11-01-95 Прил. В'),

  -- 4.6 Жильё по СНиП 11-01-95 Прил. Д
  ('living_area',                    'Жилая площадь',                                           'housing_snip', 'м²',      'scalar', '{01.02}', 'СНиП 11-01-95 Прил. Д'),
  ('living_to_total_ratio',          'Коэффициент жилая/общая',                                 'housing_snip', 'доли',    'scalar', '{01.02}', 'СНиП 11-01-95 Прил. Д'),
  ('cost_per_sqm_total',             'Стоимость 1 кв. м общей площади',                         'housing_snip', 'руб./м²', 'scalar', '{01.02}', 'СНиП 11-01-95 Прил. Д'),
  ('cost_per_sqm_living',            'Стоимость 1 кв. м жилой площади',                         'housing_snip', 'руб./м²', 'scalar', '{01.02}', 'СНиП 11-01-95 Прил. Д'),
  ('avg_apartment_cost',             'Средняя стоимость квартиры',                              'housing_snip', 'руб.',    'scalar', '{01.02}', 'СНиП 11-01-95 Прил. Д'),
  ('natural_light',                  'Естественная освещённость',                               'housing_snip', null,      'scalar', '{01.02}', 'СНиП 11-01-95 Прил. Д'),

  -- 4.7 Экспертиза (341/пр п.2.1.3)
  ('estimated_cost_total',           'Сметная стоимость всего',                                 'expertise',    'руб.',    'scalar', '{}', '341/пр п.2.1.3'),
  ('estimated_cost_smr',             'Сметная стоимость СМР',                                   'expertise',    'руб.',    'scalar', '{}', '341/пр п.2.1.3'),
  ('estimated_cost_equipment',       'Сметная стоимость оборудования',                          'expertise',    'руб.',    'scalar', '{}', '341/пр п.2.1.3'),
  ('estimated_cost_other',           'Сметная стоимость прочих затрат',                         'expertise',    'руб.',    'scalar', '{}', '341/пр п.2.1.3'),
  ('vat_amount',                     'НДС',                                                     'expertise',    'руб.',    'scalar', '{}', '341/пр п.2.1.3'),
  ('return_amounts',                 'Возвратные суммы',                                        'expertise',    'руб.',    'scalar', '{}', '341/пр п.2.1.3'),
  ('construction_duration_months',   'Продолжительность строительства',                         'expertise',    'мес.',    'scalar', '{}', '341/пр п.2.1.3'),
  ('financing_source',               'Источник финансирования',                                 'expertise',    null,      'scalar', '{}', '341/пр п.2.1.3'),
  ('financing_amount',               'Размер финансирования',                                   'expertise',    'руб.',    'scalar', '{}', '341/пр п.2.1.3'),
  ('fuel_demand',                    'Потребность в топливе (удельная)',                        'expertise',    null,      'scalar', '{}', '341/пр п.2.1.3'),
  ('water_demand',                   'Потребность в воде (удельная)',                           'expertise',    null,      'scalar', '{}', '341/пр п.2.1.3')
on conflict (field_code) do nothing;

-- =====================================================================
-- VIEW для RAG-чтения: поля последней версии каждого документа.
-- Запись — только в tec_fields (view не updatable намеренно).
-- =====================================================================
create or replace view public.v_tec_fields_current as
select distinct on (
         dv.document_id, f.field_code, f.building_id, f.entrance_id
       )
       dv.document_id,
       dv.id                    as document_version_id,
       dv.version_number,
       dv.version_label,
       dv.status,
       f.id                     as tec_field_id,
       f.field_code,
       c.field_name,
       f.field_group,
       f.unit,
       f.field_data,
       f.confidence,
       f.needs_review,
       f.review_status,
       f.project_id,
       f.building_id,
       f.stage_id,
       f.entrance_id
  from public.document_versions dv
  join public.tec_fields f         on f.document_version_id = dv.id
  join public.tec_field_catalog c  on c.field_code = f.field_code
 order by dv.document_id, f.field_code, f.building_id, f.entrance_id, dv.version_number desc;

comment on view public.v_tec_fields_current is
  'Актуальные поля ТЭП (последняя версия каждого документа). Для RAG-чтения; запись — в tec_fields.';

-- view не должен обходить RLS вызывающего пользователя
alter view public.v_tec_fields_current set (security_invoker = true);
