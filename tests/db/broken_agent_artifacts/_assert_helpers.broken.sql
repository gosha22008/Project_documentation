-- _assert_helpers.sql: shared helpers for catalog/claims tests
create temp table if not exists t_results (
  n      smallint primary key,
  status text check (status in ('PASS','WARN','FAIL','INFO')),
  claim  text not null,
  actual text default '',
  detail text default ''
);

-- Функция для ожидаемой ошибки
create or replace function pg_temp.expect_error(sql text, expected_sqlstate text, name text) returns void as $$
begin
  begin
    execute sql;
    insert into t_results values (nextval('t_results_n_seq'), 'FAIL', name, '', 'No error raised');
  exception when others then
    if sqlstate = expected_sqlstate then
      insert into t_results values (nextval('t_results_n_seq'), 'PASS', name, '', 'Expected error raised: ' || sqlstate);
    else
      insert into t_results values (nextval('t_results_n_seq'), 'FAIL', name, '', 'Unexpected error raised: ' || sqlstate);
    end if;
  end;
end;
$$ language plpgsql;

-- Функция для успешного теста
create or replace function pg_temp.ok(sql text, name text) returns void as $$
begin
  execute sql;
  insert into t_results values (nextval('t_results_n_seq'), 'PASS', name, '', 'Test passed');
exception when others then
  insert into t_results values (nextval('t_results_n_seq'), 'FAIL', name, '', 'Test failed: ' || sqlerrm);
end;
$$ language plpgsql;

-- Функция для предупреждения
create or replace function pg_temp.warn(sql text, name text) returns void as $$
begin
  execute sql;
  insert into t_results values (nextval('t_results_n_seq'), 'WARN', name, '', 'Warning: ' || sqlerrm);
exception when others then
  insert into t_results values (nextval('t_results_n_seq'), 'FAIL', name, '', 'Test failed: ' || sqlerrm);
end;
$$ language plpgsql;

-- Функция для завершения теста
create or replace function pg_temp.finish() returns void as $$
begin
  raise notice 'Test finished';
end;
$$ language plpgsql;

-- Создание последовательности для t_results
create sequence if not exists t_results_n_seq;
