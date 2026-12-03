# -*- coding: utf-8 -*-
"""tests/test_pdf_etl.py — проверка pdf_etl.py на реальных PDF из Documents/.

Послойный уровень 1 (единичный, без БД):
  * текстовый слой: markdown постранично, маркеры `## Страница N` (режет чанкер);
  * таблицы: find_tables -> rows + markdown (реальные ПЗ/ГПЗУ);
  * изображения: dедup по xref, фильтр min_side >= 1000 px, сохранение на диск;
  * длинный путь Windows > 260 символов (в Documents/ есть 279) — \\?\\-fallback;
  * скан без текстового слоя — помечается, не падает;
  * idempotency key + кэш (повторный прогон = переиспользование результата);
  * форма результата (контракт merge/pipeline).

Запуск: .venv/Scripts/python -m pytest tests/test_pdf_etl.py -v
"""
import importlib.util
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# ------------------------------------------------------------------
# Ресолв проекта (папка с кириллическим именем) динамически
# ------------------------------------------------------------------

def _find_project():
    env = os.environ.get("PD_PROJECT_ROOT")
    if env and os.path.isdir(env):
        return Path(env)
    here = Path(__file__).resolve().parent.parent
    if (here / "architecture" / "04_fixes.sql").exists():
        return here
    raise RuntimeError("не удалось найти корень проекта (architecture/04_fixes.sql)")


PROJECT_ROOT = _find_project()
sys.path.insert(0, str(PROJECT_ROOT))
ETL_DIR = PROJECT_ROOT / "etl"
DOCS_DIR = PROJECT_ROOT / "Documents"

_spec = importlib.util.spec_from_file_location("pd_pdf_etl", str(ETL_DIR / "pdf_etl.py"))
petl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(petl)


def _pdf(rel):
    """Реальный PDF по пути относительно Documents/."""
    return DOCS_DIR / rel


SMALL_TEXT_PDF = _pdf(
    "РНС_HH8851-10-0001-000_HH8851-10-0001-001_ЗЭ_77-2-1-2-039051-2026_ПД_2026-11-17"
    "/Нераспознанные документы по заявлению РНС"
    "/Решение_Положительное_11082026_1829(01-26-0047944).pdf"
)
TABLE_PDF = _pdf(
    "РНС_HH8851-10-0001-000_HH8851-10-0001-001_ЗЭ_77-2-1-2-039051-2026_ПД_2026-11-17"
    "/Нераспознанные документы по заявлению РНС"
    "/02_ГПЗУ_РФ-77-4-52-3-76-2026-05750-0.pdf"
)
MANY_PAGES_PDF = _pdf(
    "РНС_HH8851-10-0001-000_HH8851-10-0001-001_ЗЭ_77-2-1-2-039051-2026_ПД_2026-11-17"
    "/Нераспознанные документы по заявлению РНС"
    "/Обращение_11082026_1828(01-26-0047944).pdf"
)
SCAN_PDF = _pdf(
    "РНС_IH4970-13-0001-000_IH4970-13-0001-001_ЗЭ_77-2-1-3-031410-2026_ПД_2026-11-17"
    "/Нераспознанные документы по заявлению РНС"
    "/23 Мосводоканал 2002195.pdf"
)
# Путь 279 символов > MAX_PATH (260): обычный open()/fitz.open() падают.
LONG_PATH_PDF = _pdf(
    "РНС_IH4970-13-0001-000_IH4970-13-0001-001_ЗЭ_77-2-1-3-031410-2026_ПД_2026-11-17"
    "/Приказ или иной документ, утверждающий проектную документацию со стороны застройщика"
    "/Приказ об утверждении проектной документации стр.7.pdf"
)

EXPECTED = {
    "small_text": {"pages": 1, "has_text": True},
    "table": {"pages": 18, "has_text": True},
    "many_pages": {"pages": 16, "has_text": True},
    "scan": {"pages": 9, "has_text": False},
    "long_path": {"pages": 1, "has_text": False},
}


def test_fixtures_exist():
    for p in (SMALL_TEXT_PDF, TABLE_PDF, MANY_PAGES_PDF, SCAN_PDF, LONG_PATH_PDF):
        assert petl._pdf_exists(p), f"нет fixture PDF: {p.name}"
    assert len(str(LONG_PATH_PDF)) > 260, "fixture должен быть длинным (> MAX_PATH)"


# ------------------------------------------------------------------
# 1. Утилиты длинного пути (чистая логика)
# ------------------------------------------------------------------

def test_long_path_prefix_short_path_none():
    assert petl._long_path_prefix("C:\\short.pdf") is None


def test_long_path_prefix_long_path_prefixed():
    long = "C:\\Users\\x" + "y" * 300
    lp = petl._long_path_prefix(long)
    assert lp is not None
    assert lp.startswith("\\\\?\\")
    assert lp.endswith(long)


def test_long_path_prefix_already_prefixed_not_double():
    lp = "\\\\?\\" + "C:\\Users\\x" + "y" * 300
    assert petl._long_path_prefix(lp) is None


def test_pdf_exists_long_path():
    assert not petl._pdf_exists(SMALL_TEXT_PDF.parent / "no_such_file_xyz.pdf")
    assert petl._pdf_exists(LONG_PATH_PDF)


def test_open_pdf_long_path_fallback():
    """_open_pdf обязан открыть 279-символьный путь (прямой fz.open падает)."""
    doc = petl._open_pdf(LONG_PATH_PDF)
    try:
        assert doc.page_count == 1
    finally:
        doc.close()


# ------------------------------------------------------------------
# 2. Форма результата (контракт merge.py / pipeline.py)
# ------------------------------------------------------------------

def test_result_shape():
    r = petl.parse_pdf_file(str(SMALL_TEXT_PDF))
    for key in ("source_file", "idempotency_key", "page_count", "has_text_layer",
                "pages_with_text", "textless_pages", "markdown", "tables",
                "images", "saved_images", "pages", "processing_mode",
                "engine", "status", "errors"):
        assert key in r, f"в результате нет ключа {key}"
    assert r["status"] == "success"
    assert r["engine"] == petl.ENGINE_PYMUPDF
    assert r["errors"] == []
    assert r["page_count"] == EXPECTED["small_text"]["pages"]


def test_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        petl.parse_pdf_file(str(SMALL_TEXT_PDF.parent / "definitely_missing_12345.pdf"))


# ------------------------------------------------------------------
# 3. Текстовый слой + markdown
# ------------------------------------------------------------------

def test_small_text_pdf():
    r = petl.parse_pdf_file(str(SMALL_TEXT_PDF))
    assert r["has_text_layer"] is True
    assert r["pages_with_text"] == 1
    assert "## Страница 1" in r["markdown"]
    assert "Решение № 01-26-0047944" in r["markdown"]


def test_markdown_page_markers_multi_page():
    r = petl.parse_pdf_file(str(MANY_PAGES_PDF))
    n = EXPECTED["many_pages"]["pages"]
    assert r["page_count"] == n
    for page_no in range(1, n + 1):
        assert f"## Страница {page_no}" in r["markdown"], f"нет маркера '## Страница {page_no}'"
    # чанкер режет по H2: количество H2-маркеров == число страниц
    assert r["markdown"].count("## Страница ") == n


def test_pages_meta_consistency():
    r = petl.parse_pdf_file(str(TABLE_PDF))
    assert len(r["pages"]) == r["page_count"]
    for p in r["pages"]:
        assert set(p) >= {"page", "chars", "tables", "images", "textless"}
        assert isinstance(p["chars"], int) and p["chars"] >= 0
    assert r["pages_with_text"] + r["textless_pages"] == r["page_count"]


# ------------------------------------------------------------------
# 4. Таблицы
# ------------------------------------------------------------------

def test_table_extraction_on_gpzu():
    r = petl.parse_pdf_file(str(TABLE_PDF))
    assert r["tables"], "ГПЗУ обязано содержать таблицы (на стр. 1 есть координаты)"
    t1 = [t for t in r["tables"] if t["page"] == 1]
    assert t1, "нет таблиц на первой странице ГПЗУ"
    rows = t1[0]["rows"]
    assert rows, "таблица без строк"
    assert t1[0]["col_count"] >= 2
    flat = " ".join(rows[0])
    assert "Обозначение" in flat or "координат" in flat.lower(), f"row0={rows[0]!r}"
    md = t1[0]["markdown"]
    assert md and "|" in md, "to_markdown не сгенерировал таблицу"
    # markdown таблицы инлайнится в markdown страницы
    assert "|---|" in r["markdown"] or "--|" in r["markdown"]


def test_table_cells_are_strings():
    r = petl.parse_pdf_file(str(TABLE_PDF))
    for t in r["tables"][:3]:
        for row in t["rows"]:
            for cell in row:
                assert isinstance(cell, str)


# ------------------------------------------------------------------
# 5. Изображения: dедup, фильтр, сохранение
# ------------------------------------------------------------------

def test_images_no_xref_duplicates():
    r = petl.parse_pdf_file(str(SCAN_PDF))
    xrefs = [i["xref"] for i in r["images"]]
    assert len(xrefs) == len(set(xrefs)), "xref дублируется — дедup сломан"


def test_saved_images_are_vlm_candidates_and_on_disk():
    r = petl.parse_pdf_file(str(LONG_PATH_PDF))
    saved = [i for i in r["images"] if i.get("saved")]
    assert saved, "в скане приказа должно быть >= 1 сохр. изображения"
    for img in saved:
        assert min(img["width"], img["height"]) >= 1000, \
            f"сохранили мелкую картинку {img['width']}x{img['height']}"
        p = Path(img["path"])
        assert p.exists() and p.stat().st_size > 0, f"файл не сохранён: {img['path']}"


def test_image_dims_are_positive_ints():
    r = petl.parse_pdf_file(str(SCAN_PDF))
    assert r["images"], "у скана Мосводоканала должны быть изображения"
    for img in r["images"]:
        assert isinstance(img["width"], int) and img["width"] > 0
        assert isinstance(img["height"], int) and img["height"] > 0
        assert img["page"] >= 1


def test_small_images_not_saved(tmp_path):
    """Логотипы/штампы (min_side < 1000) не пишутся на диск."""
    r = petl.parse_pdf_file(str(SMALL_TEXT_PDF))
    for img in r["images"]:
        if min(img["width"], img["height"]) < 1000:
            assert img["saved"] is False
            assert img["path"] is None


# ------------------------------------------------------------------
# 6. Скан без текстового слоя
# ------------------------------------------------------------------

def test_scanned_pdf_flagged():
    r = petl.parse_pdf_file(str(SCAN_PDF))
    assert r["status"] == "success"
    assert r["page_count"] == EXPECTED["scan"]["pages"]
    assert r["has_text_layer"] is False
    assert r["textless_pages"] == EXPECTED["scan"]["pages"]
    # страницы-сканы помечены в pages[]
    assert all(p["textless"] for p in r["pages"])


# ------------------------------------------------------------------
# 7. Длинный путь (279 символов)
# ------------------------------------------------------------------

def test_long_path_pdf_parses():
    r = petl.parse_pdf_file(str(LONG_PATH_PDF))
    assert r["status"] == "success", f"errors={r['errors']}"
    assert r["page_count"] == 1
    assert r["has_text_layer"] is False
    assert r["saved_images"] >= 1


def test_long_path_stat_and_exists():
    st = petl._pdf_stat(LONG_PATH_PDF)
    assert st.st_size > 0


# ------------------------------------------------------------------
# 8. Idempotency + кэш
# ------------------------------------------------------------------

def test_idempotency_key_stable():
    r1 = petl.parse_pdf_file(str(SMALL_TEXT_PDF))
    r2 = petl.parse_pdf_file(str(SMALL_TEXT_PDF))
    assert r1["idempotency_key"] == r2["idempotency_key"]
    assert len(r1["idempotency_key"]) == 12


def test_result_roundtrip_save_load(tmp_path):
    r = petl.parse_pdf_file(str(SMALL_TEXT_PDF), output_dir=str(tmp_path))
    loaded = petl.load_pdf_result(r["idempotency_key"], output_dir=str(tmp_path))
    assert loaded is not None
    assert loaded["page_count"] == r["page_count"]
    assert loaded["markdown"] == r["markdown"]


def test_directory_parse_and_cache(tmp_path):
    """parse_all_pdfs_in_directory: первый прогон считает, второй — из кэша."""
    src = tmp_path / "pd_in"
    src.mkdir()
    dst = src / SMALL_TEXT_PDF.name
    shutil.copy2(str(SMALL_TEXT_PDF), str(dst))

    out = tmp_path / "out"
    run1 = petl.parse_all_pdfs_in_directory(str(src), output_dir=str(out))
    assert len(run1) == 1
    assert run1[0]["result"]["status"] == "success"
    assert "cached" not in run1[0]
    assert (out / "manifest.json").exists()

    run2 = petl.parse_all_pdfs_in_directory(str(src), output_dir=str(out))
    assert len(run2) == 1
    assert run2[0].get("cached") is True, "второй прогон должен взять из кэша"
    assert run2[0]["result"]["page_count"] == run1[0]["result"]["page_count"]
    assert run2[0]["result"]["markdown"] == run1[0]["result"]["markdown"]


def test_directory_parse_missing_file_not_fatal(tmp_path):
    """Битый .pdf (мусорные байты) -> status=error, партиция не падает."""
    src = tmp_path / "pd_bad"
    src.mkdir()
    (src / "bad.pdf").write_bytes(b"THIS IS NOT A PDF AT ALL")
    out = tmp_path / "out"
    res = petl.parse_all_pdfs_in_directory(str(src), output_dir=str(out))
    assert len(res) == 1
    r = res[0]["result"]
    assert r["status"] == "error"
    assert r["errors"]


# ------------------------------------------------------------------
# 9. Изоляция нативного крэша MuPDF (0xC0000005)
#   Файл 11_77-314-25-П-ОДИ.pdf трясёт get_text/find_tables на стр. 3
#   и убивает интерпретатор (не Python-исключение, а SIGSEGV-level).
#   Без изоляции в subprocess — весь прогон Documents/ падал.
# ------------------------------------------------------------------

CRASH_PDF = _pdf(
    "РНС_HH8851-10-0001-000_HH8851-10-0001-001_ЗЭ_77-2-1-2-039051-2026_ПД_2026-11-17"
    "/Раздел 11 _Мероприятия по обеспечению доступа инвалидов к объекту капитального строительства_"
    "/11_77-314-25-П-ОДИ.pdf"
)


def test_crash_pdf_native_crash_isolated(tmp_path):
    """Крэшащий файл не убивает batch: подпроцесс падает, родитель получает error."""
    if not petl._pdf_exists(CRASH_PDF):
        pytest.skip("нет crash-файла")

    import hashlib
    st = petl._pdf_stat(CRASH_PDF)
    doc_id = hashlib.sha1(f"{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:12]
    res, err = petl._extract_in_subprocess(CRASH_PDF, tmp_path, doc_id, timeout_sec=180)
    # либо подпроцесс упал (err), либо вернул error-результат
    assert res is None or res.get("status") != "success", (
        f"ожидалось падение/ошибка, получено: {res}"
    )
    if res is None:
        assert err, "err пуст при res=None"
        assert "NATIVE_CRASH" in err or "EXIT_" in err or "TIMEOUT" in err, f"err={err}"


def test_crash_pdf_notables_retry_succeeds(tmp_path):
    """Рэтри без find_tables: крэшащий файл -> success, tables_disabled=True."""
    if not petl._pdf_exists(CRASH_PDF):
        pytest.skip("нет crash-файла")

    import hashlib
    st = petl._pdf_stat(CRASH_PDF)
    doc_id = hashlib.sha1(f"{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:12]
    res, err = petl._extract_in_subprocess(
        CRASH_PDF, tmp_path, doc_id, timeout_sec=180, flags="notables"
    )
    assert res is not None, f"рэтри с notables упал: {err}"
    assert res["status"] == "success"
    assert res["tables_disabled"] is True
    assert res["tables"] == []
    assert res["page_count"] == 18
    # text layer preserved
    assert res["pages_with_text"] >= 1
    assert "## Страница 1" in res["markdown"]


def test_crash_pdf_via_directory_runner(tmp_path):
    """Через parse_all_pdfs_in_directory: batch живёт, crash-файл спасён рэтри notables."""
    if not petl._pdf_exists(CRASH_PDF):
        pytest.skip("нет crash-файла")

    # Копируем crash-файл + один валидный в тестовую директорию (короткие пути)
    src = tmp_path / "pd"
    src.mkdir()
    import shutil
    dst_bad = src / "crash.pdf"
    try:
        shutil.copy2(str(CRASH_PDF), str(dst_bad))
    except Exception as e:
        pytest.skip(f"не удалось скопировать crash-файл: {e}")
    dst_ok = src / "ok.pdf"
    shutil.copy2(str(SMALL_TEXT_PDF), str(dst_ok))

    out = tmp_path / "out"
    res = petl.parse_all_pdfs_in_directory(str(src), output_dir=str(out))
    assert len(res) == 2, f"batch должен обработать оба файла, получил {len(res)}"
    by_status = {Path(r["file"]).name: r["result"]["status"] for r in res}
    assert by_status["ok.pdf"] == "success"
    # crash-файл: либо спасён не-табличным рэтри (обычный исход), либо error
    r_crash = next(r["result"] for r in res if Path(r["file"]).name == "crash.pdf")
    if r_crash["status"] == "success":
        assert r_crash["tables_disabled"] is True
    else:
        assert r_crash["errors"]
