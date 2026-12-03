\i /work/tests/db/_helpers_v2.sql

delete from public.projects where code like 'T40%';

do $$
declare
  proj_a     uuid;
  proj_b     uuid;
  stilobate  uuid;
  stage_a    uuid;
  sec_a      uuid;
  ent_a      uuid;
  doc_a      uuid;
  doc_b      uuid;
  doc_c      uuid;
  v1_a       uuid;
  v2_a       uuid;
  v1_b       uuid;
  v1_c       uuid;
  building_b uuid;
  fld        uuid;
  vid        uuid;
begin
  insert into public.projects(owner_org, name, code, oks_type, fno_group_code)
  values ('org-t40-a', 'T40 A', 'T40-A', 'nonlinear', '01.02') returning id into proj_a;
  insert into public.projects(owner_org, name, code, oks_type, fno_group_code)
  values ('org-t40-b', 'T40 B', 'T40-B', 'nonlinear', '01.02') returning id into proj_b;

  insert into public.buildings(project_id, kind, name, code)
  values (proj_a, 'stilobate', 'T40 Stilobate', 'T40-STB') returning id into stilobate;
  insert into public.stages(project_id, stilobate_id, name, stage_number, status)
  values (proj_a, stilobate, 'T40 Stage', 1, 'design') returning id into stage_a;
  insert into public.buildings(project_id, kind, name, code, stilobate_id)
  values (proj_a, 'section', 'T40 Section', 'T40-S1', stilobate) returning id into sec_a;
  insert into public.entrances(building_id, entrance_number, lifts_count)
  values (sec_a, 1, 2) returning id into ent_a;

  insert into public.documents(project_id, building_id, stage_id, code, title, doc_type, section_code)
  values (proj_a, sec_a, stage_a, 'T40-АР', 'T40 AR', 'pd_section', 'АР') returning id into doc_a;
  insert into public.document_versions(document_id, project_id, building_id, stage_id, status, file_path, source_kind)
  values (doc_a, proj_a, sec_a, stage_a, 'draft', 'storage://t40/ar-v1.pdf', 'pdf') returning id into v1_a;
  insert into public.document_versions(document_id, project_id, building_id, stage_id, status, file_path, source_kind)
  values (doc_a, proj_a, sec_a, stage_a, 'draft', 'storage://t40/ar-v2.pdf', 'pdf') returning id into v2_a;

  insert into public.tec_fields(document_version_id, building_id, field_code, field_data, confidence, extraction_method)
  values
    (v2_a, sec_a, 'total_area', '{"value":100}'::jsonb, 0.90, 'llm'),
    (v2_a, null,  'build_area', '{"value":10}'::jsonb,  0.90, 'llm'),
    (v2_a, sec_a, 'floor_materials', '{"value":1}'::jsonb, 0.90, 'llm');

  insert into public.buildings(project_id, kind, name, code)
  values (proj_b, 'building', 'T40 B building', 'T40-BLD') returning id into building_b;
  insert into public.documents(project_id, building_id, code, title, doc_type, section_code)
  values (proj_b, building_b, 'T40-Б', 'T40 B doc', 'pd_section', 'АР') returning id into doc_b;
  insert into public.document_versions(document_id, project_id, building_id, status, file_path, source_kind)
  values (doc_b, proj_b, building_b, 'draft', 'storage://t40/b-v1.pdf', 'pdf') returning id into v1_b;

  insert into public.documents(project_id, code, title, doc_type, section_code)
  values (proj_a, 'T40-Ц', 'T40 C doc', 'pd_section', 'АР') returning id into doc_c;
  insert into public.document_versions(document_id, project_id, status, file_path, source_kind)
  values (doc_c, proj_a, 'draft', 'storage://t40/c-v1.pdf', 'pdf') returning id into v1_c;

  perform pg_temp.ok(
    (select parent_version_id from public.document_versions where id = v2_a) = v1_a,
    'v2 parent = v1');
  perform pg_temp.ok(
    (select stage_id from public.buildings where id = sec_a) = stage_a,
    'stilobate sync filled stage_id');

  perform pg_temp.expect_error(
    format('insert into public.document_versions(document_id,project_id,version_number,status,file_path) values (%L,%L,1,''draft'',''storage://t40/dup.pdf'')', doc_a, proj_a),
    '23505', 'duplicate version_number');

  vid := gen_random_uuid();
  perform pg_temp.expect_error(
    format('insert into public.document_versions(id,document_id,project_id,version_number,parent_version_id,status,file_path) values (%L,%L,%L,3,%L,''draft'',''storage://t40/self.pdf'')', vid, doc_a, proj_a, vid),
    '23514', 'parent_version_id = id');

  perform pg_temp.expect_error(
    format('insert into public.document_versions(document_id,project_id,version_number,parent_version_id,status,file_path) values (%L,%L,2,%L,''draft'',''storage://t40/parent.pdf'')', doc_c, proj_a, v1_a),
    '23503', 'parent from another document');

  perform pg_temp.expect_error(
    format('insert into public.tec_fields(document_version_id,field_code,field_data,confidence,extraction_method) values (%L,''build_area'',''{"value":2}''::jsonb,0.9,''llm'')', v2_a),
    '23505', 'duplicate target with NULLs');

  perform pg_temp.expect_error(
    format('insert into public.tec_fields(document_version_id,building_id,field_code,field_data,confidence,extraction_method) values (%L,%L,''roof_materials'',''{"value":1}''::jsonb,1.5,''llm'')', v2_a, sec_a),
    '23514', 'confidence out of range');

  perform pg_temp.expect_error(
    format('insert into public.tec_fields(document_version_id,building_id,field_code,field_data,confidence,extraction_method) values (%L,%L,''roof_materials'',''{"value":1}''::jsonb,0.9,''foo'')', v2_a, sec_a),
    '23514', 'invalid extraction_method');

  perform pg_temp.expect_error(
    format('insert into public.stages(project_id,name,stage_number,start_date,end_date) values (%L,''T40 Bad Stage'',99,current_date,current_date - 1)', proj_a),
    '23514', 'stage end_date < start_date');

  perform pg_temp.expect_error(
    format('insert into public.buildings(id,project_id,kind,name,code,stilobate_id) values (%L,%L,''building'',''T40 Self'',''T40-SELF'',%L)', sec_a, proj_a, sec_a),
    '23514', 'building is its own stilobate');

  perform pg_temp.expect_error(
    format('insert into public.stages(project_id,stilobate_id,name,stage_number) values (%L,%L,''T40 Stage 2'',2)', proj_a, stilobate),
    '23505', 'one stilobate = one stage');

  begin
    insert into public.tec_fields(document_version_id, building_id, field_code, field_data, confidence, extraction_method)
    values (v2_a, building_b, 'roof_materials', '{"value":1}'::jsonb, 0.90, 'llm')
    returning id into fld;
    insert into t_results(name, status, detail)
    values ('cross-project building accepted', 'WARN', 'no composite project FK on tec_fields');
    delete from public.tec_fields where id = fld;
  exception when others then
    insert into t_results(name, status, detail)
    values ('cross-project building rejected', 'PASS', sqlerrm);
  end;

  begin
    insert into public.document_versions(document_id, project_id, building_id, version_number, status, file_path)
    values (doc_a, proj_a, building_b, 50, 'draft', 'storage://t40/cross.pdf')
    returning id into vid;
    insert into t_results(name, status, detail)
    values ('cross-project version building accepted', 'WARN', 'no composite project FK on document_versions');
    delete from public.document_versions where id = vid;
  exception when others then
    insert into t_results(name, status, detail)
    values ('cross-project version building rejected', 'PASS', sqlerrm);
  end;

  begin
    update public.documents set current_version_id = v1_c where id = doc_a;
    insert into t_results(name, status, detail)
    values ('current_version_id to another document accepted', 'WARN', 'no composite (current_version_id, document_id) FK');
    update public.documents set current_version_id = v2_a where id = doc_a;
  exception when others then
    insert into t_results(name, status, detail)
    values ('current_version_id to another document rejected', 'PASS', sqlerrm);
  end;

  insert into public.tec_field_variants(tec_field_id, variant_index, value, confidence, extraction_method, is_selected)
  values
    ((select id from public.tec_fields where document_version_id = v2_a and field_code = 'floor_materials'), 1, '{"value":10}'::jsonb, 0.80, 'llm', false),
    ((select id from public.tec_fields where document_version_id = v2_a and field_code = 'floor_materials'), 2, '{"value":20}'::jsonb, 0.90, 'llm', true);

  perform pg_temp.warn(
    (select field_data from public.tec_fields where document_version_id = v2_a and field_code = 'floor_materials') = '{"value":20}'::jsonb,
    'variant INSERT is_selected applies to canonical',
    'canonical=' || (select field_data::text from public.tec_fields where document_version_id = v2_a and field_code = 'floor_materials'));

  update public.tec_field_variants
     set is_selected = true
   where tec_field_id = (select id from public.tec_fields where document_version_id = v2_a and field_code = 'floor_materials')
     and variant_index = 2;

  perform pg_temp.ok(
    (select field_data from public.tec_fields where document_version_id = v2_a and field_code = 'floor_materials') = '{"value":20}'::jsonb,
    'variant UPDATE is_selected applies to canonical');

  perform pg_temp.ok(
    (select count(*) from public.tec_field_variants where tec_field_id = (select id from public.tec_fields where document_version_id = v2_a and field_code = 'floor_materials') and is_selected) = 1,
    'exactly one selected variant');

  insert into public.tec_fields(document_version_id, building_id, field_code, field_data, confidence, extraction_method)
  values (v2_a, sec_a, 'foundation_materials', '{"value":5}'::jsonb, 0.50, 'llm')
  returning id into fld;

  perform pg_temp.ok(
    (select needs_review from public.tec_fields where id = fld),
    'confidence < 0.70 sets needs_review');

  perform pg_temp.expect_error(
    'update public.tec_field_history set comment = ''tamper'' where id = (select min(id) from public.tec_field_history)',
    'P0001', 'history update blocked');

  perform pg_temp.expect_error(
    'delete from public.tec_field_history where id = (select min(id) from public.tec_field_history)',
    'P0001', 'history delete blocked');
end;
$$;

do $$
declare
  proj_del uuid;
  bld      uuid;
  doc      uuid;
  ver      uuid;
  hist     int;
begin
  insert into public.projects(owner_org, name, code, oks_type, fno_group_code)
  values ('org-t40-del', 'T40 DEL', 'T40-DEL', 'nonlinear', '01.02') returning id into proj_del;
  insert into public.buildings(project_id, kind, name, code)
  values (proj_del, 'building', 'T40 DEL building', 'T40-DEL-B') returning id into bld;
  insert into public.documents(project_id, building_id, code, title, doc_type, section_code)
  values (proj_del, bld, 'T40-DEL-АР', 'T40 DEL doc', 'pd_section', 'АР') returning id into doc;
  insert into public.document_versions(document_id, project_id, building_id, status, file_path, source_kind)
  values (doc, proj_del, bld, 'draft', 'storage://t40/del-v1.pdf', 'pdf') returning id into ver;
  insert into public.tec_fields(document_version_id, building_id, field_code, field_data, confidence, extraction_method)
  values
    (ver, bld, 'total_area', '{"value":100}'::jsonb, 0.90, 'llm'),
    (ver, bld, 'build_area', '{"value":10}'::jsonb,  0.90, 'llm');

  select count(*) into hist from public.tec_field_history where project_id = proj_del;
  perform pg_temp.ok(hist >= 2, 'history rows created for cascade project', hist::text);

  delete from public.projects where id = proj_del;

  perform pg_temp.ok((select count(*) from public.buildings where project_id = proj_del) = 0, 'cascade removed buildings');
  perform pg_temp.ok((select count(*) from public.documents where project_id = proj_del) = 0, 'cascade removed documents');
  perform pg_temp.ok((select count(*) from public.document_versions where project_id = proj_del) = 0, 'cascade removed versions');
  perform pg_temp.ok((select count(*) from public.tec_fields where project_id = proj_del) = 0, 'cascade removed fields');
  perform pg_temp.ok((select count(*) from public.tec_field_history where project_id = proj_del) >= hist, 'history survives project delete');
end;
$$;

do $$
declare
  proj_cur uuid;
  doc_cur  uuid;
  v1_cur   uuid;
  v2_cur   uuid;
begin
  select id into proj_cur from public.projects where code = 'T40-A';
  insert into public.documents(project_id, code, title, doc_type, section_code)
  values (proj_cur, 'T40-CUR', 'T40 current doc', 'pd_section', 'АР') returning id into doc_cur;
  insert into public.document_versions(document_id, project_id, status, file_path, source_kind)
  values (doc_cur, proj_cur, 'draft', 'storage://t40/cur-v1.pdf', 'pdf') returning id into v1_cur;
  insert into public.tec_fields(document_version_id, field_code, field_data, confidence, extraction_method)
  values (v1_cur, 'total_area', '{"value":200}'::jsonb, 0.90, 'llm');

  -- v1 утверждена; затем обычным INSERT добавляем v2.
  update public.document_versions set status = 'approved', approved_at = now() where id = v1_cur;
  insert into public.document_versions(document_id, project_id, status, file_path, source_kind)
  values (doc_cur, proj_cur, 'draft', 'storage://t40/cur-v2.pdf', 'pdf') returning id into v2_cur;

  -- Отката нет: v2 сразу становится актуальной (авто-триггер), v1 -> superseded.
  perform pg_temp.ok((select version_number from public.document_versions where id = v2_cur) = 2, 'T40-CUR new version number = 2');
  perform pg_temp.ok((select current_version_id from public.documents where id = doc_cur) = v2_cur, 'T40-CUR new version became current (auto)');
  perform pg_temp.ok((select status from public.document_versions where id = v1_cur) = 'superseded', 'T40-CUR prior approved -> superseded');
  perform pg_temp.ok((select valid_to from public.document_versions where id = v1_cur) is not null, 'T40-CUR superseded v1 has valid_to');
  perform pg_temp.ok((select count(*) from public.document_versions where document_id = doc_cur) = 2, 'T40-CUR both versions retained');
end;
$$;

select n, status, name, detail from t_results order by n;
select pg_temp.finish();
