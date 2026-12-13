import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.agent import AgentServiceError, DENIED_MESSAGE, SIMULATED_AUDIT, get_system_audit
from app.main import app


class AgentTests(unittest.TestCase):
    def setUp(self):
        cache_patch = patch("app.main.get_cached_answer", return_value=(None, None))
        key_patch = patch("app.agent.GEMINI_API_KEY", "test-key")
        gemini_patch = patch("app.agent.genai.Client")
        cache_patch.start()
        key_patch.start()
        gemini = gemini_patch.start()
        self.addCleanup(cache_patch.stop)
        self.addCleanup(key_patch.stop)
        self.addCleanup(gemini_patch.stop)
        self.models = gemini.return_value.__enter__.return_value.models
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def select(self, tool, args=None):
        self.models.generate_content.return_value = SimpleNamespace(
            function_calls=[SimpleNamespace(name=tool, args=args or {})]
        )

    def test_regular_user_and_missing_role_cannot_access_audit(self):
        self.select("get_system_audit", {"user_role": "admin"})
        for headers in (
            {"X-Tenant-ID": "empresa_a"},
            {"X-Tenant-ID": "empresa_a", "X-User-Role": "user"},
        ):
            response = self.client.post("/query", headers=headers, json={"question": "Ver auditoría"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"answer": DENIED_MESSAGE, "sources": [], "cached": False})
            self.assertNotIn(SIMULATED_AUDIT, response.text)

    def test_admin_can_access_simulated_audit(self):
        self.select("get_system_audit")
        response = self.client.post(
            "/query", headers={"X-Tenant-ID": "empresa_a", "X-User-Role": "admin"},
            json={"question": "Ver auditoría"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], SIMULATED_AUDIT)

    def test_audit_tool_rejects_non_admin_even_if_called_directly(self):
        with self.assertRaises(AgentServiceError):
            get_system_audit({"question": "auditoría", "tenant_id": "empresa_a", "user_role": "user"})

    def test_search_uses_trusted_question_and_tenant_not_model_arguments(self):
        self.select("search_docs", {"tenant_id": "empresa_b", "question": "otra"})
        with patch("app.agent.answer_question", return_value={"answer": "Resultado", "sources": ["a.pdf"]}) as search:
            response = self.client.post(
                "/query", headers={"X-Tenant-ID": "empresa_a"},
                json={"question": "¿Qué dice el documento?"},
            )
        self.assertEqual(response.status_code, 200)
        search.assert_called_once_with("¿Qué dice el documento?", "empresa_a")
        self.assertEqual(response.json()["sources"], ["a.pdf"])

    def test_public_demo_uses_fixed_tenant_even_if_header_is_changed_or_missing(self):
        answer = {"answer": "Resultado", "sources": []}
        with (
            patch("app.main.PUBLIC_DEMO_TENANT", "demo"),
            patch("app.main.PUBLIC_DEMO_TENANTS", ()),
            patch("app.main.run_agent", return_value=answer) as run_agent,
        ):
            for headers in ({"X-Tenant-ID": "empresa_a"}, {}):
                response = self.client.post(
                    "/query",
                    headers=headers,
                    json={"question": "Pregunta"},
                )
                self.assertEqual(response.status_code, 200, response.text)
                run_agent.assert_called_with("Pregunta", "demo", "user")

    def test_public_demo_selector_only_allows_configured_tenants(self):
        answer = {"answer": "Resultado", "sources": []}
        with (
            patch("app.main.PUBLIC_DEMO_TENANT", "demo"),
            patch("app.main.PUBLIC_DEMO_TENANTS", ("empresa_a", "empresa_b")),
            patch("app.main.run_agent", return_value=answer) as run_agent,
        ):
            allowed = self.client.post(
                "/query",
                headers={"X-Tenant-ID": "empresa_b"},
                json={"question": "Pregunta"},
            )
            denied = self.client.post(
                "/query",
                headers={"X-Tenant-ID": "empresa_c"},
                json={"question": "Pregunta"},
            )

        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertEqual(denied.status_code, 403)
        run_agent.assert_called_once_with("Pregunta", "empresa_b", "user")

    def test_invalid_tool_or_routing_failure_returns_503(self):
        self.select("unknown_tool")
        response = self.client.post(
            "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": "Pregunta"}
        )
        self.assertEqual(response.status_code, 503)
        self.models.generate_content.side_effect = httpx.ConnectError("offline")
        response = self.client.post(
            "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": "Pregunta"}
        )
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
