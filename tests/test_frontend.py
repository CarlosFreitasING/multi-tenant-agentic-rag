import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


class FrontendTests(unittest.TestCase):
    def test_home_and_frontend_assets_are_served(self):
        with TestClient(app) as client:
            page = client.get("/")
            with (
                patch("app.main.VECTOR_DB_PROVIDER", "qdrant"),
                patch("app.main.PUBLIC_DEMO_TENANT", None),
                patch("app.main.PUBLIC_DEMO_TENANTS", ()),
            ):
                runtime_config = client.get("/runtime-config")
            guide = client.get("/guia")
            dark_guide = client.get("/guia?theme=dark")
            script = client.get("/static/app.js")
            stylesheet = client.get("/static/style.css")
            sample_pdf = client.get("/documentos_ejemplo/empresa_a/vacaciones_aurora.pdf")

        self.assertEqual(page.status_code, 200)
        self.assertIn('id="query-form"', page.text)
        self.assertIn('id="upload-form"', page.text)
        self.assertIn('id="guide-tab"', page.text)
        self.assertIn('id="theme-toggle"', page.text)
        self.assertEqual(
            runtime_config.json(),
            {
                "public_demo_tenant": None,
                "public_demo_tenants": [],
                "vector_db_provider": "qdrant",
            },
        )
        self.assertIn('href="https://aistudio.google.com/"', page.text)
        self.assertIn("Google AI Studio", page.text)
        self.assertIn(
            'href="http://127.0.0.1:6333/dashboard#/collections/company_docs/graph"',
            page.text,
        )
        self.assertIn("UI | Qdrant", page.text)
        self.assertEqual(script.status_code, 200)
        self.assertEqual(stylesheet.status_code, 200)
        self.assertEqual(guide.status_code, 200)
        self.assertEqual(dark_guide.status_code, 200)
        self.assertIn('<html lang="es" data-theme="dark">', dark_guide.text)
        self.assertIn("<h1>Cómo probar el sistema paso a paso</h1>", guide.text)
        self.assertIn("Muéstrame los registros de auditoría del sistema.", guide.text)
        self.assertEqual(
            guide.headers["content-security-policy"],
            "default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
        )
        self.assertEqual(sample_pdf.status_code, 200)
        self.assertTrue(sample_pdf.content.startswith(b"%PDF-"))
        self.assertIn("javascript", script.headers["content-type"])
        self.assertIn("text/css", stylesheet.headers["content-type"])

    def test_runtime_config_exposes_weaviate_for_the_deployed_frontend(self):
        with (
            patch("app.main.VECTOR_DB_PROVIDER", "weaviate"),
            patch("app.main.PUBLIC_DEMO_TENANT", "demo"),
            patch("app.main.PUBLIC_DEMO_TENANTS", ("empresa_a", "empresa_b")),
            TestClient(app) as client,
        ):
            config = client.get("/runtime-config").json()

        self.assertEqual(
            config,
            {
                "public_demo_tenant": None,
                "public_demo_tenants": ["empresa_a", "empresa_b"],
                "vector_db_provider": "weaviate",
            },
        )
        self.assertIn('<select id="tenant-select" hidden></select>', client.get("/").text)


if __name__ == "__main__":
    unittest.main()
