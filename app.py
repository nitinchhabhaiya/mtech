"""Run with: python app.py"""
from __future__ import annotations

import csv
import io
import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from sales_intel.analysis import analyze
from sales_intel.config import load_env
from sales_intel.research import research
from sales_intel import store

ROOT = Path(__file__).resolve().parent
MAX_REQUEST = 200_000


def parse_leads(payload):
    text = payload.get("leads", "")
    upload = payload.get("upload", "")
    upload_name = payload.get("upload_name", "")
    if not isinstance(text, str) or not isinstance(upload, str) or not isinstance(upload_name, str):
        raise ValueError("Leads and upload must be text")
    leads = [line.strip() for line in text.splitlines() if line.strip()]
    if upload:
        if upload_name.lower().endswith(".txt"):
            leads.extend(line.strip() for line in upload.splitlines() if line.strip())
        else:
            reader = csv.reader(io.StringIO(upload))
            rows = list(reader)
            if rows:
                head = [cell.strip().lower() for cell in rows[0]]
                selected = next((head.index(label) for label in ("lead", "website", "url", "company", "company_name") if label in head), 0)
                data = rows[1:] if any(label in head for label in ("lead", "website", "url", "company", "company_name")) else rows
                leads.extend(row[selected].strip() for row in data if len(row) > selected and row[selected].strip())
    leads = list(dict.fromkeys(leads))
    if not 1 <= len(leads) <= 50:
        raise ValueError("Enter 1 to 50 leads")
    if any(len(lead) > 300 for lead in leads):
        raise ValueError("A lead exceeds 300 characters")
    return leads


def run_job(job_id):
    while item := store.next_pending(job_id):
        try:
            gathered = research(item["lead"])
            brief = analyze(gathered)
            store.save_result(job_id, item["id"], "completed", gathered["website"], brief)
        except Exception as exc:
            store.save_result(job_id, item["id"], "failed", error=str(exc)[:800])
    store.finish_job(job_id)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, data, content_type="application/json; charset=utf-8"):
        body = json.dumps(data).encode() if content_type.startswith("application/json") else data
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            self._send(200, (ROOT / "static/index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/leads":
            self._send(200, (ROOT / "leads.txt").read_bytes(), "text/plain; charset=utf-8")
        elif path == "/api/jobs":
            self._send(200, store.list_jobs())
        elif re.fullmatch(r"/api/jobs/[0-9a-f-]{36}", path):
            job = store.get_job(path.rsplit("/", 1)[-1])
            self._send(200, job) if job else self._send(404, {"error": "Job not found"})
        else:
            self._send(404, {"error": "Not found"})

    def do_POST(self):
        if urlsplit(self.path).path != "/api/jobs":
            return self._send(404, {"error": "Not found"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_REQUEST:
                raise ValueError("Request must be 1 to 200 KB")
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object")
            leads = parse_leads(payload)
            job_id = str(uuid.uuid4())
            store.create_job(job_id, leads)
            threading.Thread(target=run_job, args=(job_id,), daemon=True).start()
            self._send(202, {"id": job_id, "total": len(leads)})
        except (ValueError, json.JSONDecodeError, csv.Error) as exc:
            self._send(400, {"error": str(exc)})


if __name__ == "__main__":
    import os
    load_env()
    store.init()
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    print(f"Sales Intelligence Automator: http://{host}:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
