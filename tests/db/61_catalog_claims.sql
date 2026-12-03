\i /work/tests/db/_helpers_v2.sql

select pg_temp.ok(
  (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind = 'r') = 10,
  'tables = 10 (ARCHITECTURE.md §1.3)');

select pg_temp.ok(
  (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind = 'v') = 1,
  'views = 1 (v_tec_fields_current)');

select pg_temp.ok(
  (select count(*) from pg_trigger t
      join pg_class c on c.oid = t.tgrelid
      join pg_namespace n on n.oid = c.relnamespace
     where n.nspname = 'public' and not t.tgisinternal) = 21,
  'triggers = 21 (15 base + 2 fixes03 + 4 fixes04)');

select pg_temp.ok(
  (select count(*) from pg_policies where schemaname = 'public') = 11,
  'RLS policies = 11');

select pg_temp.ok(
  (select count(*) from pg_index i
      join pg_class c on c.oid = i.indrelid
      join pg_namespace n on n.oid = c.relnamespace
     where n.nspname = 'public') = 58,
  'indexes in pg_index = 58 (composite FK reuses uq_version_id_document)');

select pg_temp.ok(
  (select count(*) from public.tec_field_catalog) = 93,
  'catalog rows actual = 93');

-- ARCHITECTURE.md поправлено: 95 → 93 (дефект 7, 23.11.2026)

select pg_temp.ok(
  (select count(distinct field_code) from public.tec_field_catalog)
  = (select count(*) from public.tec_field_catalog),
  'field_code unique');

select pg_temp.ok(
  (select count(*) from public.tec_field_catalog where norm_ref is null or trim(norm_ref) = '') = 0,
  'norm_ref filled for all rows');

select pg_temp.ok(
  (select count(*) from public.tec_field_catalog
    where field_group not in ('basic','housing','energy','linear','industry','housing_snip','expertise')) = 0,
  'field_group values valid');

select pg_temp.ok(
  (select count(*) from public.tec_field_catalog
    where value_type not in ('scalar','array','object')) = 0,
  'value_type values valid');

select pg_temp.ok(
  (select count(*) from (
      select unnest(fno_groups) as g from public.tec_field_catalog
   ) x
   where g !~ '^[0-9]{2}\.[0-9]{2}$') = 0,
  'fno_groups entries match NN.NN');

select pg_temp.ok(
  (select count(distinct field_group) from public.tec_field_catalog) = 7,
  'all 7 field groups present');

select pg_temp.ok(
  (select count(*) from public.tec_field_catalog
    where field_code = any (array[
      'total_area','residential_area','residential_area_with_balcony',
      'floors_count','ito_systems','parking_spaces_count'
    ])) = 6,
  'all field codes used by 02_versioning.sql exist in catalog');

select pg_temp.ok(
  exists (select 1 from pg_class c join pg_am am on am.oid = c.relam where am.amname = 'hnsw'),
  'HNSW index exists');

select pg_temp.ok(
  (select i.indnullsnotdistinct from pg_index i join pg_class c on c.oid = i.indexrelid
    where c.relname = 'uq_tec_field_target'),
  'uq_tec_field_target uses NULLS NOT DISTINCT');

select pg_temp.ok(
  coalesce((select array_to_string(c.reloptions, ',') from pg_class c
             join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'public' and c.relname = 'v_tec_fields_current'), '')
  like '%security_invoker=true%',
  'view uses security_invoker');

select field_group, count(*) as fields
  from public.tec_field_catalog
 group by field_group
 order by field_group;

select n, status, name, detail from t_results order by n;
select pg_temp.finish();
