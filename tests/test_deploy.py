import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import web


class DeploymentTests(unittest.TestCase):
    def test_password_protects_pages_and_api_but_not_health(self):
        with patch.object(web, "WEB_PASSWORD", "a-strong-demo-password"), patch.object(web, "WEB_USERNAME", "demo"):
            client = TestClient(web.app)
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/").status_code, 401)
            self.assertEqual(client.get("/api/config").status_code, 401)
            self.assertEqual(client.get("/static/app.js").status_code, 401)
            self.assertEqual(client.get("/", auth=("demo", "wrong")).status_code, 401)
            self.assertEqual(client.get("/", auth=("demo", "a-strong-demo-password")).status_code, 200)
            self.assertEqual(client.get("/api/config", auth=("demo", "a-strong-demo-password")).status_code, 200)

    def test_large_request_rejected_before_parsing(self):
        client = TestClient(web.app)
        response = client.post("/api/jobs", content=b"fake", headers={"Content-Length": str(web.MAX_BATCH_BYTES + 2 * 1024 * 1024)})
        self.assertEqual(response.status_code, 413)

    def test_secure_cookie_on_cloud(self):
        with patch.object(web, "CLOUD", True):
            response = TestClient(web.app, base_url="https://testserver").get("/")
            self.assertIn("Secure", response.headers["set-cookie"])
            self.assertIn("HttpOnly", response.headers["set-cookie"])


if __name__ == "__main__":
    unittest.main()
