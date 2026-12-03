set enable_seqscan = off;
explain (analyze, buffers)
select * from public.tec_fields
 where field_data @> '{"value":50}'::jsonb;
reset enable_seqscan;
