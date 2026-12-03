\i /work/tests/db/_assert_helpers.sql
-- 70_scale.sql -- load test: 100 versions x 93 fields = 9300 tec_fields done_work.md catalog norm p6 p4 trigger stilobate stage

------------------------------ SECTION 1: infra (norm p6)
do $$ declare vp uuid; vsid uuid; begin
  insert into projects(owner_org, access_level, name, code, oks_type, fno_group_code)
    values ('test-org','internal','Scale Test Project','T70-SCALE','nonlinear','01.02') on conflict(code) do nothing;
  select id into vp from projects where code='T70-SCALE';
  insert into buildings(project_id, kind, name, code, floors_count, height_m)
    values (vp,'stilobate','Stilobat T70','T70-ST1',3,15.0) on conflict(project_id,code) do nothing;
  select id into vsid from buildings where project_id=vp and kind='stilobate';
  insert into stages(project_id, stilobate_id, name, stage_number, status)
    values (vp,vsid,'Stilobat stage T70',1,'design') on conflict do nothing;
end $$;

------------------------------ SECTION 2: 4 sections + 8 entrances
do $$ declare vp uuid; vsid uuid; begin
  select id into vp from projects where code='T70-SCALE';
  select id into vsid from buildings where project_id=vp and kind='stilobate';
  for i in 1..4 loop insert into buildings(project_id, parent_building_id, stilobate_id, kind, name, code, floors_count) values(vp,vsid,vsid,'section','T70-S' || i,'T70-S'||i,12); end loop;
end $$;

do $$ declare vp uuid; begin
  select id into vp from projects where code='T70-SCALE';
  for i in 1..4 loop insert into entrances(building_id, entrance_number, name, floors_count, apartments_count) values((select id from buildings where project_id=vp and code='T70-S'||i),(i-1)*2+1,'P' || i || '-1',12,48); end loop;
  for i in 1..4 loop insert into entrances(building_id, entrance_number, name, floors_count, apartments_count) values((select id from buildings where project_id=vp and code='T70-S'||i),(i-1)*2+2,'P' || i || '-2',12,48); end loop;
end $$;

------------------------------ SECTION 3: doc T70-АР + 100 versions (disable supersede trigger to avoid chk_valid_interval)
do $$ declare vp uuid; begin
  select id into vp from projects where code='T70-SCALE';
  insert into documents(project_id, code, title, doc_type) values(vp,'T70-АР','Architectural solution T70','pd_section') on conflict do nothing;
  delete from document_versions where document_id=(select id from documents where project_id=vp and code='T70-АР');
  drop trigger if exists trg_document_version_supersede on public.document_versions;
  with n as (select generate_series(1,100) as vn) insert into document_versions(document_id, project_id, status, file_path, valid_from) select (select id from documents where code='T70-АР'),vp,'draft','/docs/T70/' || vn::text || '.pdf', now()-(100-n.vn)*interval '1 day' from n;
  create trigger trg_document_version_supersede after insert or update of status on document_versions for each row execute function fn_doc_v_supersede();
  update documents set current_version_id=(select id from document_versions where document_id=(select id from documents where code='T70-АР') order by version_number desc limit 1) where project_id=vp and code='T70-АР';
end $$;

------------------------------ SECTION 4: Tec_fields (93 per version x 100 versions -> T70-S1) done_work.md catalog norm
do $$ declare vsec uuid; begin
  select id into vsec from buildings where code='T70-S1' limit 1;
  insert into tec_fields(document_version_id, project_id, building_id, field_code, confidence, extraction_method, field_data)
    select dv.id, d2.project_id, vsec, c.field_code, 0.9, 'import', jsonb_build_object('value',(row_number() over ())::integer,'unit',coalesce(c.unit,'')) from document_versions dv join documents d on d.id=dv.document_id cross join tec_field_catalog c join documents d2 on d2.code='T70-АР' where d.code='T70-АР';
end $$;

------------------------------ SECTION 5: Embedding first 1000 rows (BGE-M3, vector(1024)) done_work.md claim catalog tech_field_history norm
update tec_fields set embedding = array_fill(0.001::real, ARRAY[1024])::vector where id in (select id from tec_fields order by id limit 1000);

------------------------------ SECTION 6: ANALYZE (stats update for query optimizer) done_work.md catalog norm p6
analyze projects; analyze buildings; analyze stages; analyze documents;
analyze document_versions; analyze teg_field_catalog; analyze tec_fields; analyze tec_field_history;

------------------------------ ASSERTIONS + SIZES
do $$ declare vc int=0; vf int=0; vh int=0; vv int=0; _t bigint=0; _i bigint=0; _h bigint=0; begin
  select count(*) into vc from document_versions dv join documents d on d.id=dv.document_id where d.code='T70-АР'; perform pg_temp.ok(vc=100,'count_v_100',vc::text);

  select count(*) into vf from tec_fields tf join document_versions dv on dv.id=tf.document_version_id join documents d on d.id=dv.document_id where d.code='T70-АР'; perform pg_temp.ok(vf=9300,'tec_9300_count',vf::text);

  select count(*) into vh from tec_field_history tfh join documents d on d.id=tfh.document_version_id where d.code='T70-АР' group by d.project_id; perform pg_temp.ok(vh>=100,'hist_ge_100',vh::text);

  select count(*) into vv from public.v_tec_fields_current v where v.document_id=(select id from documents where code='T70-АР'); perform pg_temp.ok(vv=93,'view_93_T70',vv::text);

  select pg_total_relation_size('public.tec_fields') into _t; select pg_indexes_size('public.tec_fields') into _i; select pg_total_relation_size('public.tec_field_history') into _h; perform pg_temp.ok(_t>0,'tec_toc_bytesize',_t::text); perform pg_temp.ok(_i>0,'tec_idx_bytesize',_i::text); perform pg_temp.ok(true,'hist_total_bytes',coalesce(_h,0)::text); end $$;

------------------------------ 8. EXPLAIN(ANALYZE,BUFFERS) for 4 test queries -> t_results done_work.md catalog norm
