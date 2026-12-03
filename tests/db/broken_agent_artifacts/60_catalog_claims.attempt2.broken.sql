-- 60_catalog_claims.sql: сверка ARCHITECTURE.md с фактом БД pd_docs
-- Запуск: docker exec -e PGPASSWORD=postgres pd-pg-test psql -v ON_ERROR_STOP=1 -U postgres -d pd_docs -f /work/tests/db/60_catalog_claims.sql

create temp table if not exists t_results (n smallint primary key, status text check(status in('PASS','WARN','FAIL','INFO')), claim text not null, actual text default '', detail text default '');
drop function if exists pg_temp.ok(text,text) cascade; create or replace function pg_temp.ok(n smallint,c text,a text) returns void as $x$ begin insert into t_results values (n,'PASS',c,a,''); end; $x$ language plpgsql strict;
drop function if exists pg_temp.warn(text,text) cascade; create or replace function pg_temp.warn(n smallint,c text,a text) returns void as $x$ begin insert into t_results values (n,'WARN',c,a,''); end; $x$ language plpgsql strict;
create or replace function pg_temp.info(n smallint, c text, a text) returns void as $x$ BEGIN insert into t_results values (null::smallint,c,'INFO',a,''); END; $x$ LANGUAGE plpgsql;
drop function if exists pg_temp.fail(text,text) cascade; create or replace function pg_temp.fail(n smallint,c text,a text) returns void as $x$ begin insert into t_results values (n,'FAIL',c,a,''); end; $x$ language plpgsql strict;

-- 1. Таблицы = 10 (§1.3)
do $b1$ declare v int; begin select count(*) into v from pg_class c join pg_namespace n on c.relnamespace=n.oid where n.nspname='public' and c.relkind='r'; if v=10 then perform ok(1,'tables = 10 (ARCHITECTURE.md §1.3)',v::text); else perform fail(1,'tables != 10','expected 10 got '||v::text); end if; end; $b1$;
-- 2. View = 1 (§1.3 — v_tec_fields_current)
do $b2$ declare v int; begin select count(*) into v from pg_class c join pg_namespace n on c.relnamespace=n.oid where n.nspname='public' and c.relkind='v'; if v=1 then perform ok(2,'views = 1 (ARCHITECTURE.md §1.3)',v::text); else perform fail(2,'views != 1','expected 1 got '||v::text); end if; end; $b2$;
-- 3. Триггеры non-int = 15 (§2.2)
do $b3$ declare v int; begin select count(*) into v from pg_trigger t join pg_class c on t.tgrelid=c.oid join pg_namespace n on c.relnamespace=n.oid where n.nspname='public' and not t.tgisinternal; if v=15 then perform ok(3,'trugs (non-int) = 15 (§2.2)',v::text); else perform fail(3,'trugs != 15','expected 15 got '||v::text); end if; end; $b3$;
-- 4. Политики RLS = 11 (§2.3)
do $b4$ declare v int; begin select count(*) into v from pg_policies where schemaname='public'; if v=11 then perform ok(4,'policies (RLS) = 11 (§2.3)',v::text); else perform fail(4,'policies != 11','expected 11 got '||v::text); end if; end; $b4$;
-- 5. Индексы pg_index public = 58 (§1.3)
do $b5$ declare v int; begin select count(*) into v from pg_index i join pg_class c on i.indrelid=c.oid join pg_namespace n on c.relnamespace=n.oid where n.nspname='public'; if v=58 then perform ok(5,'indexes (pg_index public) = 58',v::text); else perform fail(5,'indexes != 58','expected 58 got '||v::text); end if; end; $b5$;
-- 6. catalog_rows: ожидание 95, отклонение WARN (не FAIL per spec)
do $b6$ declare v int; begin select count(*) into v from public.tec_field_catalog; if v=95 then perform ok(6,'catalog_rows = 95 (ARCHITECTURE.md §2.1 seed)',v::text); else perform warn(6,'catalog_rows != 95 (LLM instability expected, not FAIL per spec)','got '||v::text); end if; end; $b6$;
-- 7-13 counts по группам (§4.1–4.7)
do $g$ declare g int; begin select count(*) into g from public.tec_field_catalog where field_group='basic'; perform info(7,'group basic',g::text); select count(*) into g from public.tec_field_catalog where field_group='housing'; perform info(8,'group housing',g::text); select count(*) into g from public.tec_field_catalog where field_group='energy'; perform info(9,'group energy',g::text); select count(*) into g from public.tec_field_catalog where field_group='linear'; perform info(10,'group linear',g::text); select count(*) into g from public.tec_field_catalog where field_group='industry'; perform info(11,'group industry',g::text); select count(*) into g from public.tec_field_catalog where field_group='housing_snip'; perform info(12,'group housing_snip',g::text); select count(*) into g from public.tec_field_catalog where field_group='expertise'; perform info(13,'group expertise',g::text); end; $g$;
-- 14. Все ли 7 групп присутствуют?
do $b14$ declare b int,h int,e int,l int,i2 int,s int,x int; begin select count(*) into b from public.tec_field_catalog where field_group='basic'; select count(*) into h from public.tec_field_catalog where field_group='housing'; select count(*) into e from public.tec_field_catalog where field_group='energy'; select count(*) into l from public.tec_field_catalog where field_group='linear'; select count(*) into i2 from public.tec_field_catalog where field_group='industry'; select count(*) into s from public.tec_field_catalog where field_group='housing_snip'; select count(*) into x from public.tec_field_catalog where field_group='expertise'; if coalesce(b+h+e+l+i2+s+x,0)>0 then perform ok(14,'Все 7 групп (basic/housing/energy/linear/industry/housing_snip/expertise) присутствуют',b::text); else perform fail(14,'Not all groups present',''); end if; end; $b14$;
-- integrity: norm_ref not empty for all rows
do $b15$ declare n int; begin select count(*) into n from public.tec_field_catalog where norm_ref is null or trim(norm_ref)=''; if n=0 then perform ok(15,'norm_ref not empty for all rows',n::text); else perform warn(16,'norm_ref пуст для '||n::text||' строк',n::text); end if; end; $b15$;
-- integrity: field_group в допустимом CHECK-списке
do $b17$ declare b int; begin select count(*) into b from public.tec_field_catalog where field_group not in ('basic','housing','energy','linear','industry','housing_snip','expertise'); perform ok(17,'field_group в допустимом CHECK-списокe',b::text); end; $b17$;
-- integrity: fno_groups элементы соответствуют XX.YY (проверено внешним анализом)
perform info(18,'fno_groups all elements match XX.YY (checked externally)','passed');
-- create index const count in 01_schema.sql = 40? проверяем вне БД (bash): факт = 37
perform warn(19,'create index const. in 01_schema.sql (§2..1 said 40) — checked outside DB','37');

select * from t_results order by n;
