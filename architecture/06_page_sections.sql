-- 06_page_sections.sql — классификация страниц документа по разделам ПД.
-- Идемпотентно; применяется после 01_schema.sql / 05_tep_sections.sql.

-- section_code уже добавлен в 05_tep_sections.sql; здесь — статус и детализация.
alter table public.rag_chunks add column if not exists section_status text;
alter table public.rag_chunks add column if not exists section_source text;
alter table public.rag_chunks add column if not exists page_sections jsonb;

comment on column public.rag_chunks.section_code is
  'Раздел ПД: 1..12, 10.1; NULL — не определён или смешанный чанк';
comment on column public.rag_chunks.section_status is
  'classified | partial | mixed | unclassified';
comment on column public.rag_chunks.section_source is
  'document (путь/имя файла) | page (заголовок страницы) | none';
comment on column public.rag_chunks.page_sections is
  'Постраничная разметка: {"<page>": {section_code, section_label, section_status, section_source}}';

create index if not exists idx_rag_chunks_section        on public.rag_chunks(section_code);
create index if not exists idx_rag_chunks_section_status on public.rag_chunks(section_status);
