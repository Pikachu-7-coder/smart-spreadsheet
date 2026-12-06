"""SmartSheet Desktop — web UI server. Standard library only.

Serves the HTML front end and a JSON API backed by engine.Sheet and ai.py.
The Tkinter app (app.py) stays available; run webapp.py for the browser UI.
"""

import csv
import io
import json
import os
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ai
from engine import Sheet

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX_PATH = os.path.join(HERE, "index.html")
AUTOSAVE_PATH = os.path.join(HERE, "smartsheet-autosave.json")
PORT = 8770

LOCK = threading.RLock()
SHEET = Sheet()
HEADERS = []
CATEGORIES = []


# ---------------------------------------------------------------- state ----

def write_headers(headers):
    global HEADERS
    HEADERS = ai.ensure_category(headers)
    for index, header in enumerate(HEADERS):
        SHEET.set(0, index, header)
    SHEET.set(0, len(HEADERS), "Sources")


def raw_state():
    cells = {}
    for (row, col), value in SHEET.cells.items():
        cells["%d,%d" % (row, col)] = value
    for (row, col), value in SHEET.dynamic.items():
        cells.setdefault("%d,%d" % (row, col), value)
    return cells


def state_payload():
    return {"cells": raw_state(), "headers": HEADERS, "categories": CATEGORIES}


def bounds_payload():
    rows, cols = SHEET.bounds()
    rows = min(max(rows + 6, 22), 500)
    cols = min(max(cols + 3, 10), 64)
    return rows, cols


def payload_with_display(extra=None):
    rows, cols = bounds_payload()
    display = {}
    for row in range(rows):
        for col in range(cols):
            text = SHEET.display(row, col)
            if text:
                display["%d,%d" % (row, col)] = text
    payload = state_payload()
    payload.update({"display": display, "rows": rows, "cols": cols})
    if extra:
        payload.update(extra)
    return payload


def autosave():
    try:
        with open(AUTOSAVE_PATH, "w", encoding="utf-8") as handle:
            json.dump(state_payload(), handle, ensure_ascii=False)
    except Exception:
        pass


def restore_autosave():
    global HEADERS, CATEGORIES
    try:
        with open(AUTOSAVE_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return
    for key, value in (data.get("cells") or {}).items():
        try:
            row, col = (int(part) for part in key.split(","))
        except Exception:
            continue
        SHEET.set(row, col, str(value))
    HEADERS = data.get("headers") or []
    CATEGORIES = data.get("categories") or []


# ------------------------------------------------------------ AI actions ----

def do_enrich(records, headers, task, cfg, category_rule="", existing_rows=None):
    results = []
    if records:
        try:
            results = ai.research_batch(
                records, headers, task, cfg, category_rule, existing_rows)
        except Exception:
            results = []
    if not results:
        for record in records:
            try:
                results.extend(ai.research_record(
                    record, headers, task, cfg, category_rule))
            except Exception as exc:
                results.append({"record": record,
                                "values": {h: "error" for h in headers},
                                "sources": [], "error": str(exc)[:200]})
    categories = ai.describe_categories(results, headers, cfg)
    return results, categories


def write_results(results, categories, start_row=1):
    global CATEGORIES
    headers = HEADERS or ["Category", "Item", "Field", "Value"]
    for index, result in enumerate(results):
        row = index + start_row
        for offset, header in enumerate(headers):
            value = (result.get("values") or {}).get(header, "")
            if re.search("item|record|name", header, re.I) and not str(value).strip():
                value = result.get("record", "")
            current = SHEET.raw(row, offset).strip()
            if current and (not str(value).strip()
                            or str(value).strip().lower() == "uncertain"):
                value = current
            SHEET.set(row, offset, value)
        SHEET.set(row, len(headers),
                  " | ".join(s.get("url", "") for s in result.get("sources", [])))
    CATEGORIES = categories


CELL_REF_RE = re.compile(r"\b([A-Z]{1,2})(\d{1,4})\b")
AI_FORMULA_RE = r"^=(AIWEB|AI|ASK|WEB|RESEARCH|SEARCH|ENRICH)\s*\("


def resolve_refs(text):
    def replace(match):
        col = 0
        for char in match.group(1):
            col = col * 26 + ord(char) - 64
        col -= 1
        row = int(match.group(2)) - 1
        if 0 <= row < 2000 and 0 <= col < 64:
            return SHEET.display(row, col)
        return match.group(0)
    return CELL_REF_RE.sub(replace, text)


def formula_parts(text):
    quoted = re.findall(r'"((?:[^"]|"")*)"', text)
    question = quoted[-1].replace('""', '"') if quoted else text.strip()
    record = re.sub(r'"(?:[^"]|"")*"', '', text).strip(" ,") or SHEET.raw(0, 0)
    return record, question.strip()


def resolve_ai_cell(row, col):
    raw = SHEET.raw(row, col).strip()
    match = re.match(r"^=(AIWEB|AI|ASK|WEB|RESEARCH|SEARCH|ENRICH)\s*\((.*)\)\s*$",
                     raw, re.I | re.S)
    if not match:
        return False
    kind, text = match.group(1).upper(), resolve_refs(match.group(2).strip())
    if text.startswith('"') and text.endswith('"'):
        text = text[1:-1].replace('""', '"')
    record, question = formula_parts(text)
    cfg = ai.load_config()
    try:
        if kind in ("WEB", "SEARCH"):
            results = ai.web_search(question, cfg)
            answer = "\n".join("%s — %s" % (i["title"], i["url"])
                               for i in results[:3]) or "No web results"
        elif kind == "ENRICH":
            sources = ai.web_search(question, cfg)
            prompt = ("Record: %s\nEnrich it with: %s" % (record, question))
            answer = ai.answer_question(prompt, cfg, sources)
        else:
            prompt = ("Research %s: %s" % (record, question)) if kind == "RESEARCH" else question
            sources = ai.web_search(prompt, cfg) if kind in ("AIWEB", "ASK", "RESEARCH") else None
            answer = ai.answer_question(prompt, cfg, sources)
        SHEET.set_dynamic(row, col, answer)
    except Exception as exc:
        SHEET.set_dynamic(row, col, "Error: " + str(exc)[:160])
    return True


def parse_cells_param(data):
    cells = {}
    for key, value in (data.get("cells") or {}).items():
        try:
            row, col = (int(part) for part in key.split(","))
        except Exception:
            continue
        if 0 <= row < 2000 and 0 <= col < 64:
            cells[(row, col)] = str(value)
    return cells


# ---------------------------------------------------------------- server ----

class Handler(BaseHTTPRequestHandler):
    server_version = "SmartSheetWeb/1.0"

    def log_message(self, fmt, *args):  # keep console tidy
        pass

    # ---- helpers ----
    def send_json(self, obj, status=200, attachment=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if attachment:
            self.send_header("Content-Disposition",
                             'attachment; filename="%s"' % attachment)
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, message, status=500):
        self.send_json({"error": str(message)[:500]}, status)

    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def send_file(self, path, content_type):
        try:
            with open(path, "rb") as handle:
                body = handle.read()
        except OSError:
            self.send_error_json("File not found: " + path, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # ---- GET ----
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        with LOCK:
            if path in ("/", "/index.html"):
                self.send_file(INDEX_PATH, "text/html; charset=utf-8")
            elif path == "/api/state":
                self.send_json(payload_with_display())
            elif path == "/api/export-csv":
                rows, cols = SHEET.bounds()
                buffer = io.StringIO()
                writer = csv.writer(buffer, lineterminator="\r\n")
                for row in range(rows):
                    writer.writerow([SHEET.display(row, col) for col in range(cols)])
                body = b"\xef\xbb\xbf" + buffer.getvalue().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Disposition",
                                 'attachment; filename="smartsheet.csv"')
                self.end_headers()
                self.wfile.write(body)
            elif path == "/api/export-json":
                self.send_json(state_payload(), attachment="smartsheet.json")
            elif path == "/api/config":
                cfg = ai.load_config()
                cfg["api_key"] = cfg.get("api_key", "")
                self.send_json(cfg)
            else:
                self.send_error_json("Unknown GET path: " + path, 404)

    # ---- POST ----
    def do_POST(self):
        path = self.path.split("?", 1)[0]
        data = self.read_body()
        try:
            with LOCK:
                self.route_post(path, data)
        except Exception as exc:
            self.send_error_json(exc)

    def route_post(self, path, data):
        global CATEGORIES, HEADERS

        if path == "/api/replace":
            SHEET.cells.clear()
            SHEET.dynamic.clear()
            SHEET.cache.clear()
            for (row, col), value in parse_cells_param(data).items():
                SHEET.set(row, col, value)
            autosave()
            self.send_json(payload_with_display())

        elif path == "/api/recalc":
            SHEET.recalc()
            self.send_json(payload_with_display())

        elif path == "/api/resolve":
            row, col = int(data.get("row", 0)), int(data.get("col", 0))
            resolve_ai_cell(row, col)
            autosave()
            self.send_json(payload_with_display())

        elif path == "/api/refresh-ai":
            count = 0
            rows, cols = SHEET.bounds()
            for row in range(rows):
                for col in range(cols):
                    if re.match(AI_FORMULA_RE,
                                 SHEET.raw(row, col).strip(), re.I):

                        resolve_ai_cell(row, col)
                        count += 1
            autosave()
            self.send_json(payload_with_display({"resolved": count}))

        elif path == "/api/headers":
            records = [str(r).strip() for r in data.get("records", []) if str(r).strip()]
            if not records:
                self.send_error_json("Load rows into column A first.", 400)
                return
            cfg = ai.load_config()
            task = data.get("task") or cfg.get("task", "")
            headers = ai.generate_headers(records, task, cfg,
                                          data.get("category_rule", ""))
            write_headers(headers)
            autosave()
            self.send_json(payload_with_display({"headers": HEADERS}))

        elif path == "/api/enrich":
            records = [str(r).strip() for r in data.get("records", []) if str(r).strip()]
            if not records:
                self.send_error_json("Load rows into column A first.", 400)
                return
            headers = data.get("headers") or HEADERS or \
                ["Category", "Item", "Field", "Value"]
            if not HEADERS:
                write_headers(headers)
                headers = HEADERS
            cfg = ai.load_config()
            task = data.get("task") or cfg.get("task", "")
            results, categories = do_enrich(
                records, headers, task, cfg,
                category_rule=data.get("category_rule", ""),
                existing_rows=data.get("existing_rows"))
            start_row = int(data.get("start_row", 1))
            write_results(results, categories, start_row)
            autosave()
            self.send_json(payload_with_display({
                "count": len(results), "headers": HEADERS}))

        elif path == "/api/ask":
            question = str(data.get("question", "")).strip()
            if not question:
                self.send_error_json("Type a question first.", 400)
                return
            row = max(1, int(data.get("row", 1)))
            cfg = ai.load_config()
            task = data.get("task") or cfg.get("task", "")
            rule = data.get("category_rule", "")
            headers = (list(HEADERS) if HEADERS else ai.ensure_category(
                ai.generate_headers([question], task, cfg, rule)))
            if not HEADERS:
                write_headers(headers)
                headers = HEADERS
            results, categories = do_enrich([question], headers, task, cfg,
                                            category_rule=rule)
            write_results(results, categories, row)
            preview = "\n".join(
                "%s | %s | %s" % (
                    (item.get("values") or {}).get("Category", ""),
                    (item.get("values") or {}).get("Item", ""),
                    (item.get("values") or {}).get("Value", ""))
                for item in results[:12])
            autosave()
            self.send_json(payload_with_display({
                "count": len(results), "preview": preview, "headers": HEADERS}))

        elif path == "/api/fill-cell":
            row, col = int(data.get("row", 0)), int(data.get("col", 0))
            record = SHEET.raw(row, 0).strip() or "the sheet"
            header = SHEET.raw(0, col).strip() or "cell"
            cfg = ai.load_config()
            task = data.get("task") or cfg.get("task", "")
            rule = data.get("category_rule", "")
            note = ("\nCategory rule: " + rule) if rule and re.search("categor", header, re.I) else ""
            lead = ("Task: %s\n" % task) if task else ""
            question = (lead + "Record: %s\nFill the spreadsheet column '%s' with a short, "
                        "factual value. If the record asks for a list, give bullet "
                        "points. Plain text only.%s" % (record, header, note))
            sources = ai.web_search(record, cfg)
            try:
                text = ai.answer_question(question, cfg, sources)
            except Exception as exc:
                text = "Error: " + str(exc)[:200]
            SHEET.set_dynamic(row, col, text)
            autosave()
            self.send_json(payload_with_display())

        elif path == "/api/new":
            SHEET.cells.clear()
            SHEET.dynamic.clear()
            SHEET.cache.clear()
            HEADERS = []
            CATEGORIES = []
            autosave()
            self.send_json(payload_with_display())

        elif path == "/api/import":
            content = str(data.get("content", ""))
            kind = data.get("kind", "csv")
            SHEET.cells.clear()
            SHEET.dynamic.clear()
            SHEET.cache.clear()
            if kind == "json":
                try:
                    loaded = json.loads(content)
                except Exception as exc:
                    self.send_error_json("Invalid JSON file: " + str(exc), 400)
                    return
                for key, value in (loaded.get("cells") or {}).items():
                    try:
                        row, col = (int(part) for part in key.split(","))
                        SHEET.set(row, col, str(value))
                    except Exception:
                        continue
            else:
                for row, values in enumerate(csv.reader(io.StringIO(content))):
                    for col, value in enumerate(values):
                        SHEET.set(row, col, value)
            autosave()
            self.send_json(payload_with_display())

        elif path == "/api/config":
            cfg = ai.load_config()
            for key in ("base_url", "api_key", "model", "search_provider",
                        "search_api_key", "task", "category_rule"):
                if key in data:
                    cfg[key] = str(data.get(key, "") or "").strip()
            cfg["cache"] = bool(data.get("cache", cfg.get("cache", True)))
            ai.save_config(cfg)
            self.send_json({"ok": True})

        elif path == "/api/clear-cache":
            ai.clear_cache()
            self.send_json({"ok": True})

        else:
            self.send_error_json("Unknown POST path: " + path, 404)


def main():
    restore_autosave()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = "http://127.0.0.1:%d" % PORT
    print("SmartSheet Desktop running at " + url)
    print("Close this window (or press Ctrl+C) to stop.")
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
