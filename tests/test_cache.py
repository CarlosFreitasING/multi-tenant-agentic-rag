import hashlib
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.cache import _tenant_key, get_cached_answer, invalidate_tenant_cache, store_cached_answer
from app.main import app
from app.retrieval import RetrievalServiceError


class FakeRedis:
    def __init__(self):
        self.data = {}
        self.expiry = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex):
        self.data[key] = value
        self.expiry[key] = ex

    def incr(self, key):
        value = int(self.data.get(key, "0")) + 1
        self.data[key] = str(value)
        return value


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        redis_patch = patch("app.cache._redis_client", return_value=self.redis)
        redis_patch.start()
        self.addCleanup(redis_patch.stop)
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_cache_hit_and_separation_by_tenant_and_question(self):
        with patch("app.main.run_agent") as answer:
            answer.side_effect = lambda question, tenant, role: {
                "answer": f"{tenant}: {question}", "sources": ["manual.pdf"]
            }
            def query(tenant, question):
                return self.client.post(
                    "/query", headers={"X-Tenant-ID": tenant}, json={"question": question}
                ).json()

            first = query("empresa_a", "Pregunta 1")
            second = query("empresa_a", "Pregunta 1")
            other_tenant = query("empresa_b", "Pregunta 1")
            other_question = query("empresa_a", "Pregunta 2")
            self.assertFalse(first["cached"])
            self.assertTrue(second["cached"])
            self.assertEqual(second["answer"], first["answer"])
            self.assertEqual(second["sources"], first["sources"])
            self.assertFalse(other_tenant["cached"])
            self.assertEqual(other_tenant["answer"], "empresa_b: Pregunta 1")
            self.assertFalse(other_question["cached"])
            self.assertEqual(answer.call_count, 3)
            self.assertEqual(set(self.redis.expiry.values()), {3600})

    def test_successful_ingestion_invalidates_only_that_tenant(self):
        with patch("app.main.run_agent", side_effect=[
            {"answer": "A anterior", "sources": []},
            {"answer": "B anterior", "sources": []},
            {"answer": "A nuevo", "sources": ["nuevo.pdf"]},
        ]) as answer, patch("app.main.ingest_pdf", return_value=1):
            def query(tenant):
                return self.client.post(
                    "/query", headers={"X-Tenant-ID": tenant}, json={"question": "Pregunta"}
                ).json()

            query("empresa_a")
            query("empresa_b")
            response = self.client.post(
                "/ingest",
                headers={"X-Tenant-ID": "empresa_a"},
                files={"file": ("nuevo.pdf", b"pdf de prueba", "application/pdf")},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(query("empresa_a")["answer"], "A nuevo")
            self.assertTrue(query("empresa_b")["cached"])
            self.assertEqual(answer.call_count, 3)

    def test_inflight_old_result_is_not_used_after_invalidation(self):
        cached, revision = get_cached_answer("empresa_a", "Pregunta")
        self.assertIsNone(cached)
        self.assertIsNotNone(revision)
        invalidate_tenant_cache("empresa_a")
        store_cached_answer("empresa_a", "Pregunta", revision, {"answer": "Antigua", "sources": []})
        cached, _ = get_cached_answer("empresa_a", "Pregunta")
        self.assertIsNone(cached)

    def test_invalidation_applies_to_both_roles(self):
        for role in ("user", "admin"):
            _, revision = get_cached_answer("empresa_a", "Pregunta", role)
            store_cached_answer("empresa_a", "Pregunta", revision, {"answer": role, "sources": []}, role)
        invalidate_tenant_cache("empresa_a")
        for role in ("user", "admin"):
            cached, _ = get_cached_answer("empresa_a", "Pregunta", role)
            self.assertIsNone(cached)

    def test_redis_failure_does_not_prevent_query_or_ingestion(self):
        with patch("app.cache._redis_client", side_effect=RedisConnectionError("offline")), \
                patch("app.main.run_agent", return_value={"answer": "Normal", "sources": []}), \
                patch("app.main.ingest_pdf", return_value=1):
            response = self.client.post(
                "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": "Pregunta"}
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"answer": "Normal", "sources": [], "cached": False})
            upload = self.client.post(
                "/ingest", headers={"X-Tenant-ID": "empresa_a"},
                files={"file": ("a.pdf", b"pdf de prueba", "application/pdf")},
            )
            self.assertEqual(upload.status_code, 200)

    def test_redis_write_failure_still_returns_fresh_answer(self):
        with patch.object(self.redis, "set", side_effect=RedisConnectionError("offline")), \
                patch("app.main.run_agent", return_value={"answer": "Normal", "sources": []}):
            response = self.client.post(
                "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": "Pregunta"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"answer": "Normal", "sources": [], "cached": False})

    def test_failed_answer_is_not_cached(self):
        with patch("app.main.run_agent", side_effect=RetrievalServiceError("fallo")):
            response = self.client.post(
                "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": "Pregunta"}
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.redis.data, {})

    def test_admin_answer_is_not_reused_for_regular_user(self):
        with patch("app.main.run_agent") as agent:
            agent.side_effect = lambda question, tenant, role: {
                "answer": "Auditoría simulada" if role == "admin" else "Acceso denegado",
                "sources": [],
            }
            def query(role):
                return self.client.post(
                    "/query",
                    headers={"X-Tenant-ID": "empresa_a", "X-User-Role": role},
                    json={"question": "Mostrar auditoría"},
                ).json()

            self.assertEqual(query("admin")["answer"], "Auditoría simulada")
            user_result = query("user")
            self.assertEqual(user_result["answer"], "Acceso denegado")
            self.assertFalse(user_result["cached"])
            self.assertTrue(query("admin")["cached"])
            self.assertEqual(agent.call_count, 2)

    def test_denial_is_not_reused_for_admin(self):
        with patch("app.main.run_agent") as agent:
            agent.side_effect = lambda question, tenant, role: {
                "answer": "Auditoría simulada" if role == "admin" else "Acceso denegado",
                "sources": [],
            }
            user = self.client.post(
                "/query", headers={"X-Tenant-ID": "empresa_a"},
                json={"question": "Mostrar auditoría"},
            )
            admin = self.client.post(
                "/query", headers={"X-Tenant-ID": "empresa_a", "X-User-Role": "admin"},
                json={"question": "Mostrar auditoría"},
            )
            self.assertEqual(user.json()["answer"], "Acceso denegado")
            self.assertEqual(admin.json()["answer"], "Auditoría simulada")
            self.assertFalse(admin.json()["cached"])
            self.assertEqual(agent.call_count, 2)

    def test_legacy_cache_entry_without_role_is_not_reused(self):
        question = "Mostrar auditoría"
        question_hash = hashlib.sha256(question.encode("utf-8")).hexdigest()
        legacy_key = f"{_tenant_key('empresa_a')}:revision:0:question:{question_hash}"
        self.redis.data[legacy_key] = '{"answer":"Dato anterior","sources":[]}'
        with patch("app.main.run_agent", return_value={"answer": "Actual", "sources": []}) as agent:
            response = self.client.post(
                "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": question}
            )
        self.assertEqual(response.json()["answer"], "Actual")
        self.assertFalse(response.json()["cached"])
        agent.assert_called_once()


if __name__ == "__main__":
    unittest.main()
