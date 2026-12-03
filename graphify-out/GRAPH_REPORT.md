# Graph Report - Проектаня документация  (2026-12-03)

## Corpus Check
- 133 files · ~200,824 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 10 file(s) not represented in the graph (top: .drawio 5, .xml 4, .bat 1)

## Summary
- 989 nodes · 2111 edges · 55 communities (42 shown, 13 thin omitted)
- Extraction: 99% EXTRACTED · 1% INFERRED · 0% AMBIGUOUS · INFERRED: 11 edges (avg confidence: 0.85)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- test_ui_js.py
- run_load_project_worker
- ocr_etl.py
- dashboard_server.py
- public.fn_documents_target_check
- pdf_etl.py
- excalidraw_extract.py
- rag_build.py
- json
- step1_main.py
- test_pdf_etl.py
- time
- httpx
- self_check.py
- test_page_sections.py
- pg_temp.check
- _parse_sequence
- pipeline.py
- _work_xmls
- vlm_live_demo.py
- pdf_tep_backfill.py
- process_documents.py
- pg_temp.check
- dashboard_server.py
- hnsw_explain_probe.py
- test_xml_etl.py
- test_directory_parse_missing_file_not_fatal
- 05_tep_sections.sql
- process_with_api.py
- smoke.py
- sys
- public.buildings
- public.projects
- tep_extract.py
- typing
- rag_search.py
- test_open_pdf_long_path_fallback
- _work_xmls
- json
- re
- load_schema.py
- _class_relationship
- selector_list_parts
- pipeline.py
- pg_temp.check
- ViewBoxParser
- _rewrite_start_tags
- _parse_declaration_tail
- 90_concurrency.sh

## God Nodes (most connected - your core abstractions)
1. `public.tec_fields` - 36 edges
2. `public.document_versions` - 31 edges
3. `run_load_project_worker()` - 30 edges
4. `pg_temp.expect_any_error()` - 26 edges
5. `public.buildings` - 23 edges
6. `public.documents` - 21 edges
7. `parse_xml_file()` - 20 edges
8. `pg_temp.plan_has()` - 18 edges
9. `public.stages` - 17 edges
10. `public.projects` - 15 edges

## Surprising Connections (you probably didn't know these)
- `pg_temp.id_of()` --reads_from--> `public.projects`  [EXTRACTED]
  tests/db/50_rls.sql → architecture/01_schema.sql
- `test_tep_order_section_then_mandatory()` --indirect_call--> `_tep_sort_key()`  [INFERRED]
  tests/test_dashboard_search.py → ui/dashboard_server.py
- `pg_temp.expect_any_error()` --writes_to--> `public.projects`  [EXTRACTED]
  tests/db/50_rls.sql → architecture/01_schema.sql
- `pg_temp.plan_has()` --writes_to--> `public.projects`  [EXTRACTED]
  tests/db/71_scale.sql → architecture/01_schema.sql
- `pg_temp.plan_has()` --reads_from--> `public.projects`  [EXTRACTED]
  tests/db/80_fixes4.sql → architecture/01_schema.sql

## Import Cycles
- None detected.

## Communities (55 total, 13 thin omitted)

### Community 0 - "test_ui_js.py"
Cohesion: 0.14
Nodes (15): _chrome_exe(), _import_ds(), _import_lp(), _js_source(), _mp_body(), test_dashboard_chrome_smoke(), test_dashboard_js_strings_balanced(), test_file_bytes_guard() (+7 more)

### Community 1 - "run_load_project_worker"
Cohesion: 0.13
Nodes (9): find_project_dir(), main(), merge_ocr_into_chunks(), ocr_text_for_result(), _rel(), run_load_project_worker(), _embp(), mark() (+1 more)

### Community 2 - "ocr_etl.py"
Cohesion: 0.16
Nodes (10): _atomic_write_json(), collect_ocr_targets(), _get_engine(), _is_valid_cache(), main(), pdf_etl_stat(), recognize_png(), render_pdf_page() (+2 more)

### Community 3 - "dashboard_server.py"
Cohesion: 0.11
Nodes (31): idx_entrances_building, idx_history_actor, idx_history_changed, idx_history_field, idx_history_version, idx_tec_fields_building, idx_tec_fields_code, idx_tec_fields_data_gin (+23 more)

### Community 4 - "public.fn_documents_target_check"
Cohesion: 0.20
Nodes (7): public.fn_document_versions_target_check(), public.fn_documents_target_check(), public.fn_tec_fields_target_check(), public.fn_variants_source_version_check(), trg_document_versions_target_check, trg_documents_target_check, trg_tec_fields_target_check

### Community 5 - "pdf_etl.py"
Cohesion: 0.08
Nodes (23): _cli_extract_single(), _crash_name(), _docling_available(), _extract_in_subprocess(), _extract_page_tables(), _extract_pdf(), _idempotency_key(), load_pdf_result() (+15 more)

### Community 6 - "excalidraw_extract.py"
Cohesion: 0.14
Nodes (22): _build_tec(), _extract_teis(), _find_document_lists(), _local(), map_tei_to_field(), _norm_name(), parse_all_xml_in_directory(), parse_xml_file() (+14 more)

### Community 7 - "rag_build.py"
Cohesion: 0.16
Nodes (8): embed_all(), _finish(), work(), _embed_once(), main(), _project_from_path(), update_sections(), xml_to_chunks()

### Community 8 - "json"
Cohesion: 0.07
Nodes (3): _pdf(), test_directory_parse_and_cache(), test_small_images_not_saved()

### Community 9 - "step1_main.py"
Cohesion: 0.06
Nodes (14): validate_fno_groups(), parse_pdf(), extract_signature_info(), parse_all_xml_in_directory(), parse_xml_file(), _analyze_section(), _detect_section_info(), save_inventory() (+6 more)

### Community 10 - "test_pdf_etl.py"
Cohesion: 0.15
Nodes (14): idx_buildings_attributes_gin, idx_buildings_parent, idx_buildings_project, idx_buildings_stage, idx_buildings_stilobate, idx_stages_project, idx_stages_stilobate, public.buildings (+6 more)

### Community 11 - "time"
Cohesion: 0.13
Nodes (11): ev(), _f(), H, w(), load_gt(), match_gt(), render_page(), run_classic() (+3 more)

### Community 12 - "httpx"
Cohesion: 0.15
Nodes (10): _atomic_write_json(), collect_candidate_images(), describe_image_vlm(), describe_images_vlm(), detect_repetition_loop(), _encode_image_for_vlm(), _is_valid_cache(), main() (+2 more)

### Community 13 - "self_check.py"
Cohesion: 0.10
Nodes (19): idx_documents_attributes_gin, idx_documents_building, idx_documents_project, idx_documents_stage, idx_documents_type, idx_versions_approved, idx_versions_document, idx_versions_metadata_gin (+11 more)

### Community 14 - "test_page_sections.py"
Cohesion: 0.13
Nodes (17): buf_flush(), _chunk_section(), _page_sections(), pdf_pages_to_chunks(), classify_page(), _code_from_path(), _code_from_text(), _norm() (+9 more)

### Community 16 - "_parse_sequence"
Cohesion: 0.15
Nodes (14): idx_variants_field, idx_variants_value_gin, public.fn_variant_select_single(), public.tec_field_variants, trg_variant_apply_selected, trg_variant_select_single, uq_variant_selected, public.fn_tec_fields_project_check() (+6 more)

### Community 17 - "pipeline.py"
Cohesion: 0.10
Nodes (5): pg_temp.expect_any_error(), pg_temp.plan_has(), pg_temp.fail(), pg_temp.info(), pg_temp.ok()

### Community 18 - "_work_xmls"
Cohesion: 0.15
Nodes (9): _all_xmls(), _sig_xmls(), test_all_work_xml_parse(), test_conclusion_has_tec_and_fno(), test_design_assignment_object_and_requirements(), test_explanatory_note_has_norms_and_land(), test_signature_not_double_in_work_set(), test_signature_wrap_unwraps_inner_document() (+1 more)

### Community 19 - "vlm_live_demo.py"
Cohesion: 0.33
Nodes (3): build_payload(), main(), mime()

### Community 20 - "pdf_tep_backfill.py"
Cohesion: 0.27
Nodes (4): attach_bbox(), main(), _page_texts(), _bbox_on_page()

### Community 22 - "pg_temp.check"
Cohesion: 0.31
Nodes (7): build(), esc(), esc_attr(), main(), node_height(), render_table(), validate()

### Community 23 - "dashboard_server.py"
Cohesion: 0.05
Nodes (43): test_cad_digits_compare(), test_extract_cadastrals_colon_form(), test_extract_cadastrals_known_forms(), test_placeholder_unit_not_shown(), test_tep_order_section_then_mandatory(), test_xml_snippet_falls_back_to_value(), test_xml_snippet_float_value_matches_int(), _all_tep_rows() (+35 more)

### Community 24 - "hnsw_explain_probe.py"
Cohesion: 0.43
Nodes (3): clean(), fmt(), main()

### Community 25 - "test_xml_etl.py"
Cohesion: 0.18
Nodes (9): _t(), test_catalog_exact(), test_garbage_name_go_to_other(), test_invalid_xml(), test_mapping_rules(), test_real_xml_tec_codes_in_catalog(), test_subindicators_go_to_other(), test_to_number() (+1 more)

### Community 27 - "05_tep_sections.sql"
Cohesion: 0.29
Nodes (5): idx_catalog_status, idx_rag_chunks_section, idx_tec_fields_section, idx_rag_chunks_section, idx_rag_chunks_section_status

### Community 28 - "process_with_api.py"
Cohesion: 0.33
Nodes (4): classify_xml_content(), get_available_models(), get_embedding(), process_project_docs()

### Community 30 - "sys"
Cohesion: 0.16
Nodes (9): cosine(), main(), _clean(), embed(), main(), call_llm(), get_embedding(), call_llm() (+1 more)

### Community 31 - "public.buildings"
Cohesion: 0.22
Nodes (5): build(), edge_style(), Page, table_style(), validate()

### Community 32 - "public.projects"
Cohesion: 0.40
Nodes (5): idx_projects_attributes_gin, idx_projects_location_gin, idx_projects_owner, public.fn_project_allowed(), public.projects

### Community 33 - "tep_extract.py"
Cohesion: 0.05
Nodes (48): main(), parse_all_tables(), parse_table(), split_declarations(), view_columns(), infer_group(), main(), _best() (+40 more)

### Community 34 - "typing"
Cohesion: 0.15
Nodes (4): _embed_texts(), upsert_to_pgvector(), load_merge_result(), save_merge_result()

### Community 35 - "rag_search.py"
Cohesion: 0.18
Nodes (10): _canon_unit(), _embed_query(), main(), match_field_codes(), _norm(), _oks_kind(), rrf_fuse(), search() (+2 more)

### Community 41 - "_work_xmls"
Cohesion: 0.18
Nodes (4): public.fn_tec_fields_defaults(), public.tec_field_catalog, public.v_tec_fields_current, pg_temp.plan_has()

### Community 42 - "json"
Cohesion: 0.18
Nodes (5): open_(), run(), run(), call(), save()

### Community 48 - "re"
Cohesion: 0.15
Nodes (16): chunks_from_pdf_result(), extract_teps_from_text(), _num(), _page_text(), _pages(), _sheet_from_text(), tep_chunk(), _unit() (+8 more)

### Community 49 - "load_schema.py"
Cohesion: 0.14
Nodes (19): _bbox(), _conf(), _doc_type(), main(), _method(), _project_code(), _project_name(), _rel_doc() (+11 more)

### Community 51 - "selector_list_parts"
Cohesion: 0.22
Nodes (5): test_crash_pdf_native_crash_isolated(), test_crash_pdf_notables_retry_succeeds(), test_crash_pdf_via_directory_runner(), test_missing_file_raises(), test_missing_file()

### Community 52 - "pipeline.py"
Cohesion: 0.06
Nodes (21): chunk_document(), _chunk_image_description(), _chunk_markdown_by_headings(), _chunk_xml_attributes(), _estimate_tokens(), save_chunks(), embed_chunks(), get_embedding_dimension() (+13 more)

### Community 54 - "pg_temp.check"
Cohesion: 0.33
Nodes (5): pg_temp.expect_error(), pg_temp.finish(), pg_temp.ok(), pg_temp.warn(), t_results

### Community 62 - "ViewBoxParser"
Cohesion: 0.33
Nodes (4): pg_temp.ok(), t_results, trg_document_version_supersede, trg_document_version_supersede

### Community 63 - "_rewrite_start_tags"
Cohesion: 0.60
Nodes (5): pg_temp.fail(), pg_temp.info(), pg_temp.ok(), pg_temp.warn(), t_results

### Community 64 - "_parse_declaration_tail"
Cohesion: 0.53
Nodes (4): pg_temp.expect_error(), pg_temp.ok(), pg_temp.warn(), t_results

## Knowledge Gaps
- **1 isolated node(s):** `PGPASSWORD`
  These have ≤1 connection - possible missing edges. (Counts symbols only; 332 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **13 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `run_load_project_worker()` connect `run_load_project_worker` to `tep_extract.py`, `ocr_etl.py`, `pdf_etl.py`, `rag_build.py`, `json`, `time`, `httpx`, `test_page_sections.py`, `re`, `dashboard_server.py`?**
  _High betweenness centrality (0.022) - this node is a cross-community bridge._
- **What connects `PGPASSWORD` to the rest of the system?**
  _1 weakly-connected nodes found - possible missing edges._
- **Should `test_ui_js.py` be split into smaller, more focused modules?**
  _Cohesion score 0.14 - nodes in this community are weakly interconnected._
- **Why does `parse_xml_file()` connect `excalidraw_extract.py` to `pipeline.py`, `rag_build.py`?**
  _High betweenness centrality (0.012) - this node is a cross-community bridge._
- **Should `run_load_project_worker` be split into smaller, more focused modules?**
  _Cohesion score 0.12554112554112554 - nodes in this community are weakly interconnected._
- **Should `dashboard_server.py` be split into smaller, more focused modules?**
  _Cohesion score 0.1140819964349376 - nodes in this community are weakly interconnected._
- **Should `pdf_etl.py` be split into smaller, more focused modules?**
  _Cohesion score 0.07624113475177305 - nodes in this community are weakly interconnected._