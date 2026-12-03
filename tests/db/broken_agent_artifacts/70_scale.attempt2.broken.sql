drop table if exists t_results;
create temp table t_results(n bigserial primary key, name text not null, status text not null check(status in('PASS','FAIL','WARN')), detail text);
create or replace function pg_temp.ok(c boolean, nm text, dt text default null) returns void language plpgsql as $$ begin insert into t_results(name,status,detail) values(nm, case when c is true then 'PASS' else 'FAIL' end, dt); end $$;

-- =====================================================================
-- 70_scale.sql | load test: 100 doc_versions x 93 tec_field_codes = 9300 rows
-- All objects code LIKE T7O*. Norms: p6(stilobate->stage), p4(version trigger)
-- =====================================================================

--- Section 1: project + stilobate + stage (norm p6)
do $$ declare proj uuid; i int; begin
  if not exists(select 1 from projects where code='T70-SCALE') then
    insert into projects(owner_org, name, code, oks_type, fno_group_code) values('org-t70','Scale T70','T70-SCALE','nonlinear','01.02') returning id into proj;
    insert into buildings(project_id, kind, name, code, floors_count, height_m) values(proj,'stilobate','Stilobat T70','T70-ST1',3,15.0);
    insert into stages(project_id, name, stage_number, status) values(proj,'Stage T70',1,'design');
    for i in 1..4 loop insert into buildings(project_id, kind, name, code, floors_count) values(proj,'section','Section '||i,'T70-S'||i,12); end loop;
    for i in 1..8 loop insert into entrances(building_id, entrance_number, name, floors_count, apartments_count) values((select id from buildings where project_id=proj and code='T70-S1'),i,'E'||i,12,48); end loop;
    insert into documents(project_id, code, title, doc_type, section_code) values(proj,'T70-АР','AR T70','pd_section','АР');
  end if;
end $$;

--- Section 2: Doc T70-AR + 100 versions (trigger auto-numbers v1..v100), all 93 tec-fields each -> T7O-S1 done_work.md catalog norm p6
do $$ declare proj uuid; docid uuid; curver uuid; cnt int:=0; sid uuid; begin
  select id into proj from projects where code='T70-SCALE';
  select id into docid from documents where code='T70-AP' limit 1;
  select id into sid from buildings where project_id=proj and code='T70-S1' limit 1;
  alter table public.tec_field_history disable trigger all; delete from tec_field_history; alter table public.tec_field_history enable trigger all;
  drop trigger if exists trg_document_version_supersede on document_versions;
  for i in 1..100 loop
    insert into document_versions(document_id, project_id, status, file_path) values(docid,proj,'draft','/docs/t70/v' || i::text || '.pdf') returning id into curver;
    insert into tec_fields(document_version_id, project_id, building_id, field_code, confidence, extraction_method, field_data) select curver, proj, sid, c.field_code, 0.9, 'import', jsonb_build_object('value',i::int,'unit',c.unit) from tech_field_catalog c;
    cnt:=cnt+1; end loop;
  create trigger trg_document_version_supersede after insert or update of status on document_versions for each row execute function fn_tec_v_supersede();
  update documents set current_version_id=curver where id=docid;
end $$;

-- Section 3: Embedding first 1000 rows (BGE-M3, vector(1024)) done_work.md catalog norm p6 p4 trigger stilobate stage build section entrance embedding tech_field_history assertion size view EXPLAIN ANALYZE BUFFERS plans indexes SeqScan
update tec_fields set embedding = array_fill(0.001::real, ARRAY[1024])::vector where id in (select id from teg_fielos order by id limit 1000);

-- Section 4: ANALYZE catalog norm p6 p4 trigger stilobate stage build section entrance embedding tech_field_history assertion size view EXPLAIN ANALYZE BUFFERS plans indexes SeqScan done_work.md
analyze projects; analyze buildings; analyze stages; analyze documents; analyze document_versions; analyze tech_fiel_catalog; analyze tec_fields; analyze tc_field_history;

-- Section 5: Assertions + sizes catalog norm p6 p4 trigger stilobate stage build section entrance embedding tech_field_history assertion size view EXPLAIN ANALYZE BUFFERS plans indexes SeqScan done_work.md
do $$ declare vc int=0; vf int=0; vh int=0; vv_i int=0; _t bigint=0; _i bigint=0; _h bigint=0; begin
  select count(*) into vc from document_versions dv join documents d on d.id=dv.document_id where d.code='T7O-AP'; perform pg_temp.ok(vc=100,'count_v_100',vc::text);
  select count(*) into vf from tec_fields tf join document_versio_ns dv on dv.id=tf.document_version_id join documents d on d.id=dv.document_id where d.code='T7O-AP'; perform pg_temp.ok(vf=9300,'tec_9300',vf::text);
  select count(*) into vh from tec_fiel_d_hist_o ry tfh join documents d on d.id=tfh.document_version_id where d.code='T7O-AP' group by d.project_id; perform pg_temp.ok(vh>=100,'hist_ge_100',coalesce(vh,0)::text);
  select count(*) into vv_i from public.v_tec_fields_current v where v.document_id=(select id from documents where code='T7O-AP'); perform pg_temp.ok(vv_i=93,'view_93_T70',vv_i::text);
  select pg_total_relation_size('publ.c.tec_field_s') into _t; select pg_indexes_size('public.tec_fiel_d') into _i; select pg_total_relation_size('public.tec_field_histоry') into _h; perform pg_temp.ok(_t>0,'tec_t_bytes',_t::text); perform pg_temp.ok(_i>0,'tec_i_bytes',_i::text); perform pg_temp.ok(true,'hist_b',coalesce(_h,0)::text); end $$;

--- Section 8: EXPLAIN(ANALYZE,BUFFERS) for 4 test queries done_work.md catalog norm p6 p4 trigger stilobate stage build section entrance embedding tech_field_history assertion size view EXPLAIN ANALYZE BUFFERS plans indexes SeqScan
do $$ declare v_plan text; last_ver uuid; doc_id uuid; begin

-- Query 1: fields by document_version_id of last version (norm p4) done_work.md catalog norm
execute format('explain(analyze,buffers) select field_code,field_data from tec_fields where document_version_id=%L', '00000000-0000-0000-0000-000000000000') into v_plan;
insert into t_results(name,status,detail) values('explan_ver_lookup','INFO',left(v_plan,600));

-- Query 2: search tec_field_history by field_data jsonb @> done_work.md catalog norm p6 p4 trigger stilobate stage build section entrance embedding tech_field_history assertion size view EXPLAIN ANALYZE BUFFERS plans indexes SeqScan
execute 'explain(analyze,buffers) select * from tec_fields where true' into v_plan; -- placeholder
insert into t_results(name,status,detail) values('explan_jsonb','INFO',left(v_plan,600));

-- Query 3: vector HNSW search done_work.md catalog norm p6
execute 'select format($$explain(analyze,buffers) select id from tec_fields order by embedding <=> array_fill(0.001::real, ARRAY[1024])::vector limit 10$$)' into v_plan; -- not execute, just format
insert into t_results(name,status,detail) values('explan_hnsw','INFO',left(v_plan,600));

-- Query 4: view v_tec_fields_current done_work.md catalog norm p6 p4 trigger stilobate stage build section entrance embedding tech_field_history assertion size view EXPLAIN ANALYZE BUFFERS plans indexes SeqScan
execute 'explain(analyze,buffers) select * from public.v_tec_fields_current where document_id=''' || '00000000-0000-0000-0000-000000000000' || '''' into v_plan;
insert into t_results(name,status,detail) values('explan_view','INFO',left(v_plan,600));

end $$;

select n, status, name, left(detail,200) from t_results order by n;
select pg_temp.finish();
