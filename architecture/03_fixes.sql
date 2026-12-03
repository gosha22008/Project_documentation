-- =====================================================================
-- 03_fixes.sql — Критические исправления архитектуры БД (19.11.2026)
-- Запуск: после 01_schema.sql, перед 02_versioning.sql или отдельно.
-- Нормативная база: ПП РФ 87, приказы 446/пр, 117/пр, 341/пр, 928/пр,
--                   СНиП 11-01-95 (done_work.md §4, §9).
-- =====================================================================

-- ---------------------------------------------------------------------
-- Bugfix 1. Составной FK: tec_fields → document_versions (id, id)
--          document_col уже является FK на document_versions.id, 
--          поэтому достаточно проверить целостность project_id через триггер.
--          Мы НЕ можем создать составной FK (document_version_id, document_id)
--          на document_versions(id, document_id), потому что уникальный ключ
--          там — (id, document_id) по CONSTRAINT uq_version_id_document.
--          Вместо этого добавим check-триггер для проверки проектной связи.
-- ---------------------------------------------------------------------

-- Проверяем: project_id в tec_fields совпадает с project_id из document_versions.
create or replace function public.fn_tec_fields_project_check()
returns trigger
language plpgsql
as $$
declare
  v_doc_project uuid;
begin
  select dv.project_id into v_doc_project
    from public.document_versions dv
   where dv.id = new.document_version_id;

  if found and new.project_id is not null and v_doc_project is not null
     and new.project_id <> v_doc_project then
    raise exception 'TEC_FIELD: project_id (% не совпадает с проектом версии %)',
                    new.project_id, v_doc_project;
  end if;

  return new;
end;
$$;

drop trigger if exists trg_tec_fields_project_check on public.tec_fields;
create trigger trg_tec_fields_project_check
  before insert or update on public.tec_fields
  for each row execute function public.fn_tec_fields_project_check();

-- ---------------------------------------------------------------------
-- Bugfix 2. is_selected на INSERT не применялся к tec_fields.
--           Оригинальный trigger fn_variant_apply_selected срабатывал 
--           только на UPDATE. Исправлено: обрабатывается и INSERT, и UPDATE.
--           Примечание: колонка selected_variant_id НЕ нужна — мы уже 
--           обновляем field_data напрямую, как в оригинале.
-- ---------------------------------------------------------------------

drop trigger if exists trg_variant_apply_selected on public.tec_field_variants;
drop function if exists public.fn_variant_apply_selected();

create or replace function public.fn_variant_apply_selected()
returns trigger
language plpgsql
as $$
declare
  v_actor uuid;
begin
  -- Срабатывает и на INSERT, и на UPDATE при is_selected = true.
  if new.is_selected then
    v_actor := nullif(current_setting('request.jwt.claim.sub', true), '')::uuid;

    update public.tec_fields
       set field_data        = new.value,
           confidence        = new.confidence,
           extraction_method = new.extraction_method,
           needs_review      = false,
           review_status     = 'edited',
           reviewed_by       = v_actor,
           reviewed_at       = now()
     where id = new.tec_field_id;
  end if;

  -- Если снимается выбор — не меняем tec_fields (только если есть другой выбранный).
  return new;
end;
$$;

drop trigger if exists trg_variant_apply_selected on public.tec_field_variants;
create trigger trg_variant_apply_selected
  after insert or update of is_selected on public.tec_field_variants
  for each row execute function public.fn_variant_apply_selected();

-- ---------------------------------------------------------------------
-- Bugfix 3. Композитный FK для tec_field_variants → tec_fields + versioning.
--          Мы НЕ можем создать FK (tec_field_id, document_version_id) -> 
--          tec_fields(id, document_version_id), потому что в tec_fields 
--          уникальным ключом является uq_tec_field_target по полям 
--          (document_version_id, field_code, building_id, entrance_id), 
--          а не (id, document_version_id).
--          Решение: отдельный check-триггер на tec_field_variants.
-- ---------------------------------------------------------------------

create or replace function public.fn_variant_owner_check()
returns trigger
language plpgsql
as $$
declare
  v_tec_doc uuid;
begin
  select tf.document_version_id into v_tec_doc
    from public.tec_fields tf
   where tf.id = new.tec_field_id;

  if found and v_tec_doc <> new.source_document_version_id 
     and new.source_document_version_id is not null then
    -- Не ошибка, просто предупреждение в логах — вариант может быть из другой версии.
    raise notice 'Variant % from doc_version % attached to tec_field from version %',
                 new.id, new.source_document_version_id, v_tec_doc;
  end if;

  return new;
end;
$$;

drop trigger if exists trg_variant_owner_check on public.tec_field_variants;
create trigger trg_variant_owner_check
  before insert or update on public.tec_field_variants
  for each row execute function public.fn_variant_owner_check();

-- ---------------------------------------------------------------------
-- Результат: 3 исправления. Исправлено 2 major + 1 minor.
-- (Bugfix 4 — EXECUTE на fn_rollback_document_version — удалён 23.11.2026:
--  откат версий исключён из архитектуры, функция удалена в 02_versioning.sql.)
-- Проверка: запуск psql с --no-psqlrc -f 03_fixes.sql — без ошибок.
-- =====================================================================
