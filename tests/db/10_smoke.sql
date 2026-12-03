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
  exists (select 1 from pg_extension where extname = 'vector'),
  'extension vector installed'
);

select pg_temp.check(
  (select count(*) from pg_class c
     join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind = 'r') = 10,
  'public tables = 10'
);

select pg_temp.check(
  exists (select 1 from pg_class c
            join pg_namespace n on n.oid = c.relnamespace
           where n.nspname = 'public' and c.relname = 'v_tec_fields_current'
             and c.relkind = 'v'),
  'view v_tec_fields_current exists'
);

select pg_temp.check(
  coalesce((select array_to_string(c.reloptions, ',')
              from pg_class c
              join pg_namespace n on n.oid = c.relnamespace
             where n.nspname = 'public' and c.relname = 'v_tec_fields_current'), '') like '%security_invoker=true%',
  'view uses security_invoker'
);

select pg_temp.check(
  (select count(*) from pg_trigger t
      join pg_class c on c.oid = t.tgrelid
      join pg_namespace n on n.oid = c.relnamespace
     where n.nspname = 'public' and not t.tgisinternal) >= 15,
  'triggers >= 15 (base + fixes03 + fixes04)'
);

select pg_temp.check(
  (select count(*) from pg_policy p
     join pg_class c on c.oid = p.polrelid
     join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public') = 11,
  'policies = 11'
);

select pg_temp.check(
  (select count(*) from pg_class c
     join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind in ('r','p')
      and c.relrowsecurity) = 10,
  'RLS enabled on 10 tables'
);

select pg_temp.check(
  (select count(*) from public.tec_field_catalog) >= 90,
  'catalog populated (>=90)'
);

select pg_temp.check(
  (select count(*) from public.tec_field_catalog) =
  (select count(distinct field_code) from public.tec_field_catalog),
  'catalog field_code unique'
);

select pg_temp.check(
  exists (select 1 from pg_index i
            join pg_class ic on ic.oid = i.indexrelid
            join pg_am am on am.oid = ic.relam
           where am.amname = 'hnsw'),
  'HNSW index exists'
);

select pg_temp.check(
  (select i.indnullsnotdistinct
     from pg_index i
     join pg_class ic on ic.oid = i.indexrelid
    where ic.relname = 'uq_tec_field_target'),
  'uq_tec_field_target uses NULLS NOT DISTINCT'
);

select pg_temp.check(
  (select count(*) from pg_index i
     join pg_class c on c.oid = i.indrelid
     join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public') >= 40,
  'indexes >= 40'
);

select 'TABLES=' || (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname='public' and c.relkind='r') ||
       ' VIEWS=' || (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname='public' and c.relkind='v') ||
       ' INDEXES=' || (select count(*) from pg_index i join pg_class c on c.oid=i.indrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='public') ||
       ' TRIGGERS=' || (select count(*) from pg_trigger t join pg_class c on c.oid=t.tgrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and not t.tgisinternal) ||
       ' POLICIES=' || (select count(*) from pg_policy p join pg_class c on c.oid=p.polrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='public') ||
       ' CATALOG=' || (select count(*) from public.tec_field_catalog) as object_counts;
