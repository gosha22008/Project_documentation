-- =====================================================================
-- 80_fixes4.sql — проверка 04_fixes.sql на живой БД (PG16/PG15, Docker)
-- Покрытие: REPORT.md дефекты 2 (остаток), 3, 4, 9.
-- Порядок: ПЕРВЫМ в серии проверок (40/50/61/71 идут после).
-- =====================================================================

\i /work/tests/db/_helpers_v2.sql

-- Повторные запуски (run_all на общей БД): чистим свои проекты.
delete from public.projects where code like 'T80-%';

do $$
declare
  proj_a  uuid;
  proj_b  uuid;
  stil_a  uuid;
  stage_a uuid;
  sec_a   uuid;
  bld_b   uuid;
  doc_a   uuid;
  doc_kr  uuid;
  doc_b   uuid;
  v1_a    uuid;
  v1_b    uuid;
begin
  -- Два проекта: A (стилобат + секция + этаж), B (одно строение).
  insert into public.projects(owner_org, name, code, oks_type, fno_group_code)
  values ('org-t80-a', 'T80 A', 'T80-A', 'nonlinear', '01.02')
  returning id into proj_a;
  insert into public.projects(owner_org, name, code, oks_type, fno_group_code)
  values ('org-t80-b', 'T80 B', 'T80-B', 'nonlinear', '01.02')
  returning id into proj_b;

  insert into public.buildings(project_id, kind, name, code)
  values (proj_a, 'stilobate', 'T80 Stilobate', 'T80-STB')
  returning id into stil_a;
  insert into public.stages(project_id, stilobate_id, name, stage_number, status)
  values (proj_a, stil_a, 'T80 Stage', 1, 'design')
  returning id into stage_a;
  insert into public.buildings(project_id, kind, name, code, stilobate_id)
  values (proj_a, 'section', 'T80 Section', 'T80-S1', stil_a)
  returning id into sec_a;
  insert into public.entrances(building_id, entrance_number, lifts_count)
  values (sec_a, 1, 2);

  insert into public.buildings(project_id, kind, name, code)
  values (proj_b, 'building', 'T80 B building', 'T80-B-B')
  returning id into bld_b;

  -- Документы A: со своими целями и без; B: со своим строением.
  insert into public.documents(project_id, building_id, stage_id, code, title, doc_type, section_code)
  values (proj_a, sec_a, stage_a, 'T80-АР', 'T80 A AR', 'pd_section', 'АР')
  returning id into doc_a;
  insert into public.documents(project_id, code, title, doc_type, section_code)
  values (proj_a, 'T80-КР', 'T80 A KR', 'pd_section', 'КР')
  returning id into doc_kr;
  insert into public.documents(project_id, building_id, code, title, doc_type, section_code)
  values (proj_b, bld_b, 'T80-B', 'T80 B doc', 'pd_section', 'АР')
  returning id into doc_b;

  -- Версии v1 (цели согласованы).
  insert into public.document_versions(document_id, project_id, building_id, stage_id, status, file_path, source_kind)
  values (doc_a, proj_a, sec_a, stage_a, 'draft', 'storage://t80/a-v1.pdf', 'pdf')
  returning id into v1_a;
  insert into public.document_versions(document_id, project_id, building_id, status, file_path, source_kind)
  values (doc_b, proj_b, bld_b, 'draft', 'storage://t80/b-v1.pdf', 'pdf')
  returning id into v1_b;

  perform pg_temp.ok(true, 'T80 setup: projects/buildings/versions created');

  -- ── Дефект 3: version с чужим building_id (с чужим stage) ────────
  perform pg_temp.expect_error(
    format('insert into public.document_versions(document_id,project_id,building_id,stage_id,status,file_path)
           values (%L,%L,%L,%L,''draft'',''storage://t80/x1.pdf'')',
           doc_a, proj_a, bld_b, stage_a),
    'P0001', 'dv cross-project building rejected');

  -- ── Дефект 3: version с чужим building_id (без stage) ────────────
  perform pg_temp.expect_error(
    format('insert into public.document_versions(document_id,project_id,building_id,status,file_path)
           values (%L,%L,%L,''draft'',''storage://t80/x2.pdf'')',
           doc_a, proj_a, bld_b),
    'P0001', 'dv cross-project building (no stage) rejected');

  -- ── Дефект 3: version с чужим project_id (свой building) ─────────
  -- building B + project A — отклоняется проверкой building.project_id
  perform pg_temp.expect_error(
    format('insert into public.document_versions(document_id,project_id,building_id,status,file_path)
           values (%L,%L,%L,''draft'',''storage://t80/x3.pdf'')',
           doc_a, proj_b, bld_b),
    'P0001', 'dv foreign project_id + own building of that project rejected');

  -- ── Дефект 4: current_version_id версии другого документа ────────
  perform pg_temp.expect_error(
    format('update public.documents set current_version_id = %L where id = %L', v1_b, doc_a),
    '23503', 'current_version_id of another document rejected');

  -- ── Дефект 3: документ с чужим building_id ───────────────────────
  perform pg_temp.expect_error(
    format('insert into public.documents(project_id,building_id,code,title,doc_type,section_code)
           values (%L,%L,''T80-ЧУЖИЙ'',''T80 bad doc'',''pd_section'',''АР'')', proj_a, bld_b),
    'P0001', 'doc cross-project building rejected');

  -- ── Дефект 3: документ с чужим stage ─────────────────────────────
  perform pg_temp.expect_error(
    format('insert into public.documents(project_id,stage_id,code,title,doc_type,section_code)
           values (%L,%L,''T80-ЧУЖ'',''T80 bad doc2'',''pd_section'',''АР'')', proj_b, stage_a),
    'P0001', 'doc cross-project stage rejected');

  -- ── Положительные: свои текущие/цели ─────────────────────────────
  update public.documents set current_version_id = v1_a where id = doc_a;
  perform pg_temp.ok(
    (select current_version_id from public.documents where id = doc_a) = v1_a,
    'own current_version accepted');

  delete from public.documents where id = doc_kr; -- не нужен далее
end;
$$;

do $$
declare
  proj_a  uuid;
  proj_b  uuid;
  bld_a   uuid;
  bld_b   uuid;
  stage_b uuid;
  doc_a   uuid;
  v1_a    uuid;
  v1_b    uuid;
  fld_a   uuid;
  ent_b   uuid;
begin
  select id into proj_a from public.projects where code = 'T80-A';
  select id into proj_b from public.projects where code = 'T80-B';
  select id into bld_a  from public.buildings where code = 'T80-S1';
  select id into bld_b  from public.buildings where code = 'T80-B-B';
  select d.id  into doc_a from public.documents d where d.code = 'T80-АР';
  select d.id  into v1_a  from public.document_versions d where d.document_id = doc_a and d.version_number = 1;
  select d.id  into v1_b  from public.document_versions d
    join public.documents dd on dd.id = d.document_id where dd.code = 'T80-B' and d.version_number = 1;

  -- ── Дефект 2: tec_fields c чужим building_id ─────────────────────
  perform pg_temp.expect_error(
    format('insert into public.tec_fields(document_version_id,building_id,field_code,field_data,confidence,extraction_method)
           values (%L,%L,''build_area'',''{"value":1}''::jsonb,0.9,''llm'')', v1_a, bld_b),
    'P0001', 'tec_field cross-project building rejected');

  -- ── Дефект 2: tec_fields c чужим stage_id ────────────────────────
  insert into public.stages(project_id, name, stage_number)
  values (proj_b, 'T80 B stage', 1)
  returning id into stage_b;

  perform pg_temp.expect_error(
    format('insert into public.tec_fields(document_version_id,stage_id,field_code,field_data,confidence,extraction_method)
           values (%L,%L,''build_area'',''{"value":1}''::jsonb,0.9,''llm'')', v1_a, stage_b),
    'P0001', 'tec_field cross-project stage rejected');

  -- ── Дефект 2: tec_fields c чужим entrance_id ─────────────────────
  insert into public.entrances(building_id, entrance_number)
  values (bld_b, 1)
  returning id into ent_b;

  perform pg_temp.expect_error(
    format('insert into public.tec_fields(document_version_id,entrance_id,field_code,field_data,confidence,extraction_method)
           values (%L,%L,''build_area'',''{"value":1}''::jsonb,0.9,''llm'')', v1_a, ent_b),
    'P0001', 'tec_field cross-project entrance rejected');

  -- ── Положительное: свой building в tec_fields ────────────────────
  insert into public.tec_fields(document_version_id, building_id, field_code, field_data, confidence, extraction_method)
  values (v1_a, bld_a, 'build_area', '{"value":5}'::jsonb, 0.90, 'llm')
  on conflict (document_version_id, field_code, building_id, entrance_id) do update
    set field_data = excluded.field_data
  returning id into fld_a;
  perform pg_temp.ok(true, 'own building in tec_fields OK');

  -- ── Вариант: source_document_version_id другого документа ────────
  perform pg_temp.expect_error(
    format('insert into public.tec_field_variants(tec_field_id,variant_index,value,confidence,extraction_method,source_document_version_id)
           values (%L,1,''{"value":1}''::jsonb,0.9,''llm'',%L)', fld_a, v1_b),
    'P0001', 'variant source_document_version foreign doc rejected');

  -- ── Вариант: source_document_version_id своего документа ─────────
  insert into public.tec_field_variants
    (tec_field_id, variant_index, value, confidence, extraction_method, source_document_version_id)
  values (fld_a, 1, '{"value":2}'::jsonb, 0.90, 'llm', v1_a);
  perform pg_temp.ok(true, 'variant own source_document_version OK');
end;
$$;

-- ── Дефект 9: view показывает актуальную (последнюю/утверждённую)
--    версию, а не обходит все версии.
create or replace function pg_temp.plan_has(p_sql text, p_pattern text, p_name text)
returns void
language plpgsql
as $$
declare
  p json;
begin
  execute 'explain (analyze, buffers, format json) ' || p_sql into p;
  insert into t_results(name, status, detail)
  values (p_name,
          case when p::text ~ p_pattern then 'PASS' else 'WARN' end,
          left(p::text, 400));
end;
$$;

do $$
declare
  doc_a  uuid;
  proj_a uuid;
  v1_a   uuid;
  v2_a   uuid;
  v3_a   uuid;
begin
  select d.id  into doc_a from public.documents d where d.code = 'T80-АР';
  select id into proj_a from public.projects where code = 'T80-A';
  select id into v1_a   from public.document_versions where document_id = doc_a and version_number = 1;

  -- v2 утверждена → current_version_id = v2
  insert into public.document_versions(document_id, project_id, status, file_path, lifecycle_phase)
  values (doc_a, proj_a, 'draft', 'storage://t80/a-v2.pdf', 'design')
  returning id into v2_a;
  update public.document_versions set status = 'approved', approved_at = now() where id = v2_a;

  perform pg_temp.ok(
    (select current_version_id from public.documents where id = doc_a) = v2_a,
    'approved v2 became current_version_id');

  -- поля в v2 и v3: view обязан показать именно v3 (последнюю версию)
  insert into public.tec_fields(document_version_id, field_code, field_data, confidence, extraction_method)
  values (v2_a, 'total_area', '{"value":100}'::jsonb, 0.95, 'llm');

  -- v3 (черновик, после утверждения): view покажет v3 — самую позднюю
  insert into public.document_versions(document_id, project_id, status, file_path, lifecycle_phase)
  values (doc_a, proj_a, 'draft', 'storage://t80/a-v3.pdf', 'design')
  returning id into v3_a;

  insert into public.tec_fields(document_version_id, field_code, field_data, confidence, extraction_method)
  values (v3_a, 'floors_count', '{"value":17}'::jsonb, 0.97, 'llm');

  perform pg_temp.ok(
    (select count(*) from public.v_tec_fields_current
      where document_id = doc_a and version_label = 'v3' and field_code = 'floors_count') = 1,
    'view shows latest v3 (draft after approval)');

  perform pg_temp.ok(
    (select count(*) from public.v_tec_fields_current
      where document_id = doc_a and version_label = 'v2') = 0,
    'view hides v2 (not the latest)');

  perform pg_temp.ok(
    (select count(*) from public.v_tec_fields_current where document_id = doc_a) = 1,
    'view returns exactly one version of the document');
end;
$$;

-- Замер производительности view на нагруженной БД — в 71_scale.sql.

select n, status, name, detail from t_results order by n;
select pg_temp.finish();
