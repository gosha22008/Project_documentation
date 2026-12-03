-- =====================================================================
-- 04_fixes.sql — исправления дефектов 2 (остаток), 3, 4, 9
--               из tests/db/REPORT.md §2 (проверка Docker 16.11.2026)
-- Дата: 2026-11-23.
-- Запуск: ПОСЛЕ 01_schema.sql, 02_versioning.sql и 03_fixes.sql.
--         (или отдельно; файл идемпотентен — create or replace / if exists).
--
-- Дефект 2 (major, остаток): tec_fields.building_id / stage_id /
--   entrance_id могут принадлежать другому проекту, чем документ.
--   project_id уже проверяется триггером 03_fixes.sql
--   (fn_tec_fields_project_check).
-- Дефект 3 (major): document_versions.project_id/building_id/stage_id
--   могут быть из разных проектов; documents.building_id/stage_id — то же.
-- Дефект 4 (major): documents.current_version_id может указывать на
--   версию другого документа — теперь составной FK
--   (current_version_id, id) -> document_versions(id, document_id)
--   (по существующему unique uq_version_id_document — без нового индекса).
-- Дефект 9 (perf): view v_tec_fields_current соединяла ВСЕ версии и делала
--   DISTINCT ON (22.3 ms на 100 версиях) — переписана через LATERAL:
--   последняя версия каждого документа за один индексный lookup.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Составной FK: documents.current_version_id должен указывать на
--    версию ТОГО ЖЕ документа (дефект 4).
-- ---------------------------------------------------------------------

do $$
begin
  if exists (select 1 from pg_constraint where conname = 'fk_documents_current_version') then
    alter table public.documents
      drop constraint fk_documents_current_version;
  end if;

  if not exists (
    select 1 from pg_constraint where conname = 'fk_documents_current_version_composite'
  ) then
    alter table public.documents
      add constraint fk_documents_current_version_composite
      foreign key (current_version_id, id)
      references public.document_versions(id, document_id) on delete no action;
  end if;
end;
$$;

-- ---------------------------------------------------------------------
-- 2. document_versions: project_id/building_id/stage_id — того же
--    проекта, что и документ (дефект 3).
-- ---------------------------------------------------------------------

create or replace function public.fn_document_versions_target_check()
returns trigger
language plpgsql
as $$
declare
  v_doc     public.documents%rowtype;
  v_b       public.buildings%rowtype;
  v_s       public.stages%rowtype;
begin
  select * into v_doc from public.documents where id = new.document_id;

  if new.project_id is distinct from v_doc.project_id then
    raise exception 'DOC_VERSION_TARGET: версия doc % указывает на проект %, документ — на проект %',
                    new.document_id, new.project_id, v_doc.project_id;
  end if;

  if new.building_id is not null then
    select * into v_b from public.buildings where id = new.building_id;
    if not found or v_b.project_id is distinct from new.project_id then
      raise exception 'DOC_VERSION_TARGET: строение % не относится к проекту %',
                      new.building_id, new.project_id;
    end if;
  end if;

  if new.stage_id is not null then
    select * into v_s from public.stages where id = new.stage_id;
    if not found or v_s.project_id is distinct from new.project_id then
      raise exception 'DOC_VERSION_TARGET: этап % не относится к проекту %',
                      new.stage_id, new.project_id;
    end if;
  end if;

  return new;
end;
$$;

drop trigger if exists trg_document_versions_target_check on public.document_versions;
create trigger trg_document_versions_target_check
  before insert or update on public.document_versions
  for each row execute function public.fn_document_versions_target_check();

-- ---------------------------------------------------------------------
-- 3. documents: building_id/stage_id — того же проекта (доопытание
--    дефекта 3: карточка документа не может ссылаться на чужие ОКС).
-- ---------------------------------------------------------------------

create or replace function public.fn_documents_target_check()
returns trigger
language plpgsql
as $$
declare
  v_b public.buildings%rowtype;
  v_s public.stages%rowtype;
begin
  if new.building_id is not null then
    select * into v_b from public.buildings where id = new.building_id;
    if not found or v_b.project_id is distinct from new.project_id then
      raise exception 'DOC_TARGET: строение % не относится к проекту %',
                      new.building_id, new.project_id;
    end if;
  end if;

  if new.stage_id is not null then
    select * into v_s from public.stages where id = new.stage_id;
    if not found or v_s.project_id is distinct from new.project_id then
      raise exception 'DOC_TARGET: этап % не относится к проекту %',
                      new.stage_id, new.project_id;
    end if;
  end if;

  return new;
end;
$$;

drop trigger if exists trg_documents_target_check on public.documents;
create trigger trg_documents_target_check
  before insert or update on public.documents
  for each row execute function public.fn_documents_target_check();

-- ---------------------------------------------------------------------
-- 4. tec_fields: building_id/stage_id/entrance_id — того же проекта,
--    что и документ версии (дефект 2, остаток). project_id уже
--    проверяет fn_tec_fields_project_check (03_fixes.sql).
-- ---------------------------------------------------------------------

create or replace function public.fn_tec_fields_target_check()
returns trigger
language plpgsql
as $$
declare
  v_dv   public.document_versions%rowtype;
  v_b    public.buildings%rowtype;
  v_s    public.stages%rowtype;
  v_e    public.entrances%rowtype;
begin
  select * into v_dv from public.document_versions where id = new.document_version_id;
  if not found then
    return new; -- FK уже отклонит
  end if;

  if new.building_id is not null then
    select * into v_b from public.buildings where id = new.building_id;
    if v_b.project_id is distinct from v_dv.project_id then
      raise exception 'TEC_FIELD_TARGET: строение % не относится к проекту документа %',
                      new.building_id, new.document_version_id;
    end if;
  end if;

  if new.stage_id is not null then
    select * into v_s from public.stages where id = new.stage_id;
    if v_s.project_id is distinct from v_dv.project_id then
      raise exception 'TEC_FIELD_TARGET: этап % не относится к проекту документа %',
                      new.stage_id, new.document_version_id;
    end if;
  end if;

  if new.entrance_id is not null then
    select * into v_e from public.entrances where id = new.entrance_id;
    if (select b.project_id from public.buildings b where b.id = v_e.building_id)
       is distinct from v_dv.project_id then
      raise exception 'TEC_FIELD_TARGET: подъезд % не относится к проекту документа %',
                      new.entrance_id, new.document_version_id;
    end if;
  end if;

  return new;
end;
$$;

drop trigger if exists trg_tec_fields_target_check on public.tec_fields;
create trigger trg_tec_fields_target_check
  before insert or update on public.tec_fields
  for each row execute function public.fn_tec_fields_target_check();

-- ---------------------------------------------------------------------
-- 5. tec_field_variants: source_document_version_id — версии того же
--    документа, что и родительское поле (версионная целостность).
--    Связь вариант -> проект гарантирована FK tec_field_id (каскад).
-- ---------------------------------------------------------------------

create or replace function public.fn_variants_source_version_check()
returns trigger
language plpgsql
as $$
declare
  v_fdoc  uuid;
  v_sdoc  uuid;
begin
  if new.source_document_version_id is null then
    return new;
  end if;

  -- tec_fields не хранит document_id — идём через document_versions
  select dv.document_id into v_fdoc
    from public.tec_fields tf
    join public.document_versions dv on dv.id = tf.document_version_id
   where tf.id = new.tec_field_id;

  select v.document_id into v_sdoc
    from public.document_versions v
   where v.id = new.source_document_version_id;

  if not found or v_fdoc is distinct from v_sdoc then
    raise exception 'VARIANT_SOURCE: вариант % ссылается на версию % другого документа',
                    new.tec_field_id, new.source_document_version_id;
  end if;

  return new;
end;
$$;

drop trigger if exists trg_variants_source_version_check on public.tec_field_variants;
create trigger trg_variants_source_version_check
  before insert or update of source_document_version_id on public.tec_field_variants
  for each row execute function public.fn_variants_source_version_check();

-- ---------------------------------------------------------------------
-- 6. View v_tec_fields_current (дефект 9): актуальные поля ТЭП —
--    поля версии, на которую указывает documents.current_version_id.
--
--    current_version_id поддерживает триггер (AFTER INSERT на
--    document_versions): каждая новая версия автоматически становится
--    текущей. Прямой join по FK вместо LATERAL/DISTINCT ON — один
--    индексный lookup, без обхода всех версий (22.3 ms на 100 версиях).
--    RLS/security_invoker сохранены.
-- ---------------------------------------------------------------------

create or replace view public.v_tec_fields_current as
select dv.document_id,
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
    from public.documents d
    join public.document_versions dv     on dv.id = d.current_version_id
    join public.tec_fields f             on f.document_version_id = dv.id
    join public.tec_field_catalog c      on c.field_code = f.field_code;

comment on view public.v_tec_fields_current is
    'Актуальные поля ТЭП — поля версии documents.current_version_id. '
    'Для RAG-чтения; запись — в tec_fields. current_version_id ставится '
    'триггером при создании версии (автоактуализация, отката нет).';

alter view public.v_tec_fields_current set (security_invoker = true);

-- =====================================================================
-- Итог: составной FK (деф. 4, по существующему uq_version_id_document)
-- + 4 триггера (деф. 2 остаток, 3, 3-дополнение, целостность вариантов)
-- + переписанный view (деф. 9) — LATERAL, без DISTINCT ON.
-- =====================================================================
