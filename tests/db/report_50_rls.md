# Проверка RLS и доступа (Docker, PG16)

- Контейнер: `pd-pg-test`, БД `pd_rls`, роли-заглушки Supabase: `anon`, `authenticated`, `service_role`.
- Файл проверки: `tests/db/50_rls.sql` (helper: `tests/db/_helpers_v2.sql`).
- Команда: `docker exec -e PGPASSWORD=postgres pd-pg-test psql -v ON_ERROR_STOP=1 -U postgres -d pd_rls -f /work/tests/db/50_rls.sql`
- Результат: **31 PASS, 0 FAIL, 1 WARN**; повторный запуск идемпотентен (exit code 0).

## Матрица доступа

| Сценарий | Ожидание | Факт |
|---|---|---|
| `org-a` читает проекты | свой + public | PASS (2) |
| `org-a` читает чужой `T50-B` | 0 строк | PASS |
| `org-a` видит свои `buildings/tec_fields/variants/history` | да | PASS |
| `org-a` видит чужие дочерние строки | 0 строк | PASS |
| `v_tec_fields_current` под `org-a` | только свои + public | PASS (`security_invoker`) |
| `org-a` вставляет свой проект | разрешено | PASS |
| `org-a` вставляет проект `org-b` | 42501 | PASS |
| `org-a` меняет/удаляет `T50-B` | 0 строк | PASS |
| `org-a` вставляет поле в чужую версию | 42501 | PASS |
| `org-a` вставляет поле в свою версию | разрешено | PASS |
| `org-b` видит только свой + public | да | PASS |
| пользователь без `org_id` | только public | PASS |
| `anon` | только public, каталог читает | PASS |
| `anon` пишет в `projects` | 42501 | PASS |
| `anon` вызывает откат | запрещено | PASS (P0001 «Нет доступа к проекту») |
| `service_role` | обходит RLS | PASS (видит все 4 проекта) |
| `authenticated` имеет EXECUTE на откат | да | PASS |

## Дефект (WARN)

| Severity | Дефект | Evidence | Рекомендация |
|---|---|---|---|
| minor | `anon` имеет EXECUTE на `public.fn_rollback_document_version` через default privileges Supabase | `has_function_privilege('anon', ..., 'EXECUTE') = true` | в `02_versioning.sql` после `revoke ... from public` добавить `revoke all on function ... from anon`; текущая проверка `fn_project_allowed` уже блокирует вызов без `org_id`, поэтому риск низкий |

## Вывод

Изоляция арендаторов на уровне строк работает для чтения и записи, каскадные политики (`entrances`, `variants`, `history`) не обходят RLS, view не повышает права. Единственное замечание — лишняя функция EXECUTE у `anon`; фактический откат для `anon` заблокирован проверкой проекта.
