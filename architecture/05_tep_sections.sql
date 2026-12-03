-- 05_tep_sections.sql — расширение под полный каталог ТЭП и группировку по разделам ПД.
-- Идемпотентно; применяется после 01_schema.sql / 02_versioning.sql.

-- 1. Каталог: разрешаем пользовательские (нераспознанные) коды.
alter table public.tec_field_catalog
  drop constraint if exists tec_field_catalog_field_group_check;
alter table public.tec_field_catalog
  add constraint tec_field_catalog_field_group_check
  check (field_group in ('basic','housing','energy','linear','industry','housing_snip','expertise','custom'));

-- 2. Метаданные каталога: обязательность и применимость.
alter table public.tec_field_catalog add column if not exists status text not null default 'Р';
alter table public.tec_field_catalog drop constraint if exists tec_field_catalog_status_check;
alter table public.tec_field_catalog add constraint tec_field_catalog_status_check
  check (status in ('О','У','Р','С'));
alter table public.tec_field_catalog add column if not exists oks_types text[] not null default '{}';
alter table public.tec_field_catalog add column if not exists pd_sections text[] not null default '{}';

-- 3. ТЭП: раздел ПД и исходное название (для неизвестных кодов).
alter table public.tec_fields add column if not exists section_code text;
alter table public.tec_fields add column if not exists raw_name text;

-- 4. RAG-чанки: раздел для группировки в стенде.
alter table public.rag_chunks add column if not exists section_code text;

create index if not exists idx_rag_chunks_section  on public.rag_chunks(section_code);
create index if not exists idx_tec_fields_section on public.tec_fields(section_code);
create index if not exists idx_catalog_status      on public.tec_field_catalog(status);

-- 5. Новые методы извлечения: текстовый слой/таблицы и Docling.
alter table public.tec_fields drop constraint if exists tec_fields_extraction_method_check;
alter table public.tec_fields add constraint tec_fields_extraction_method_check
  check (extraction_method in ('llm','manual','ocr','xml_parser','vlm','import','pdf_text','docling'));
