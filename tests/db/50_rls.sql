\i /work/tests/db/_helpers_v2.sql

create or replace function pg_temp.id_of(p_code text)
returns uuid
language sql
security definer
set search_path = public
as $$
  select id from public.projects where code = p_code;
$$;

create or replace function pg_temp.ver_of(p_doc_code text, p_version int)
returns uuid
language sql
security definer
set search_path = public
as $$
  select dv.id
    from public.document_versions dv
    join public.documents d on d.id = dv.document_id
   where d.code = p_doc_code and dv.version_number = p_version;
$$;

create or replace function pg_temp.expect_any_error(p_sql text, p_name text)
returns void
language plpgsql
as $$
begin
  begin
    execute p_sql;
  exception when others then
    insert into t_results(name, status, detail)
    values (p_name, 'PASS', 'blocked: ' || sqlstate || ' ' || sqlerrm);
    return;
  end;
  insert into t_results(name, status, detail) values (p_name, 'FAIL', 'no error raised');
end;
$$;

grant select, insert on t_results to anon, authenticated, service_role;
grant usage, select on sequence t_results_n_seq to anon, authenticated, service_role;

delete from public.projects where code like 'T50%';

do $$
declare
  proj_a uuid;
  proj_b uuid;
  proj_pub uuid;
  bld_a uuid;
  bld_b uuid;
  bld_pub uuid;
  doc_a uuid;
  doc_b uuid;
  doc_pub uuid;
  v1_a uuid;
  v1_b uuid;
  v1_pub uuid;
  fld_a uuid;
  fld_b uuid;
begin
  insert into public.projects(owner_org, name, code, access_level, oks_type, fno_group_code)
  values ('org-a', 'T50 A', 'T50-A', 'private', 'nonlinear', '01.02') returning id into proj_a;
  insert into public.projects(owner_org, name, code, access_level, oks_type, fno_group_code)
  values ('org-b', 'T50 B', 'T50-B', 'private', 'nonlinear', '01.02') returning id into proj_b;
  insert into public.projects(owner_org, name, code, access_level, oks_type, fno_group_code)
  values ('org-a', 'T50 PUB', 'T50-PUB', 'public', 'nonlinear', '01.02') returning id into proj_pub;

  insert into public.buildings(project_id, kind, name, code)
  values (proj_a, 'building', 'T50 A building', 'T50-A-B') returning id into bld_a;
  insert into public.buildings(project_id, kind, name, code)
  values (proj_b, 'building', 'T50 B building', 'T50-B-B') returning id into bld_b;
  insert into public.buildings(project_id, kind, name, code)
  values (proj_pub, 'building', 'T50 PUB building', 'T50-P-B') returning id into bld_pub;

  insert into public.entrances(building_id, entrance_number, lifts_count)
  values (bld_a, 1, 2);

  insert into public.documents(project_id, building_id, code, title, doc_type, section_code)
  values (proj_a, bld_a, 'T50-АР', 'T50 A doc', 'pd_section', 'АР') returning id into doc_a;
  insert into public.documents(project_id, building_id, code, title, doc_type, section_code)
  values (proj_b, bld_b, 'T50-БР', 'T50 B doc', 'pd_section', 'АР') returning id into doc_b;
  insert into public.documents(project_id, building_id, code, title, doc_type, section_code)
  values (proj_pub, bld_pub, 'T50-ПР', 'T50 PUB doc', 'pd_section', 'АР') returning id into doc_pub;

  insert into public.document_versions(document_id, project_id, building_id, status, file_path, source_kind)
  values (doc_a, proj_a, bld_a, 'draft', 'storage://t50/a.pdf', 'pdf') returning id into v1_a;
  insert into public.document_versions(document_id, project_id, building_id, status, file_path, source_kind)
  values (doc_b, proj_b, bld_b, 'draft', 'storage://t50/b.pdf', 'pdf') returning id into v1_b;
  insert into public.document_versions(document_id, project_id, building_id, status, file_path, source_kind)
  values (doc_pub, proj_pub, bld_pub, 'draft', 'storage://t50/p.pdf', 'pdf') returning id into v1_pub;

  insert into public.tec_fields(document_version_id, building_id, field_code, field_data, confidence, extraction_method)
  values (v1_a, bld_a, 'total_area', '{"value":100}'::jsonb, 0.90, 'llm')
  returning id into fld_a;

  insert into public.tec_fields(document_version_id, building_id, field_code, field_data, confidence, extraction_method)
  values (v1_a, bld_a, 'build_area', '{"value":10}'::jsonb, 0.90, 'llm');

  insert into public.tec_fields(document_version_id, building_id, field_code, field_data, confidence, extraction_method)
  values (v1_b, bld_b, 'length_km', '{"value":5}'::jsonb, 0.90, 'llm')
  returning id into fld_b;

  insert into public.tec_fields(document_version_id, building_id, field_code, field_data, confidence, extraction_method)
  values (v1_pub, bld_pub, 'total_area', '{"value":300}'::jsonb, 0.90, 'llm');

  insert into public.tec_field_variants(tec_field_id, variant_index, value, confidence, extraction_method)
  values (fld_a, 1, '{"value":110}'::jsonb, 0.80, 'llm');
  insert into public.tec_field_variants(tec_field_id, variant_index, value, confidence, extraction_method)
  values (fld_b, 1, '{"value":6}'::jsonb, 0.80, 'llm');
end;
$$;

set role authenticated;
set request.jwt.claims = '{"sub":"11111111-1111-1111-1111-111111111111","org_id":"org-a","role":"authenticated"}';

select pg_temp.ok((select count(*) from public.projects where code like 'T50-%') = 2, 'org-a sees own + public projects');
select pg_temp.ok((select count(*) from public.projects where code = 'T50-B') = 0, 'org-a cannot read T50-B');
select pg_temp.ok((select count(*) from public.buildings where project_id = pg_temp.id_of('T50-A')) = 1, 'org-a sees own buildings');
select pg_temp.ok((select count(*) from public.buildings where project_id = pg_temp.id_of('T50-B')) = 0, 'org-a cannot see B buildings');
select pg_temp.ok((select count(*) from public.tec_fields where project_id = pg_temp.id_of('T50-A')) = 2, 'org-a sees own fields');
select pg_temp.ok((select count(*) from public.tec_fields where project_id = pg_temp.id_of('T50-B')) = 0, 'org-a cannot see B fields');
select pg_temp.ok((select count(*) from public.tec_field_variants v join public.tec_fields f on f.id = v.tec_field_id where f.project_id = pg_temp.id_of('T50-A')) = 1, 'org-a sees own variants');
select pg_temp.ok((select count(*) from public.tec_field_history where project_id = pg_temp.id_of('T50-A')) >= 2, 'org-a sees own history');
select pg_temp.ok((select count(*) from public.tec_field_history where project_id = pg_temp.id_of('T50-B')) = 0, 'org-a cannot see B history');
select pg_temp.ok((select count(*) from public.v_tec_fields_current where project_id = pg_temp.id_of('T50-A')) = 2, 'view shows A fields');
select pg_temp.ok((select count(*) from public.v_tec_fields_current where project_id = pg_temp.id_of('T50-B')) = 0, 'view hides B fields');
select pg_temp.ok(public.fn_project_allowed(pg_temp.id_of('T50-A')), 'fn_project_allowed true for A');
select pg_temp.ok(not public.fn_project_allowed(pg_temp.id_of('T50-B')), 'fn_project_allowed false for B');

with ins as (
  insert into public.projects(owner_org, name, code) values ('org-a', 'T50 A2', 'T50-A2')
  returning id)
select pg_temp.ok((select count(*) from ins) = 1, 'org-a can insert own project');

select pg_temp.expect_error(
  'insert into public.projects(owner_org, name, code) values (''org-b'', ''T50 X'', ''T50-X'')',
  '42501', 'org-a cannot insert org-b project');

with upd as (
  update public.projects set name = 'hacked' where id = pg_temp.id_of('T50-B')
  returning id)
select pg_temp.ok((select count(*) from upd) = 0, 'org-a cannot update B project');

with del as (
  delete from public.projects where id = pg_temp.id_of('T50-B')
  returning id)
select pg_temp.ok((select count(*) from del) = 0, 'org-a cannot delete B project');

select pg_temp.expect_error(
  format('insert into public.tec_fields(document_version_id, field_code, field_data, confidence, extraction_method) values (%L, ''length_km'', ''{"value":1}''::jsonb, 0.9, ''llm'')', pg_temp.ver_of('T50-БР', 1)),
  '42501', 'org-a cannot insert field into B version');

with ins as (
  insert into public.tec_fields(document_version_id, field_code, field_data, confidence, extraction_method)
  values (pg_temp.ver_of('T50-АР', 1), 'length_km', '{"value":1}'::jsonb, 0.9, 'llm')
  returning id)
select pg_temp.ok((select count(*) from ins) = 1, 'org-a can insert field into own version');

set request.jwt.claims = '{"sub":"22222222-2222-2222-2222-222222222222","org_id":"org-b","role":"authenticated"}';

select pg_temp.ok((select count(*) from public.projects where code like 'T50-%') = 2, 'org-b sees own + public projects');
select pg_temp.ok((select count(*) from public.projects where code = 'T50-A') = 0, 'org-b cannot read T50-A');
select pg_temp.ok(not public.fn_project_allowed(pg_temp.id_of('T50-A')), 'fn_project_allowed false for org-b on A');

set request.jwt.claims = '{"sub":"33333333-3333-3333-3333-333333333333","role":"authenticated"}';

select pg_temp.ok((select count(*) from public.projects where code like 'T50-%') = 1, 'no-org user sees only public project');
select pg_temp.ok((select count(*) from public.tec_fields where project_id = pg_temp.id_of('T50-PUB')) = 1, 'no-org user sees public fields');
select pg_temp.expect_error(
  'insert into public.projects(owner_org, name, code) values (''org-a'', ''T50 X2'', ''T50-X2'')',
  '42501', 'no-org user cannot insert project');

reset role;
set role anon;
set request.jwt.claims = '{"role":"anon"}';

select pg_temp.ok((select count(*) from public.projects where code like 'T50-%') = 1, 'anon sees only public project');
select pg_temp.ok((select count(*) from public.tec_field_catalog) = 93, 'anon can read field catalog');
select pg_temp.expect_error(
  'insert into public.projects(owner_org, name, code) values (''org-a'', ''T50 X3'', ''T50-X3'')',
  '42501', 'anon cannot insert project');

reset role;
set role service_role;
set request.jwt.claims = '{"role":"service_role"}';

select pg_temp.ok((select count(*) from public.projects where code like 'T50-%') = 4, 'service_role bypasses RLS');

reset role;

select n, status, name, detail from t_results order by n;
select pg_temp.finish();
