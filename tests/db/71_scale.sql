\i /work/tests/db/_helpers_v2.sql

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

\timing on

do $$
declare
  proj  uuid;
  stil  uuid;
  stage uuid;
  sec   uuid;
  doc   uuid;
  ver   uuid;
  i     int;
begin
  if not exists (select 1 from public.projects where code = 'T71-SCALE') then
    insert into public.projects(owner_org, name, code, oks_type, fno_group_code)
    values ('org-t71', 'T71 scale', 'T71-SCALE', 'nonlinear', '01.02')
    returning id into proj;

    insert into public.buildings(project_id, kind, name, code)
    values (proj, 'stilobate', 'T71 stilobate', 'T71-STB')
    returning id into stil;

    insert into public.stages(project_id, stilobate_id, name, stage_number, status)
    values (proj, stil, 'T71 stage', 1, 'design')
    returning id into stage;

    insert into public.buildings(project_id, kind, name, code, stilobate_id)
    values (proj, 'section', 'T71 section 1', 'T71-S1', stil)
    returning id into sec;

    for i in 2..4 loop
      insert into public.buildings(project_id, kind, name, code, stilobate_id)
      values (proj, 'section', 'T71 section ' || i, 'T71-S' || i, stil);
    end loop;

    for i in 1..8 loop
      insert into public.entrances(building_id, entrance_number, floors_count, apartments_count, lifts_count)
      values (sec, i, 17, 136, 2);
    end loop;

    insert into public.documents(project_id, building_id, stage_id, code, title, doc_type, section_code)
    values (proj, sec, stage, 'T71-АР', 'T71 AR', 'pd_section', 'АР')
    returning id into doc;

    for i in 1..100 loop
      insert into public.document_versions(document_id, project_id, building_id, stage_id, status, file_path, source_kind)
      values (doc, proj, sec, stage, 'draft', 'storage://t71/v' || i || '.pdf', 'pdf')
      returning id into ver;

      insert into public.tec_fields(document_version_id, building_id, field_code, field_data, confidence, extraction_method)
      select ver, sec, c.field_code,
             jsonb_build_object('value', i, 'unit', c.unit),
             0.90, 'import'
        from public.tec_field_catalog c;
    end loop;
  end if;

  select id into sec from public.buildings where code = 'T71-S1';

  update public.tec_fields
     set embedding = array_fill(0.001::real, ARRAY[1024])::vector
   where embedding is null
     and id in (select id from public.tec_fields where building_id = sec order by id limit 1000);
end;
$$;

analyze public.tec_fields;
analyze public.tec_field_history;

select pg_temp.ok(
  (select count(*) from public.document_versions dv
     join public.documents d on d.id = dv.document_id
    where d.code = 'T71-АР') = 100,
  '100 versions generated');

select pg_temp.ok(
  (select count(*) from public.tec_fields f
     join public.document_versions dv on dv.id = f.document_version_id
     join public.documents d on d.id = dv.document_id
    where d.code = 'T71-АР') = 9300,
  '9300 tec_fields generated');

select pg_temp.ok(
  (select count(*) from public.tec_field_history h
     join public.projects p on p.id = h.project_id
    where p.code = 'T71-SCALE') >= 9300,
  'audit history >= 9300');

select pg_temp.ok(
  (select count(*) from public.v_tec_fields_current
    where document_id = (select id from public.documents where code = 'T71-АР')) = 93,
  'view returns 93 latest fields');

select pg_size_pretty(pg_total_relation_size('public.tec_fields')) as tec_fields_total,
       pg_size_pretty(pg_indexes_size('public.tec_fields')) as tec_fields_indexes,
       pg_size_pretty(pg_total_relation_size('public.tec_field_history')) as history_total;

explain (analyze, buffers)
select * from public.tec_fields
 where document_version_id = (
   select dv.id from public.document_versions dv
     join public.documents d on d.id = dv.document_id
    where d.code = 'T71-АР'
    order by dv.version_number desc
    limit 1);

explain (analyze, buffers)
select * from public.tec_fields
 where field_data @> '{"value":50}'::jsonb;

explain (analyze, buffers)
select id from public.tec_fields
 where embedding is not null
 order by embedding <=> array_fill(0.001::real, ARRAY[1024])::vector
 limit 10;

explain (analyze, buffers)
select * from public.v_tec_fields_current
 where document_id = (select id from public.documents where code = 'T71-АР');

select pg_temp.plan_has(
  $q$select * from public.tec_fields where document_version_id = (select dv.id from public.document_versions dv join public.documents d on d.id = dv.document_id where d.code = 'T71-АР' order by dv.version_number desc limit 1)$q$,
  'Index Scan|Bitmap Index Scan',
  'version query uses an index');

select pg_temp.plan_has(
  $q$select * from public.tec_fields where field_data @> '{"value":50}'::jsonb$q$,
  'idx_tec_fields_data_gin|Bitmap Index Scan',
  'jsonb query uses GIN or bitmap index');

select pg_temp.plan_has(
  $q$select id from public.tec_fields where embedding is not null order by embedding <=> array_fill(0.001::real, ARRAY[1024])::vector limit 10$q$,
  'idx_tec_fields_embedding',
  'vector query uses HNSW index');

select pg_temp.plan_has(
  $q$select * from public.v_tec_fields_current where document_id = (select id from public.documents where code = 'T71-АР')$q$,
  'Index Scan|Bitmap Index Scan',
  'view query uses an index');

select n, status, name from t_results order by n;
select pg_temp.finish();
