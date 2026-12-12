import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from app import Handler, parse_leads
from sales_intel.analysis import analyze
from sales_intel.config import load_env
from sales_intel.research import _PageParser
from sales_intel import store


class CoreTests(unittest.TestCase):
    def test_env_file_loads_without_overriding_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("LLM_API_URL=https://example.com/v1/chat/completions\nLLM_MODEL='file-model'\nLLM_API_KEY=file-key\n", encoding="utf-8")
            with patch.dict(os.environ, {"LLM_MODEL": "shell-model"}, clear=True):
                load_env(path)
                self.assertEqual(os.environ["LLM_MODEL"], "shell-model")
                self.assertEqual(os.environ["LLM_API_KEY"], "file-key")

    def test_csv_and_text_inputs(self):
        leads = parse_leads({"leads": "https://example.com\n", "upload": "company,city\nAcme Roofing,Dallas\n"})
        self.assertEqual(leads, ["https://example.com", "Acme Roofing"])
        self.assertEqual(parse_leads({"upload_name": "leads.txt", "upload": "Acme Roofing, Dallas TX\n"}), ["Acme Roofing, Dallas TX"])

    def test_extractor_ignores_navigation_and_deduplicates(self):
        parser = _PageParser()
        parser.feed("<nav>Navigation links and marketing text</nav><main><h1>Commercial roof repair for Dallas businesses</h1><p>Commercial roof repair for Dallas businesses</p><p>We install durable roofing systems for warehouses and offices.</p></main><footer>Footer contact information</footer>")
        result = parser.result()
        self.assertNotIn("Navigation", result["text"])
        self.assertNotIn("Footer", result["text"])
        self.assertEqual(result["text"].count("Commercial roof repair"), 1)

    def test_yes_requires_real_quote(self):
        source = {"lead": "Acme", "pages": [{"url": "https://example.com/", "title": "Acme", "text": "We repair roofs for warehouses and offices across Dallas."}]}
        response = {"choices": [{"message": {"content": json.dumps({
            "overview": "Roofing provider", "product_service": "Roof repair", "target_customer": "Businesses",
            "b2b_decision": "Yes", "b2b_reason": "Warehouse work", "b2b_evidence": "Commercial services for businesses",
            "sales_questions": ["What kinds of roofs do you service?", "How do you handle urgent repairs?", "Which Dallas areas do you cover?"]
        })}}]}

        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, count): return json.dumps(response).encode()

        with patch.dict(os.environ, {"LLM_MODEL": "test-model"}), patch("urllib.request.urlopen", return_value=FakeResponse()):
            with self.assertRaisesRegex(ValueError, "verifiable website quote"):
                analyze(source)

    def test_job_api_persists_a_completed_brief(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(store, "DB_PATH", Path(directory) / "test.sqlite3"):
            store.init()
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{server.server_port}"
            fake_research = {"website": "https://example.com/", "pages": []}
            fake_brief = {"overview": "Example company", "b2b_decision": "No", "sales_questions": ["Question one?", "Question two?", "Question three?"], "source_urls": []}
            try:
                with patch("app.research", return_value=fake_research), patch("app.analyze", return_value=fake_brief):
                    request = urllib.request.Request(base + "/api/jobs", data=json.dumps({"leads": "https://example.com"}).encode(), headers={"Content-Type": "application/json"}, method="POST")
                    with urllib.request.urlopen(request) as response:
                        job_id = json.load(response)["id"]
                    for _ in range(100):
                        with urllib.request.urlopen(base + "/api/jobs/" + job_id) as response:
                            job = json.load(response)
                        if job["status"] == "completed":
                            break
                        time.sleep(0.01)
                    self.assertEqual(job["completed"], 1)
                    self.assertEqual(job["briefs"][0]["brief"]["overview"], "Example company")
                    with urllib.request.urlopen(base + "/api/jobs") as response:
                        self.assertEqual(json.load(response)[0]["id"], job_id)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
