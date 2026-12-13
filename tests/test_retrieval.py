import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from qdrant_client import QdrantClient, models

from app.embeddings import VECTOR_SIZE
from app.vector_store import QDRANT_COLLECTION_NAME
from app.main import app
from app.retrieval import NO_CONTEXT_ANSWER, answer_question


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        cache_patch = patch("app.main.get_cached_answer", return_value=(None, None))
        cache_patch.start()
        self.addCleanup(cache_patch.stop)
        agent_patch = patch(
            "app.main.run_agent",
            side_effect=lambda question, tenant, role: answer_question(question, tenant),
        )
        agent_patch.start()
        self.addCleanup(agent_patch.stop)
        self.database = QdrantClient(":memory:")
        self.database.create_collection(
            QDRANT_COLLECTION_NAME,
            vectors_config=models.VectorParams(size=VECTOR_SIZE, distance=models.Distance.COSINE),
        )
        self.database.upsert(
            collection_name=QDRANT_COLLECTION_NAME,
            points=[
                models.PointStruct(
                    id=str(uuid4()),
                    vector=[1.0] + [0.0] * (VECTOR_SIZE - 1),
                    payload={"tenant_id": tenant, "filename": filename, "text": text},
                )
                for tenant, filename, text in [
                    ("empresa_a", "a.pdf", "Contenido empresa A"),
                    ("empresa_b", "b.pdf", "Contenido privado empresa B"),
                ]
            ],
        )
        proxy = Mock(wraps=self.database)
        proxy.close = Mock()
        self.qdrant_patch = patch("app.vector_store.QdrantClient", return_value=proxy)
        self.provider_patch = patch("app.vector_store.VECTOR_DB_PROVIDER", "qdrant")
        self.key_patch = patch("app.retrieval.GEMINI_API_KEY", "test-key")
        self.gemini_patch = patch("app.retrieval.genai.Client")
        self.qdrant_patch.start()
        self.provider_patch.start()
        self.key_patch.start()
        gemini = self.gemini_patch.start()
        self.models = gemini.return_value.__enter__.return_value.models
        self.models.embed_content.return_value = SimpleNamespace(
            embeddings=[SimpleNamespace(values=[1.0] + [0.0] * (VECTOR_SIZE - 1))]
        )
        self.models.generate_content.return_value = SimpleNamespace(text="Respuesta desde a.pdf")
        self.client = TestClient(app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.gemini_patch.stop()
        self.key_patch.stop()
        self.provider_patch.stop()
        self.qdrant_patch.stop()
        self.database.close()

    def test_only_requested_tenant_reaches_gemini_and_sources(self):
        response = self.client.post(
            "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": "Pregunta A"}
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["sources"], ["a.pdf"])
        self.assertIn("Fuentes consultadas: a.pdf", response.json()["answer"])
        sent = json.loads(self.models.generate_content.call_args.kwargs["contents"])
        self.assertEqual(sent["documents"], [{"filename": "a.pdf", "text": "Contenido empresa A"}])
        self.assertNotIn("empresa B", json.dumps(sent))
        self.assertEqual(
            self.models.embed_content.call_args.kwargs["contents"],
            "task: question answering | query: Pregunta A",
        )

    def test_empty_tenant_has_no_context_and_does_not_generate_answer(self):
        response = self.client.post(
            "/query", headers={"X-Tenant-ID": "empresa_c"}, json={"question": "Pregunta"}
        )
        self.assertEqual(response.json(), {"answer": NO_CONTEXT_ANSWER, "sources": [], "cached": False})
        self.models.generate_content.assert_not_called()

    def test_other_tenant_sees_only_its_own_document(self):
        response = self.client.post(
            "/query", headers={"X-Tenant-ID": "empresa_b"}, json={"question": "Pregunta B"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["sources"], ["b.pdf"])
        sent = json.loads(self.models.generate_content.call_args.kwargs["contents"])
        self.assertEqual(sent["documents"], [{"filename": "b.pdf", "text": "Contenido privado empresa B"}])

    def test_search_returns_at_most_four_fragments(self):
        self.database.upsert(
            collection_name=QDRANT_COLLECTION_NAME,
            points=[
                models.PointStruct(
                    id=str(uuid4()),
                    vector=[1.0] + [0.0] * (VECTOR_SIZE - 1),
                    payload={"tenant_id": "empresa_a", "filename": f"{index}.pdf", "text": "Contenido"},
                )
                for index in range(6)
            ],
        )
        response = self.client.post(
            "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": "Pregunta"}
        )
        self.assertEqual(response.status_code, 200)
        sent = json.loads(self.models.generate_content.call_args.kwargs["contents"])
        self.assertEqual(len(sent["documents"]), 4)
        self.assertEqual(len(response.json()["sources"]), 4)

    def test_missing_collection_returns_no_context_without_calling_gemini(self):
        with patch("app.vector_store.QDRANT_COLLECTION_NAME", "nonexistent_collection"):
            response = self.client.post(
                "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": "Pregunta"}
            )
        self.assertEqual(response.json(), {"answer": NO_CONTEXT_ANSWER, "sources": [], "cached": False})
        self.models.embed_content.assert_not_called()
        self.models.generate_content.assert_not_called()

    def test_unexpected_foreign_tenant_is_rejected(self):
        foreign = SimpleNamespace(payload={
            "tenant_id": "empresa_b", "filename": "b.pdf", "text": "Contenido privado"
        }, id=str(uuid4()))
        with patch.object(self.database, "query_points", return_value=SimpleNamespace(points=[foreign])):
            response = self.client.post(
                "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": "Pregunta"}
            )
        self.assertEqual(response.status_code, 503)
        self.models.generate_content.assert_not_called()

    def test_missing_or_blank_tenant_and_question_are_rejected(self):
        self.assertEqual(self.client.post("/query", json={"question": "Pregunta"}).status_code, 422)
        self.assertEqual(
            self.client.post("/query", headers={"X-Tenant-ID": " "}, json={"question": "Pregunta"}).status_code,
            422,
        )
        self.assertEqual(
            self.client.post("/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": " "}).status_code,
            422,
        )
        self.models.embed_content.assert_not_called()

    def test_invalid_embedding_returns_error_without_generating(self):
        self.models.embed_content.return_value = SimpleNamespace(
            embeddings=[SimpleNamespace(values=[1.0])]
        )
        response = self.client.post(
            "/query", headers={"X-Tenant-ID": "empresa_a"}, json={"question": "Pregunta"}
        )
        self.assertEqual(response.status_code, 503)
        self.models.generate_content.assert_not_called()


if __name__ == "__main__":
    unittest.main()
