"""Web integration tests; all Gemini calls are mocked."""
import io
import time
import unittest
import zipfile
from unittest.mock import patch

import fitz
from fastapi.testclient import TestClient
from app import web


def pdf_bytes():
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "Fictional Candidate")
        return doc.tobytes()


class BrowserTests(unittest.TestCase):
    def test_batch_and_isolated_downloads(self):
        with patch.object(web.config, "GEMINI_API_KEYS", ("test-key",)), \
             patch.object(web, "parse_cv", return_value={"candidate_name": "Fictional Candidate",
                         "source_file": "sample.pdf", "skills": ["Python"]}):
            client = TestClient(web.app)
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/static/app.js").status_code, 200)
            response = client.post("/api/jobs", files=[("files", ("sample.pdf", pdf_bytes(), "application/pdf"))],
                                   headers={"X-CV-Workspace": "1"}, data={"consent": "true"})
            self.assertEqual(response.status_code, 202, response.text)
            path = "/api/jobs/" + response.json()["id"]
            for _ in range(100):
                data = client.get(path).json()
                if data["state"] == "done":
                    break
                time.sleep(0.05)
            self.assertEqual(data["state"], "done")
            self.assertEqual(data["items"][0]["state"], "done", data)
            self.assertTrue(client.get(path + "/pdf/0").content.startswith(b"%PDF"))
            self.assertEqual(client.get(path + "/json").json()[0]["candidate_name"], "Fictional Candidate")
            with zipfile.ZipFile(io.BytesIO(client.get(path + "/zip").content)) as archive:
                self.assertIn("all_cvs.json", archive.namelist())
                self.assertEqual(len(archive.namelist()), 2)
            stranger = TestClient(web.app)
            stranger.get("/")
            self.assertEqual(stranger.get(path).status_code, 404)
            self.assertEqual(stranger.get(path + "/pdf/0").status_code, 404)
            self.assertEqual(client.delete(path, headers={"X-CV-Workspace": "1"}).status_code, 204)
            self.assertEqual(client.get(path).status_code, 404)

    def test_invalid_pdf_rejected(self):
        with patch.object(web.config, "GEMINI_API_KEYS", ("test-key",)):
            client = TestClient(web.app)
            client.get("/")
            response = client.post("/api/jobs", files=[("files", ("invalid.pdf", b"not a pdf", "application/pdf"))],
                                   headers={"X-CV-Workspace": "1"}, data={"consent": "true"})
            self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
