create or replace function pg_temp.check(p_ok boolean, p_name text)
returns void
language plpgsql
as $$
begin
  if p_ok is not true then
    raise exception 'FAIL: %', p_name;
  end if;
  raise notice 'PASS: %', p_name;
end;
$$;

select pg_temp.check(
  (select count(*) from public.document_versions dv
     join public.documents d on d.id = dv.document_id
    where d.code = 'SIRIUS-АР') = 3,
  'three versions created'
);

select pg_temp.check(
  (select array_agg(dv.version_number order by dv.version_number)
     from public.document_versions dv
     join public.documents d on d.id = dv.document_id
    where d.code = 'SIRIUS-АР') = array[1,2,3],
  'version numbers 1,2,3'
);

select pg_temp.check(
  not exists (
    select 1
      from public.document_versions dv
      join public.documents d on d.id = dv.document_id
     where d.code = 'SIRIUS-АР'
       and (
         (dv.version_number = 1 and dv.parent_version_id is not null)
         or (dv.version_number = 2 and dv.parent_version_id is distinct from
             (select p.id from public.document_versions p
               join public.documents pd on pd.id = p.document_id
              where pd.code = 'SIRIUS-АР' and p.version_number = 1))
         or (dv.version_number = 3 and dv.parent_version_id is distinct from
             (select p.id from public.document_versions p
               join public.documents pd on pd.id = p.document_id
              where pd.code = 'SIRIUS-АР' and p.version_number = 2))
       )
  ),
  'parent chain v1 -> v2 -> v3'
);

select pg_temp.check(
  (select dv.status from public.document_versions dv
     join public.documents d on d.id = dv.document_id
    where d.code = 'SIRIUS-АР' and dv.version_number = 1) = 'draft',
  'v1 remains draft'
);

select pg_temp.check(
  (select dv.status from public.document_versions dv
     join public.documents d on d.id = dv.document_id
    where d.code = 'SIRIUS-АР' and dv.version_number = 2) = 'superseded',
  'v2 superseded after v3 approval'
);

select pg_temp.check(
  (select dv.status from public.document_versions dv
     join public.documents d on d.id = dv.document_id
    where d.code = 'SIRIUS-АР' and dv.version_number = 3) = 'approved',
  'v3 approved'
);

select pg_temp.check(
  (select dv.valid_to is not null from public.document_versions dv
     join public.documents d on d.id = dv.document_id
    where d.code = 'SIRIUS-АР' and dv.version_number = 2),
  'superseded v2 has valid_to'
);

select pg_temp.check(
  (select d.current_version_id from public.documents d where d.code = 'SIRIUS-АР')
  = (select dv.id from public.document_versions dv
       join public.documents d on d.id = dv.document_id
      where d.code = 'SIRIUS-АР' and dv.version_number = 3),
  'documents.current_version_id = v3'
);

select pg_temp.check(
  (select b.stage_id from public.buildings b where b.code = 'S1')
  = (select s.id from public.stages s where s.name = 'Этап 1'),
  'stilobate sync filled section.stage_id'
);

select pg_temp.check(
  (select array_agg(dv.version_number || ':' || cnt order by dv.version_number)
     from (
       select f.document_version_id, count(*) as cnt
         from public.tec_fields f
        group by f.document_version_id
     ) x
     join public.document_versions dv on dv.id = x.document_version_id
      join public.documents d on d.id = dv.document_id
     where d.code = 'SIRIUS-АР') = array['1:6','2:6','3:5'],
   'field counts per version 6/6/5'
);

select pg_temp.check(
  not exists (
    select 1 from public.tec_fields f
      join public.document_versions dv on dv.id = f.document_version_id
     where f.project_id is null or f.project_id <> dv.project_id
  ),
  'tec_fields.project_id inherited from version'
);

select pg_temp.check(
  not exists (
    select 1 from public.tec_fields f
     where f.field_group is null or f.value_type is null
  ),
  'field_group/value_type inherited from catalog'
);

select pg_temp.check(
  (select count(*) from public.tec_field_history h where h.operation = 'insert' and h.project_id = (select project_id from public.documents where code = 'SIRIUS-АР')) = 17,
  'audit wrote 17 insert rows'
);

with doc as (
  select id from public.documents where code = 'SIRIUS-АР'
), v1 as (
  select f.field_code, f.building_id, f.entrance_id, f.field_data
    from public.tec_fields f
    join public.document_versions dv on dv.id = f.document_version_id
    join doc d on d.id = dv.document_id
   where dv.version_number = 1
), v3 as (
  select f.field_code, f.building_id, f.entrance_id, f.field_data
    from public.tec_fields f
    join public.document_versions dv on dv.id = f.document_version_id
    join doc d on d.id = dv.document_id
   where dv.version_number = 3
), diff as (
  select coalesce(a.field_code, b.field_code) as field_code,
         case
           when a.field_code is null then 'added'
           when b.field_code is null then 'removed'
           when a.field_data is distinct from b.field_data then 'changed'
           else 'same'
         end as diff_status
    from v1 a
    full join v3 b
      on b.field_code = a.field_code
     and b.building_id is not distinct from a.building_id
     and b.entrance_id is not distinct from a.entrance_id
)
select pg_temp.check(
  (select array_agg(diff_status || ':' || field_code order by field_code)
     from diff where diff_status <> 'same')
  = array['changed:ito_systems','removed:parking_spaces_count','changed:residential_area','changed:residential_area_with_balcony','changed:total_area'],
  'diff v1 -> v3 matches expected set'
);

do $$
declare
  v_v3   uuid;
  v_v4   uuid;
  v_sec  uuid;
  v_plan uuid;
begin
  select id into v_sec from public.buildings where code = 'S1' and kind = 'section';

  select dv.id into v_v3
    from public.document_versions dv
    join public.documents d on d.id = dv.document_id
   where d.code = 'SIRIUS-АР' and dv.version_number = 3;

  select project_id into v_plan
    from public.document_versions where id = v_v3;

  -- обычное добавление v4 (без отката): новая версия сразу становится
  -- актуальной — documents.current_version_id = v4 (AUTO)
  insert into public.document_versions
    (document_id, project_id, building_id, status, lifecycle_phase,
     change_reason, file_path, source_kind)
  select d.id, v_plan, v_sec, 'on_expertise', 'expertise',
         'Корректировка после повторной экспертизы',
         'storage://sirius/AR/v4.pdf', 'pdf'
    from public.documents d
   where d.code = 'SIRIUS-АР'
   returning id into v_v4;

  insert into public.tec_fields
    (document_version_id, building_id, entrance_id, field_code, field_data, confidence, extraction_method, source_page)
  select v_v4, v_sec, null, field_code, field_data, confidence, extraction_method, source_page
    from public.tec_fields
     join public.document_versions dv on dv.id = document_version_id
   where dv.document_id = (select id from public.documents where code = 'SIRIUS-АР')
     and dv.version_number = 3;

  if (select version_number from public.document_versions where id = v_v4) <> 4 then
    raise exception 'FAIL: v4 version_number <> 4';
  end if;
  if (select parent_version_id from public.document_versions where id = v_v4) is distinct from v_v3 then
    raise exception 'FAIL: v4 parent <> v3';
  end if;
  if (select current_version_id from public.documents where code = 'SIRIUS-АР') is distinct from v_v4 then
    raise exception 'FAIL: v4 became current_version_id not auto';
  end if;
  if (select status from public.document_versions where id = v_v3) <> 'superseded' then
    raise exception 'FAIL: v3 not superseded after v4 insert';
  end if;
  if not exists (
    select 1 from public.document_versions where id = v_v3 and valid_to is not null
  ) then
    raise exception 'FAIL: superseded v3 has no valid_to';
  end if;
  if (select count(*) from public.tec_fields where document_version_id = v_v4) <> 5 then
    raise exception 'FAIL: v4 field count <> 5';
  end if;

  raise notice 'PASS: v4 auto-current (parent v3, v3 superseded with valid_to)';
end;
$$;

do $$
declare
  v_field uuid;
begin
  select f.id into v_field
    from public.tec_fields f
    join public.document_versions dv on dv.id = f.document_version_id
   where dv.document_id = (select id from public.documents where code = 'SIRIUS-АР')
     and dv.version_number = 4
     and f.field_code = 'total_area';

  set local app.change_source = 'manual';
  set local app.change_comment = 'Проверка ручной правки';

  update public.tec_fields
     set field_data = '{"value":42100.00,"unit":"м²"}'::jsonb,
         confidence = 1.0,
         review_status = 'edited',
         needs_review = false
   where id = v_field;

  if not exists (
    select 1 from public.tec_field_history
     where tec_field_id = v_field
       and operation = 'update'
       and change_source = 'manual'
       and new_confidence = 1.0
  ) then
    raise exception 'FAIL: manual edit not audited as manual';
  end if;

  raise notice 'PASS: manual edit audited with change_source=manual';
end;
$$;

do $$
declare
  v_section uuid;
  v_dv      uuid;
  v_field   uuid;
  v_v1      uuid;
begin
  select id into v_section from public.buildings where code = 'S1' and kind = 'section';
  select dv.id into v_v1
    from public.document_versions dv
    join public.documents d on d.id = dv.document_id
   where d.code = 'SIRIUS-АР' and dv.version_number = 4;

  select f.id into v_field
    from public.tec_fields f
   where f.document_version_id = v_v1 and f.field_code = 'total_area';

  insert into public.tec_field_variants
    (tec_field_id, variant_index, value, confidence, extraction_method, model_name)
  values
    (v_field, 1, '{"value":50000.00,"unit":"м²"}'::jsonb, 0.60, 'llm', 'qwen-test'),
    (v_field, 2, '{"value":51000.00,"unit":"м²"}'::jsonb, 0.90, 'llm', 'qwen-test');

  if (select field_data from public.tec_fields where id = v_field) <> '{"value":42100.00,"unit":"м²"}'::jsonb then
    raise exception 'FAIL: variants changed canonical field without selection';
  end if;

  if exists (select 1 from public.tec_field_variants where tec_field_id = v_field and is_selected) then
    raise exception 'FAIL: variant selected without explicit selection';
  end if;

  update public.tec_field_variants
     set is_selected = true
   where tec_field_id = v_field and variant_index = 2;

  if (select field_data from public.tec_fields where id = v_field) <> '{"value":51000.00,"unit":"м²"}'::jsonb then
    raise exception 'FAIL: selected variant not applied to canonical field';
  end if;
  if (select count(*) from public.tec_field_variants where tec_field_id = v_field and is_selected) <> 1 then
    raise exception 'FAIL: selected variant is not unique';
  end if;

  raise notice 'PASS: variant selection applied, exactly one selected';
end;
$$;

do $$
begin
  begin
    update public.tec_field_history
       set comment = 'tamper'
     where id = (select min(id) from public.tec_field_history);
    raise exception 'FAIL: history update allowed';
  exception
    when sqlstate 'P0001' then
      if sqlerrm = 'FAIL: history update allowed' then
        raise;
      end if;
      raise notice 'PASS: tec_field_history update blocked';
  end;

  begin
    delete from public.tec_field_history
     where id = (select min(id) from public.tec_field_history);
    raise exception 'FAIL: history delete allowed';
  exception
    when sqlstate 'P0001' then
      if sqlerrm = 'FAIL: history delete allowed' then
        raise;
      end if;
      raise notice 'PASS: tec_field_history delete blocked';
  end;
end;
$$;
