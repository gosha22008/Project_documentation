drop table if exists t_results;
create temporary table t_results (
  n      bigserial primary key,
  name   text not null,
  status text not null check (status in ('PASS','FAIL','WARN')),
  detail text
);

create or replace function pg_temp.ok(p_cond boolean, p_name text, p_detail text default null)
returns void
language plpgsql
as $$
begin
  insert into t_results(name, status, detail)
  values (p_name, case when p_cond is true then 'PASS' else 'FAIL' end, p_detail);
end;
$$;

create or replace function pg_temp.warn(p_cond boolean, p_name text, p_detail text)
returns void
language plpgsql
as $$
begin
  if p_cond is not true then
    insert into t_results(name, status, detail) values (p_name, 'WARN', p_detail);
  end if;
end;
$$;

create or replace function pg_temp.expect_error(p_sql text, p_state text, p_name text)
returns void
language plpgsql
as $$
begin
  begin
    execute p_sql;
  exception when others then
    if sqlstate = p_state then
      insert into t_results(name, status, detail) values (p_name, 'PASS', sqlerrm);
    else
      insert into t_results(name, status, detail)
      values (p_name, 'FAIL', 'unexpected sqlstate ' || sqlstate || ': ' || sqlerrm);
    end if;
    return;
  end;
  insert into t_results(name, status, detail) values (p_name, 'FAIL', 'no error raised');
end;
$$;

create or replace function pg_temp.finish()
returns void
language plpgsql
as $$
declare
  v_pass int;
  v_fail int;
  v_warn int;
  v_msg  text;
begin
  select count(*) filter (where status = 'PASS'),
         count(*) filter (where status = 'FAIL'),
         count(*) filter (where status = 'WARN')
    into v_pass, v_fail, v_warn
    from t_results;

  raise notice 'RESULT: pass=%, fail=%, warn=%', v_pass, v_fail, v_warn;

  if v_fail > 0 then
    select string_agg(name || ': ' || coalesce(detail, ''), E'\n' order by n)
      into v_msg
      from t_results where status = 'FAIL';
    raise exception 'TEST FAILURES:%', E'\n' || v_msg;
  end if;
end;
$$;
