import unittest

from fastapi.testclient import TestClient

from app.main import app


class FrontendTests(unittest.TestCase):
    def test_home_and_frontend_assets_are_served(self):
        with TestClient(app) as client:
            page = client.get("/")
            script = client.get("/static/app.js")
            stylesheet = client.get("/static/style.css")

        self.assertEqual(page.status_code, 200)
        self.assertIn('id="query-form"', page.text)
        self.assertIn('id="upload-form"', page.text)
        self.assertIn(
            'href="http://127.0.0.1:6333/dashboard#/collections/company_docs/graph"',
            page.text,
        )
        self.assertIn("UI | Qdrant", page.text)
        self.assertEqual(script.status_code, 200)
        self.assertEqual(stylesheet.status_code, 200)
        self.assertIn("javascript", script.headers["content-type"])
        self.assertIn("text/css", stylesheet.headers["content-type"])


if __name__ == "__main__":
    unittest.main()
