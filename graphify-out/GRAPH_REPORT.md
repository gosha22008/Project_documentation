# Graph Report - Проектаня документация  (2026-12-03)

## Corpus Check
- 135 files · ~202,546 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 12 file(s) not represented in the graph (top: .drawio 7, .xml 4, .bat 1)

## Summary
- 997 nodes · 2121 edges · 55 communities (41 shown, 14 thin omitted)
- Extraction: 99% EXTRACTED · 1% INFERRED · 0% AMBIGUOUS · INFERRED: 11 edges (avg confidence: 0.85)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- test_ui_js.py
- rag_build.py
- test_dashboard_search.py
- dashboard_server.py
- chunking.py
- pdf_etl.py
- excalidraw_extract.py
- .do_GET
- json
- os
- test_pdf_etl.py
- time
- httpx
- self_check.py
- process_documents.py
- _parse_sequence
- pipeline.py
- _work_xmls
- vlm_live_demo.py
- _fmt_value
- pathlib
- pg_temp.check
- dashboard_server.py
- storage_audit.py
- test_xml_etl.py
- test_directory_parse_missing_file_not_fatal
- 05_tep_sections.sql
- resolve_project
- time
- sys
- public.buildings
- bge_m3_live_demo.py
- tep_extract.py
- embedding.py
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

## Communities (55 total, 14 thin omitted)

### Community 0 - "test_ui_js.py"
Cohesion: 0.14
Nodes (15): _chrome_exe(), _import_ds(), _import_lp(), _js_source(), _mp_body(), test_dashboard_chrome_smoke(), test_dashboard_js_strings_balanced(), test_file_bytes_guard() (+7 more)

### Community 1 - "rag_build.py"
Cohesion: 0.06
Nodes (34): find_project_dir(), main(), merge_ocr_into_chunks(), ocr_text_for_result(), _rel(), run_load_project_worker(), _embp(), mark() (+26 more)

### Community 2 - "test_dashboard_search.py"
Cohesion: 0.14
Nodes (11): test_cad_digits_compare(), test_extract_cadastrals_colon_form(), test_extract_cadastrals_known_forms(), test_tep_order_section_then_mandatory(), test_xml_snippet_falls_back_to_value(), test_xml_snippet_float_value_matches_int(), _cad_digits(), _extract_cadastrals() (+3 more)

### Community 3 - "dashboard_server.py"
Cohesion: 0.10
Nodes (36): idx_entrances_building, idx_history_actor, idx_history_changed, idx_history_field, idx_history_version, idx_projects_attributes_gin, idx_projects_location_gin, idx_projects_owner (+28 more)

### Community 4 - "chunking.py"
Cohesion: 0.15
Nodes (9): chunk_document(), _chunk_image_description(), _chunk_markdown_by_headings(), _chunk_xml_attributes(), _estimate_tokens(), save_chunks(), _clean(), embed() (+1 more)

### Community 5 - "pdf_etl.py"
Cohesion: 0.06
Nodes (28): _atomic_write_json(), collect_ocr_targets(), _get_engine(), _is_valid_cache(), main(), pdf_etl_stat(), recognize_png(), render_pdf_page() (+20 more)

### Community 6 - "excalidraw_extract.py"
Cohesion: 0.14
Nodes (22): _build_tec(), _extract_teis(), _find_document_lists(), _local(), map_tei_to_field(), _norm_name(), parse_all_xml_in_directory(), parse_xml_file() (+14 more)

### Community 7 - ".do_GET"
Cohesion: 0.21
Nodes (5): _default_vlm_model(), _file_bytes(), Handler, _parse_multipart(), _upload_running()

### Community 8 - "json"
Cohesion: 0.07
Nodes (3): _pdf(), test_directory_parse_and_cache(), test_small_images_not_saved()

### Community 9 - "os"
Cohesion: 0.07
Nodes (16): classify_document_from_filename(), classify_project_structure(), classify_section_from_name(), validate_fno_groups(), parse_pdf(), extract_signature_info(), parse_all_xml_in_directory(), parse_xml_file() (+8 more)

### Community 10 - "test_pdf_etl.py"
Cohesion: 0.11
Nodes (21): idx_buildings_attributes_gin, idx_buildings_parent, idx_buildings_project, idx_buildings_stage, idx_buildings_stilobate, idx_stages_project, idx_stages_stilobate, public.buildings (+13 more)

### Community 11 - "time"
Cohesion: 0.13
Nodes (11): ev(), _f(), H, w(), load_gt(), match_gt(), render_page(), run_classic() (+3 more)

### Community 12 - "httpx"
Cohesion: 0.14
Nodes (10): _atomic_write_json(), collect_candidate_images(), describe_image_vlm(), describe_images_vlm(), detect_repetition_loop(), _encode_image_for_vlm(), _is_valid_cache(), main() (+2 more)

### Community 13 - "self_check.py"
Cohesion: 0.09
Nodes (20): idx_documents_attributes_gin, idx_documents_building, idx_documents_project, idx_documents_stage, idx_documents_type, idx_versions_approved, idx_versions_document, idx_versions_metadata_gin (+12 more)

### Community 16 - "_parse_sequence"
Cohesion: 0.09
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

### Community 20 - "_fmt_value"
Cohesion: 0.47
Nodes (4): test_placeholder_unit_not_shown(), _fmt_value(), _item_str(), _unit()

### Community 22 - "pg_temp.check"
Cohesion: 0.31
Nodes (7): build(), esc(), esc_attr(), main(), node_height(), render_table(), validate()

### Community 23 - "dashboard_server.py"
Cohesion: 0.14
Nodes (15): _all_tep_rows(), api_catalog(), api_rag_corpus(), api_search(), api_status(), api_tep(), _canon_unit(), _connect() (+7 more)

### Community 24 - "storage_audit.py"
Cohesion: 0.39
Nodes (4): _count(), _lp_exists(), main(), _size()

### Community 25 - "test_xml_etl.py"
Cohesion: 0.18
Nodes (9): _t(), test_catalog_exact(), test_garbage_name_go_to_other(), test_invalid_xml(), test_mapping_rules(), test_real_xml_tec_codes_in_catalog(), test_subindicators_go_to_other(), test_to_number() (+1 more)

### Community 27 - "05_tep_sections.sql"
Cohesion: 0.29
Nodes (5): idx_catalog_status, idx_rag_chunks_section, idx_tec_fields_section, idx_rag_chunks_section, idx_rag_chunks_section_status

### Community 28 - "resolve_project"
Cohesion: 0.47
Nodes (4): _norm_rus(), resolve_project(), score(), _stem()

### Community 29 - "time"
Cohesion: 0.21
Nodes (5): run_one(), _new_upload_status(), _sanitize_folder_name(), _upload_start(), _upload_worker()

### Community 30 - "sys"
Cohesion: 0.18
Nodes (8): call_llm(), get_embedding(), call_llm(), get_embedding(), classify_xml_content(), get_available_models(), get_embedding(), process_project_docs()

### Community 31 - "public.buildings"
Cohesion: 0.22
Nodes (5): build(), edge_style(), Page, table_style(), validate()

### Community 33 - "tep_extract.py"
Cohesion: 0.05
Nodes (48): main(), parse_all_tables(), parse_table(), split_declarations(), view_columns(), infer_group(), main(), _best() (+40 more)

### Community 34 - "embedding.py"
Cohesion: 0.18
Nodes (6): embed_chunks(), _embed_texts(), get_embedding_dimension(), save_to_qdrant(), upsert_to_pgvector(), _step6_embedding()

### Community 35 - "rag_search.py"
Cohesion: 0.13
Nodes (13): clean(), fmt(), main(), _canon_unit(), _embed_query(), main(), match_field_codes(), _norm() (+5 more)

### Community 41 - "_work_xmls"
Cohesion: 0.18
Nodes (4): public.fn_tec_fields_defaults(), public.tec_field_catalog, public.v_tec_fields_current, pg_temp.plan_has()

### Community 42 - "json"
Cohesion: 0.14
Nodes (6): load_inventory(), open_(), run(), run(), call(), save()

### Community 48 - "re"
Cohesion: 0.10
Nodes (21): attach_bbox(), main(), _page_texts(), _bbox_on_page(), chunks_from_pdf_result(), extract_teps_from_text(), _num(), open_pdf_for_anchors() (+13 more)

### Community 49 - "load_schema.py"
Cohesion: 0.14
Nodes (19): _bbox(), _conf(), _doc_type(), main(), _method(), _project_code(), _project_name(), _rel_doc() (+11 more)

### Community 51 - "selector_list_parts"
Cohesion: 0.22
Nodes (5): test_crash_pdf_native_crash_isolated(), test_crash_pdf_notables_retry_succeeds(), test_crash_pdf_via_directory_runner(), test_missing_file_raises(), test_missing_file()

### Community 52 - "pipeline.py"
Cohesion: 0.13
Nodes (8): merge_document_content(), run(), _step0_scan(), _step1_xml_parse(), _step2_pdf_parse(), _step3_vlm_process(), _step4_merge(), _step5_chunking()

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
  These have ≤1 connection - possible missing edges. (Counts symbols only; 337 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **14 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `run_load_project_worker()` connect `rag_build.py` to `tep_extract.py`, `pdf_etl.py`, `json`, `httpx`, `re`, `time`?**
  _High betweenness centrality (0.022) - this node is a cross-community bridge._
- **What connects `PGPASSWORD` to the rest of the system?**
  _1 weakly-connected nodes found - possible missing edges._
- **Should `test_ui_js.py` be split into smaller, more focused modules?**
  _Cohesion score 0.14 - nodes in this community are weakly interconnected._
- **Why does `parse_xml_file()` connect `excalidraw_extract.py` to `rag_build.py`, `pipeline.py`?**
  _High betweenness centrality (0.012) - this node is a cross-community bridge._
- **Should `rag_build.py` be split into smaller, more focused modules?**
  _Cohesion score 0.05683563748079877 - nodes in this community are weakly interconnected._
- **Should `test_dashboard_search.py` be split into smaller, more focused modules?**
  _Cohesion score 0.14035087719298245 - nodes in this community are weakly interconnected._
- **Should `dashboard_server.py` be split into smaller, more focused modules?**
  _Cohesion score 0.10121457489878542 - nodes in this community are weakly interconnected._