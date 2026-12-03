# -*- coding: utf-8 -*-
"""UI-проверки dashboard_server.py.

1. `test_dashboard_js_strings_balanced` — баланс кавычек/шаблонов в инлайн-JS
   (мини-токенизатор: ' " ` с ${}, regex-литералы, // и /* */ комменты).
2. `test_dashboard_chrome_smoke` — headless-Chrome открывает живую страницу и
   проверяет, что JS реально исполняется: спиннер «Загрузка…» скрыт, карточки
   отрендерились, данные пришли. Ловит SyntaxError, которые не видны по HTTP
   (200 отдаёт и битую страницу). История: 25.11.2026 — два разных SyntaxError
   в инлайн-JS проходили все проверки, пока их не поймал именно headless-DOM.
   Скипится, если Chrome/Edge не найден или сервер не запущен.
"""
import json
import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8765/"


# ---------------------------------------------------------------------------
# 1. Баланс строк/шаблонов
# ---------------------------------------------------------------------------

def _js_source() -> str:
    with open(os.path.join(ROOT, "ui", "dashboard_server.py"), encoding="utf-8") as f:
        s = f.read()
    i, j = s.find("<script>"), s.find("</script>")
    assert i != -1 and j != -1, "script tags not found in dashboard_server.py"
    return s[i + len("<script>"):j]


class _Validator:
    def __init__(self, js: str):
        self.js = js

    def line_of(self, pos: int) -> int:
        return self.js.count("\n", 0, pos) + 1

    def error(self, msg: str, pos: int):
        raise ValueError(f"{msg} (line {self.line_of(pos)})")

    def simple_string(self, k: int, quote: str) -> int:
        k += 1
        js = self.js
        while k < len(js) and js[k] != quote and js[k] != "\n":
            if js[k] == "\\":
                k += 1
            k += 1
        if k >= len(js) or js[k] == "\n":
            self.error(f"unterminated {quote}-string", k)
        return k

    def regex(self, k: int) -> int:
        k += 1
        js = self.js
        in_cls = False
        while k < len(js) and js[k] != "\n":
            c = js[k]
            if c == "\\":
                k += 2
                continue
            if c == "[":
                in_cls = True
            elif c == "]":
                in_cls = False
            elif c == "/" and not in_cls:
                k += 1
                while k < len(js) and (js[k].isalpha() or js[k] in "gimsuy"):
                    k += 1
                return k
            k += 1
        self.error("unterminated regex", k)
        return k

    def run(self):
        js, n = self.js, len(self.js)
        stack = []
        k = 0
        prev = ""
        while k < n:
            c = js[k]
            top = stack[-1] if stack else "code"
            if c.isspace():
                k += 1
                continue
            if top in ("code", "interp"):
                if c in ("'", '"'):
                    k = self.simple_string(k, c) + 1
                    prev = c
                    continue
                if c == "`":
                    stack.append("tpl")
                    prev = "`"
                    k += 1
                    continue
                if c == "/" and k + 1 < n and js[k + 1] in ("/", "*"):
                    if js[k + 1] == "/":
                        while k < n and js[k] != "\n":
                            k += 1
                        continue
                    k += 2
                    while k + 1 < n and not (js[k] == "*" and js[k + 1] == "/"):
                        k += 1
                        if k >= n - 1:
                            self.error("unterminated block comment", k)
                    k += 2
                    continue
                if c == "/":
                    if prev.isalnum() or prev in "_`)]'\"":
                        prev = c
                        k += 1
                        continue
                    k = self.regex(k)
                    prev = "/"
                    continue
                if c == "}" and top == "interp":
                    stack.pop()
                    prev = c
                    k += 1
                    continue
                k += 1
                prev = c
            else:
                if c == "\\":
                    k += 2
                    continue
                if c == "$" and k + 1 < n and js[k + 1] == "{":
                    stack.append("interp")
                    prev = ""
                    k += 2
                    continue
                if c == "`":
                    stack.pop()
                    prev = "`"
                    k += 1
                    continue
                k += 1
                prev = c
        if stack:
            self.error(f"unclosed construct(s): {stack}", n)


def test_dashboard_js_strings_balanced():
    _Validator(_js_source()).run()


# ---------------------------------------------------------------------------
# 2. Headless-Chrome smoke: JS реально исполняется, DOM отрендерился
# ---------------------------------------------------------------------------

def _chrome_exe():
    cands = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
    ]
    for p in cands:
        if p and os.path.exists(p):
            return p
    return None


def test_dashboard_chrome_smoke():
    import shutil
    import tempfile
    import time
    chrome = _chrome_exe()
    if not chrome:
        pytest.skip("Chrome/Edge not found")
    # A fresh profile dir per run: a running browser's default profile can be
    # locked and make --dump-dom return an empty/stale DOM silently.
    profile = tempfile.mkdtemp(prefix="ragdash_headless_")
    # /api/status really scans ~56 PDF result JSON files and queries the DB, so
    # a single early DOM capture can land before the JS finishes. Poll until the
    # spinner is hidden or the deadline passes -- that removes the flake.
    spinner_hidden_re = re.compile(r'id="ov-load"[^>]*style="display:\s*none;?"')
    dom = ""
    last_err = ""
    deadline = time.time() + 70
    while time.time() < deadline:
        try:
            out = subprocess.run(
                [chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
                 "--user-data-dir=" + profile,
                 "--enable-logging=stderr",
                 "--virtual-time-budget=15000", "--dump-dom", URL],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=75,
            )
            dom = out.stdout or ""
            last_err = out.stderr or ""
        except Exception as e:
            pytest.skip(f"server or chrome unavailable: {e}")
        if spinner_hidden_re.search(dom):
            break
        time.sleep(2)
    shutil.rmtree(profile, ignore_errors=True)

    if not dom.strip():
        pytest.skip(f"no DOM dumped (server offline?): {last_err[:200]}")
    assert "SyntaxError" not in last_err, f"JS SyntaxError: {last_err[:400]}"
    assert "Uncaught" not in last_err, f"JS runtime error: {last_err[:400]}"
    assert spinner_hidden_re.search(dom), "spinner still visible - JS did not execute"
    assert "Как пользоваться" in dom
    assert 'class="card' in dom
    assert "PDF-документов" in dom


# ---------------------------------------------------------------------------
# 2. Ссылки на исходники: _file_bytes (guard) и _xml_snippet_html (TEI)
# ---------------------------------------------------------------------------

def _import_ds():
    # dashboard_server.py при импорте делает sys.stdout = TextIOWrapper(sys.stdout.buffer, ...)
    # — это схлопывает живой байт-файл pytest-capture, и GC закрывает его teardown-ом.
    # Даём модулю одноразовый stdout с собственным BytesIO, чтобы он ничего не трогал.
    import io as _io
    import importlib
    fake = _io.TextIOWrapper(_io.BytesIO(), encoding="utf-8", errors="replace")
    saved = sys.stdout
    sys.stdout = fake
    sys.path.insert(0, os.path.join(ROOT, "ui"))
    try:
        sys.modules.pop("dashboard_server", None)
        return importlib.import_module("dashboard_server")
    finally:
        sys.stdout = saved


def test_file_bytes_guard(tmp_path):
    ds = _import_ds()
    ds.ROOT = str(tmp_path)
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "d.xml").write_bytes(b"<x/>")
    assert ds._file_bytes("sub/d.xml") == b"<x/>"
    assert ds._file_bytes("sub/../../etc/passwd") is None      # traversal
    assert ds._file_bytes("nope.xml") is None
    assert ds._file_bytes("") is None


def test_xml_snippet_highlights_right_tei():
    ds = _import_ds()
    # «Этажность» встречается и в прозе, и в 4-м TEI — подсветка по Name, не по first-вхождению
    text = ("проза про Этажность... <TEI><Name>Общая площадь</Name><Measure>кв.м</Measure><Value>100</Value></TEI>"
            "<TEI><Name>Кадастровый номер</Name><Measure>№</Measure><Value>77:1</Value></TEI>"
            "<TEI><Name>Количество квартир</Name><Measure>шт</Measure><Value>5</Value></TEI>"
            "<TEI><Name>Этажность здания</Name><Measure>этаж</Measure><Value>5</Value></TEI>")
    html = ds._xml_snippet_html("x/d.xml", text, "Этажность здания")
    hi = re.search(r'<div class="b hi"><mark>(.*?)</mark></div>', html)
    assert hi and "Этажность здания" in hi.group(1)
    # значение, которого нет в файле — окно с пометкой «начало файла»
    html2 = ds._xml_snippet_html("x/d.xml", text, "77:123456")
    assert "окно по тексту файла" in html2 and "строка не найдена" in html2
    assert ds._xml_snippet_html("x/d.xml", text, "нет такого показателя").find("не найдена") != -1


# ---------------------------------------------------------------------------
# 4. Добавление проекта: multipart-парсер + присутствие вкладки/эндпоинтов
# ---------------------------------------------------------------------------

def _mp_body(files):
    """Собирает multipart-тело так, как это делает fetch() с FormData:
    filename в RFC5987-форме (filename*=utf-8'' + percent-encoding).

    files: [([сегменты пути], bytes), ...]"""
    import urllib.parse as _up
    out = []
    for segs, data in files:
        enc = _up.quote("/".join(segs))
        out.append(
            b"--BOUND\r\nContent-Disposition: form-data; name=\"file\"; "
            + b"filename*=utf-8''" + enc.encode("ascii") + b"\r\n\r\n" + data)
    out.append(b"\r\n--BOUND--\r\n")
    return "multipart/form-data; boundary=BOUND", b"".join(out)


def test_parse_multipart_folder_detection():
    ds = _import_ds()
    ct, body = _mp_body([
        (["РНС_TEST-99", "Раздел 1", "ПЗ.pdf"], b"%PDF-1.4 fake"),
        (["РНС_TEST-99", "Приложение", "договор xml.xml"], b"<x/>"),
    ])
    folder, rels = ds._parse_multipart(ct, body)
    assert folder == "РНС_TEST-99"
    assert ("Раздел 1/ПЗ.pdf", b"%PDF-1.4 fake") in rels
    assert ("Приложение/договор xml.xml", b"<x/>") in rels


def test_parse_multipart_single_file():
    ds = _import_ds()
    ct, body = _mp_body([(["Один.pdf"], b"%PDF-1.4 fake")])
    folder, rels = ds._parse_multipart(ct, body)
    assert rels and rels[0][0] == "Один.pdf"
    # имя папки — дефолт «Проект <дата>», т.к. единого корня нет
    assert folder.startswith("Проект ")
    assert ds._parse_multipart("multipart/form-data; boundary=NOPE", body) == ("", [])


def test_upload_ui_present():
    ds = _import_ds()
    assert 'id="t-add"' in ds.HTML
    assert 'id="drop"' in ds.HTML
    assert "/api/upload" in ds.HTML and "/api/upload/status" in ds.HTML
    assert "Добавить проект" in ds.HTML


# ---------------------------------------------------------------------------
# 5. load_project.merge_ocr_into_chunks: OCR-текст попадает в чанки своих страниц
# ---------------------------------------------------------------------------

def _import_lp():
    import importlib
    sys.path.insert(0, ROOT)
    sys.modules.pop("etl.load_project", None)
    return importlib.import_module("etl.load_project")


def test_merge_ocr_into_chunks(tmp_path, monkeypatch):
    from etl import config as etl_config
    # фейковый кэш OCR: <ETL_OUTPUT>/ocr/abc123def456/page_3.ocr.json
    base = tmp_path / "ocr" / "abc123def456"
    base.mkdir(parents=True)
    (base / "page_3.ocr.json").write_text(
        json.dumps({"text": "Текст после распознавания", "error": None}), encoding="utf-8")
    monkeypatch.setattr(etl_config, "ETL_OUTPUT_DIR", tmp_path)

    lp = _import_lp()
    chunks = [
        {"doc_type": "pdf_page", "doc_key": "Documents/РНС_X/а.pdf",
         "page": 3, "pages": [2, 3], "chunk_text": "[стр.3] исходный"},
        {"doc_type": "pdf_page", "doc_key": "Documents/РНС_X/а.pdf",
         "page": 7, "pages": [7], "chunk_text": "[стр.7 без OCR]"},
        # чанк без doc_id в мапе — не трогается
        {"doc_type": "pdf_page", "doc_key": "Documents/РНС_Y/б.pdf",
         "page": 3, "pages": [3], "chunk_text": "[стр.3 другое дело]"},
    ]
    out = lp.merge_ocr_into_chunks(chunks, {"Documents/РНС_X/а.pdf": "abc123def456"})
    assert out[0]["chunk_text"].startswith("[стр.3 OCR] Текст после распознавания")
    assert "[стр.3] исходный" in out[0]["chunk_text"]
    assert out[1]["chunk_text"] == "[стр.7 без OCR]"          # страницы 7 не было в OCR
    assert out[2]["chunk_text"].startswith("[стр.3 другое дело")


def test_find_project_dir_exact_beats_substring(monkeypatch, tmp_path):
    """«ПД» — точное имя папки; подстрока ловила бы ещё РНС_*_ПД_*.

    Реальный баг из дашборда: drop папки «ПД» -> «несколько совпадений»."""
    lp = _import_lp()
    docs = tmp_path / "Documents"
    (docs / "ПД").mkdir(parents=True)
    (docs / "РНС_A1-01_PД_2026-01-01").mkdir()
    (docs / "РНС_B2-02_PД_2026-02-02").mkdir()
    monkeypatch.setattr(lp, "PROJECT_ROOT", tmp_path)
    assert lp.find_project_dir("ПД").name == "ПД"
    assert lp.find_project_dir("пд").name == "ПД"              # регистр не важен
    assert lp.find_project_dir("A1").name == "РНС_A1-01_PД_2026-01-01"
    try:
        lp.find_project_dir("РНС_")                            # подстрока-много
        assert False, "ожидалась SystemExit"
    except SystemExit as e:
        assert "несколько совпадений" in str(e)
    try:
        lp.find_project_dir("нет-такой")
        assert False, "ожидалась SystemExit"
    except SystemExit as e:
        assert "ПД" in str(e)  # список папок — подсказка пользователю
