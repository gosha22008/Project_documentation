-- =====================================================================
-- Версионность ПД: примеры v1 -> v2 -> v3, diff, цепочка версий.
-- Файл: 02_versioning.sql (выполнять после 01_schema.sql)
-- Отката нет: каждая новая версия автоматически становится актуальной;
-- история версий не изменяется, все версии хранятся.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Создание v1 -> v2 -> v3 для одного документа.
--    version_number не передаём: его считает триггер
--    trg_document_version_number (advisory lock + max+1).
--    parent_version_id тоже не передаём: триггер ставит последнюю версию.
-- ---------------------------------------------------------------------
do $$
declare
  v_project    uuid;
  v_stilobate  uuid;
  v_stage      uuid;
  v_section1   uuid;
  v_entrance   uuid;
  v_doc        uuid;
  v1           uuid;
  v2           uuid;
  v3           uuid;
begin
  insert into public.projects
    (owner_org, name, code, oks_type, fno_group_code, lifecycle_phase, location)
  values
    ('demo-org', 'ЖК «Сириус»', 'SIRIUS', 'nonlinear', '01.02', 'design',
     '{"address":"г. Москва, Новосередневский пр-т, 21"}'::jsonb)
  returning id into v_project;

  -- стилобат — обычная строка buildings с kind='stilobate'
  insert into public.buildings (project_id, kind, name, code, floors_count, height_m)
  values (v_project, 'stilobate', 'Стилобат', 'STB', 3, 12.0)
  returning id into v_stilobate;

  insert into public.stages (project_id, stilobate_id, name, stage_number, status)
  values (v_project, v_stilobate, 'Этап 1', 1, 'design')
  returning id into v_stage;

  -- секция на стилобате: stage_id проставит trg_buildings_sync_stage
  insert into public.buildings
    (project_id, kind, name, code, stilobate_id, floors_count, height_m)
  values (v_project, 'section', 'Секция 1', 'S1', v_stilobate, 17, 54.0)
  returning id into v_section1;

  insert into public.entrances (building_id, entrance_number, floors_count, apartments_count, lifts_count)
  values (v_section1, 1, 17, 136, 2)
  returning id into v_entrance;

  insert into public.documents
    (project_id, building_id, stage_id, code, title, doc_type, section_code, fno_group_code)
  values (v_project, v_section1, v_stage, 'SIRIUS-АР', 'Архитектурные решения', 'pd_section', 'АР', '01.02')
  returning id into v_doc;

  -- v1: исходная проектная документация
  insert into public.document_versions
    (document_id, project_id, building_id, stage_id, status, lifecycle_phase,
     change_reason, file_path, source_kind, created_by)
  values (v_doc, v_project, v_section1, v_stage, 'draft', 'design',
          'Первичная ПД', 'storage://sirius/AR/v1.pdf', 'pdf', null)
  returning id into v1;

  insert into public.tec_fields
    (document_version_id, building_id, entrance_id, field_code, field_data, confidence, extraction_method, source_page)
  values
    (v1, v_section1, null,       'total_area',                    '{"value":41250.80,"unit":"м²"}'::jsonb, 0.93, 'llm', 12),
    (v1, v_section1, null,       'residential_area',              '{"value":41080.40,"unit":"м²"}'::jsonb, 0.91, 'llm', 12),
    (v1, v_section1, null,       'residential_area_with_balcony', '{"value":41800.00,"unit":"м²"}'::jsonb, 0.88, 'llm', 13),
    (v1, v_section1, null,       'floors_count',                  '{"value":17,"unit":"эт."}'::jsonb,      0.97, 'llm', 12),
    (v1, v_section1, v_entrance, 'ito_systems',                   '{"lifts":2,"lifts_by_type":{"пассажирский":2}}'::jsonb, 0.84, 'llm', 14),
    (v1, v_section1, null,       'parking_spaces_count',          '{"value":220,"unit":"шт."}'::jsonb,     0.72, 'llm', 15);

  -- v2: корректировка после замечаний (изменилась площадь, добавлены машино-места)
  insert into public.document_versions
    (document_id, project_id, building_id, stage_id, status, lifecycle_phase,
     change_reason, file_path, source_kind)
  values (v_doc, v_project, v_section1, v_stage, 'draft', 'design',
          'Корректировка по замечаниям заказчика', 'storage://sirius/AR/v2.pdf', 'pdf')
  returning id into v2;

  insert into public.tec_fields
    (document_version_id, building_id, entrance_id, field_code, field_data, confidence, extraction_method, source_page)
  values
    (v2, v_section1, null,       'total_area',                    '{"value":41500.00,"unit":"м²"}'::jsonb, 0.94, 'llm', 12),
    (v2, v_section1, null,       'residential_area',              '{"value":41280.00,"unit":"м²"}'::jsonb, 0.92, 'llm', 12),
    (v2, v_section1, null,       'residential_area_with_balcony', '{"value":42010.00,"unit":"м²"}'::jsonb, 0.90, 'llm', 13),
    (v2, v_section1, null,       'floors_count',                  '{"value":17,"unit":"эт."}'::jsonb,      0.97, 'llm', 12),
    (v2, v_section1, v_entrance, 'ito_systems',                   '{"lifts":2,"lifts_by_type":{"пассажирский":2}}'::jsonb, 0.85, 'llm', 14),
    (v2, v_section1, null,       'parking_spaces_count',          '{"value":240,"unit":"шт."}'::jsonb,     0.90, 'llm', 15);

  -- статус v2 (metadанные утверждения). current_version_id = v2
  -- проставлен автоматически при INSERT (trg_document_version_supersede)
  update public.document_versions set status = 'approved', approved_at = now() where id = v2;

  -- v3: экспертиза -> корректировка; машино-места удалены из этого раздела
  insert into public.document_versions
    (document_id, project_id, building_id, stage_id, status, lifecycle_phase,
     change_reason, file_path, source_kind)
  values (v_doc, v_project, v_section1, v_stage, 'on_expertise', 'expertise',
          'Корректировка после экспертизы', 'storage://sirius/AR/v3.pdf', 'pdf')
  returning id into v3;

  insert into public.tec_fields
    (document_version_id, building_id, entrance_id, field_code, field_data, confidence, extraction_method, source_page)
  values
    (v3, v_section1, null,       'total_area',                    '{"value":42100.00,"unit":"м²"}'::jsonb, 0.95, 'llm', 12),
    (v3, v_section1, null,       'residential_area',              '{"value":42000.00,"unit":"м²"}'::jsonb, 0.93, 'llm', 12),
    (v3, v_section1, null,       'residential_area_with_balcony', '{"value":42720.00,"unit":"м²"}'::jsonb, 0.91, 'llm', 13),
    (v3, v_section1, null,       'floors_count',                  '{"value":17,"unit":"эт."}'::jsonb,      0.97, 'llm', 12),
    (v3, v_section1, v_entrance, 'ito_systems',                   '{"lifts":3,"lifts_by_type":{"пассажирский":2,"грузовой":1}}'::jsonb, 0.80, 'llm', 14);

  update public.document_versions
     set status = 'approved', approved_at = now()
   where id = v3;  -- v2 автоматически станет superseded

  raise notice 'project=% section=% doc=% v1=% v2=% v3=%', v_project, v_section1, v_doc, v1, v2, v3;
  raise notice 'stage_id секции (проставлен по стилобату) = %', (select stage_id from public.buildings where id = v_section1);
  raise notice 'current_version_id документа = % (ожидается v3)', (select current_version_id from public.documents where id = v_doc);
end;
$$;

-- ---------------------------------------------------------------------
-- 2. Diff v1 -> v3: что изменилось.
--    Ключ сравнения: field_code + building_id + entrance_id
--    (в те же границы задан UNIQUE uq_tec_field_target).
--    Вариант с psql-переменными: подставить :'v1' / :'v3' и убрать CTE.
-- ---------------------------------------------------------------------
with doc as (
  select id from public.documents where code = 'SIRIUS-АР'
),
v1 as (
  select f.field_code, f.building_id, f.entrance_id, f.field_data, f.confidence
    from public.tec_fields f
    join public.document_versions dv on dv.id = f.document_version_id
    join doc d on d.id = dv.document_id
   where dv.version_number = 1
),
v3 as (
  select f.field_code, f.building_id, f.entrance_id, f.field_data, f.confidence
    from public.tec_fields f
    join public.document_versions dv on dv.id = f.document_version_id
    join doc d on d.id = dv.document_id
   where dv.version_number = 3
)
select
  coalesce(a.field_code, b.field_code) as field_code,
  coalesce(a.building_id, b.building_id) as building_id,
  coalesce(a.entrance_id, b.entrance_id) as entrance_id,
  a.field_data as v1_value,
  b.field_data as v3_value,
  a.confidence as v1_confidence,
  b.confidence as v3_confidence,
  case
    when a.field_code is null then 'added'
    when b.field_code is null then 'removed'
    when a.field_data is distinct from b.field_data then 'changed'
    else 'same'
  end as diff_status
from v1 a
full join v3 b
  on  b.field_code  = a.field_code
  and b.building_id is not distinct from a.building_id
  and b.entrance_id  is not distinct from a.entrance_id
where a.field_code is null
   or b.field_code is null
   or a.field_data is distinct from b.field_data
order by diff_status, field_code;

-- Ожидаемо: changed — total_area, residential_area, residential_area_with_balcony, ito_systems;
--           removed — parking_spaces_count; same — floors_count (в выборку не попадает).

-- ---------------------------------------------------------------------
-- 3. Diff между версиями документа (функция).
--    Ключ сравнения: field_code + building_id + stage_id + entrance_id
--    (те же границы, что у UNIQUE uq_tec_field_target; building_id,
--    stage_id, entrance_id участвуют через is not distinct — NULL = NULL).
--    Статусы: added / removed / changed / same.
--    Счёт на лету; при необходимости результат материализуется в UI.
-- ---------------------------------------------------------------------
create or replace function public.fn_diff_document_versions(
  p_document_code  text,
  p_from_version   int,
  p_to_version     int
)
returns table (
  field_code       text,
  field_name       text,
  building_id      uuid,
  stage_id         uuid,
  entrance_id      uuid,
  from_value       jsonb,
  to_value         jsonb,
  from_confidence  numeric,
  to_confidence    numeric,
  diff_status      text
)
language plpgsql
stable
security definer
set search_path = public
as $$
begin
  if not exists (select 1 from public.documents where code = p_document_code) then
    raise exception 'Документ % не найден', p_document_code;
  end if;

  -- SECURITY DEFINER обходит RLS: проверяем доступ явно.
  -- Без JWT (SQL Editor / service-сессия) проверка пропускается.
  if nullif(current_setting('request.jwt.claims', true), '') is not null
     and not public.fn_project_allowed(
       (select project_id from public.documents where code = p_document_code)
     ) then
    raise exception 'Нет доступа к документу %', p_document_code;
  end if;

  return query
  with doc as (
    select id from public.documents where code = p_document_code
  ),
  a as (
    select f.field_code, f.building_id, f.stage_id, f.entrance_id,
           f.field_data, f.confidence
      from public.tec_fields f
      join public.document_versions dv on dv.id = f.document_version_id
      join doc d                    on d.id = dv.document_id
     where dv.version_number = p_from_version
  ),
  b as (
    select f.field_code, f.building_id, f.stage_id, f.entrance_id,
           f.field_data, f.confidence
      from public.tec_fields f
      join public.document_versions dv on dv.id = f.document_version_id
      join doc d                    on d.id = dv.document_id
     where dv.version_number = p_to_version
  )
  select
    coalesce(a.field_code, b.field_code)                       as field_code,
    c.field_name                                               as field_name,
    coalesce(a.building_id, b.building_id)                     as building_id,
    coalesce(a.stage_id, b.stage_id)                           as stage_id,
    coalesce(a.entrance_id, b.entrance_id)                     as entrance_id,
    a.field_data                                               as from_value,
    b.field_data                                               as to_value,
    a.confidence                                               as from_confidence,
    b.confidence                                               as to_confidence,
    case
      when a.field_code is null then 'added'
      when b.field_code is null then 'removed'
      when a.field_data is distinct from b.field_data then 'changed'
      else 'same'
    end                                                        as diff_status
    from a
    full join b
      on  b.field_code  = a.field_code
      and b.building_id is not distinct from a.building_id
      and b.stage_id    is not distinct from a.stage_id
      and b.entrance_id is not distinct from a.entrance_id
    left join public.tec_field_catalog c
      on c.field_code = coalesce(a.field_code, b.field_code)
   order by diff_status, field_code;
end;
$$;

comment on function public.fn_diff_document_versions(text, int, int) is
  'Diff полей ТЭП между двумя версиями одного документа (added/removed/changed/same).';

revoke all on function public.fn_diff_document_versions(text, int, int) from public;
grant execute on function public.fn_diff_document_versions(text, int, int) to authenticated;
grant execute on function public.fn_diff_document_versions(text, int, int) to service_role;

-- Пример вызова:
-- select * from public.fn_diff_document_versions('SIRIUS-АР', 1, 3)
--  where diff_status <> 'same';

-- ---------------------------------------------------------------------
-- 4. Цепочка версий документа (lineage)
-- ---------------------------------------------------------------------
select dv.id,
       dv.version_number,
       dv.version_label,
       dv.status,
       dv.parent_version_id,
       dv.change_reason,
       dv.valid_from,
       dv.valid_to,
       dv.created_at
  from public.document_versions dv
  join public.documents d on d.id = dv.document_id
 where d.code = 'SIRIUS-АР'
 order by dv.version_number;

-- Рекурсивный обход цепочки от текущей версии к v1:
with recursive chain as (
  select dv.id, dv.document_id, dv.version_number, dv.parent_version_id, 0 as depth
    from public.document_versions dv
    join public.documents d on d.id = dv.document_id
   where d.code = 'SIRIUS-АР'
     and dv.id = (select current_version_id from public.documents where code = 'SIRIUS-АР')
  union all
  select p.id, p.document_id, p.version_number, p.parent_version_id, c.depth + 1
    from public.document_versions p
    join chain c on c.parent_version_id = p.id
 )
select * from chain order by depth;

-- ---------------------------------------------------------------------
-- 5. Автономная ре-экстракция (источник = llm/vlm, без оператора).
--    needs_review — маркер качества для мониторинга и повторной
--    экстракции, а не очередь ручного подтверждения. Выбор варианта
--    из tec_field_variants делает пайплайн (max confidence);
--    применение к каноническому полю — trg_variant_apply_selected.
-- ---------------------------------------------------------------------
-- set local app.change_source = 'llm';
-- set local app.change_comment = 'Ре-экстракция: уточнение по листу 12';
-- insert into public.tec_fields
--   (document_version_id, building_id, entrance_id, field_code, field_data,
--    confidence, extraction_method, source_page, needs_review)
-- values
--   ('<document_version_id>', '<building_id>', null, 'total_area',
--    '{"value":42150.00,"unit":"м²"}'::jsonb,
--    0.98, 'llm', 12, false)
-- on conflict (document_version_id, field_code, building_id, entrance_id)
--   where (document_version_id, field_code, building_id, entrance_id) is not distinct
--   do update set field_data = excluded.field_data,
--                 confidence = excluded.confidence,
--                 source_page = excluded.source_page;

-- ---------------------------------------------------------------------
-- 6. Почему полный снапшот, а не только дельты
-- ---------------------------------------------------------------------
-- • Каждая версия ПД — это самостоятельный выпуск документа. Снапшот полей
--   (tec_fields на document_version_id) даёт детерминированный ответ на вопрос
--   «что было в v1» без проигрывания цепочки дельт.
-- • parent_version_id хранит происхождение (линейная цепочка: v4.parent = v3).
--   Отката нет: новая версия просто добавляется и становится актуальной,
--   предыдущие версии не изменяются. Пара valid_from/valid_to — дополнение
--   для запросов «на дату».
-- • Дельты всё равно хранятся — но только для аудита правок (tec_field_history:
--   old_data/new_data/changed_fields). Diff между версиями считается на лету
--   (FULL JOIN по ключу поля), материализуется только для UI при необходимости.
-- • Объём: ~90 полей на версию; даже 100 версий на документ — это единицы МБ,
--   дешевле, чем риск неверной реконструкции состояния.
