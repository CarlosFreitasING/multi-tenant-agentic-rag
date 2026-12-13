import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException

from app.cache import get_cached_answer, invalidate_tenant_cache, store_cached_answer
from app.embeddings import VECTOR_SIZE
from app.vector_store import QDRANT_COLLECTION_NAME
from app.main import app


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.database = QdrantClient(":memory:")
        self.addCleanup(self.database.close)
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
                for tenant, filename, text in (
                    [("empresa_a", "repetido.pdf", f"Fragmento A {i}") for i in range(130)]
                    + [
                        ("empresa_a", "otro.pdf", "Otro documento A"),
                        ("empresa_b", "repetido.pdf", "Documento B privado"),
                    ]
                )
            ],
        )
        proxy = Mock(wraps=self.database)
        proxy.close = Mock()
        provider_patch = patch("app.vector_store.VECTOR_DB_PROVIDER", "qdrant")
        provider_patch.start()
        self.addCleanup(provider_patch.stop)
        client_patch = patch("app.vector_store.QdrantClient", return_value=proxy)
        client_patch.start()
        self.addCleanup(client_patch.stop)
        invalidate_patch = patch("app.main.invalidate_tenant_cache")
        self.invalidate = invalidate_patch.start()
        self.addCleanup(invalidate_patch.stop)
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_listing_paginates_and_groups_only_selected_tenant(self):
        response = self.client.get("/documents", headers={"X-Tenant-ID": "empresa_a"})
        self.assertEqual(response.status_code, 200)
        documents = {doc["filename"]: doc["chunks"] for doc in response.json()["documents"]}
        self.assertEqual(set(documents), {"otro.pdf", "repetido.pdf"})
        self.assertEqual(len(documents["repetido.pdf"]), 130)
        chunk = documents["otro.pdf"][0]
        self.assertEqual(chunk["text"], "Otro documento A")
        self.assertEqual(chunk["tenant_id"], "empresa_a")
        self.assertEqual(chunk["filename"], "otro.pdf")
        self.assertEqual(chunk["vector_size"], VECTOR_SIZE)
        self.assertTrue(all(isinstance(item["id"], str) and item["id"] for item in documents["repetido.pdf"]))
        self.assertNotIn("Documento B privado", response.text)

    def test_delete_file_removes_all_duplicates_only_from_selected_tenant(self):
        response = self.client.request(
            "DELETE", "/documents/file", headers={"X-Tenant-ID": "empresa_a"},
            json={"filename": "repetido.pdf"},
        )
        self.assertEqual(response.status_code, 200)
        a = self.client.get("/documents", headers={"X-Tenant-ID": "empresa_a"}).json()
        b = self.client.get("/documents", headers={"X-Tenant-ID": "empresa_b"}).json()
        self.assertEqual([doc["filename"] for doc in a["documents"]], ["otro.pdf"])
        self.assertEqual(b["documents"][0]["chunks"][0]["text"], "Documento B privado")
        self.assertEqual(b["documents"][0]["chunks"][0]["tenant_id"], "empresa_b")
        self.invalidate.assert_called_once_with("empresa_a")

    def test_clear_removes_only_selected_tenant(self):
        response = self.client.delete("/documents", headers={"X-Tenant-ID": "empresa_a"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.client.get("/documents", headers={"X-Tenant-ID": "empresa_a"}).json()["documents"],
            [],
        )
        b = self.client.get("/documents", headers={"X-Tenant-ID": "empresa_b"}).json()
        self.assertEqual(b["documents"][0]["chunks"][0]["text"], "Documento B privado")
        self.assertEqual(b["documents"][0]["chunks"][0]["tenant_id"], "empresa_b")
        self.invalidate.assert_called_once_with("empresa_a")

    def test_missing_tenant_or_filename_cannot_delete(self):
        self.assertEqual(self.client.delete("/documents").status_code, 422)
        for body in ({}, {"filename": ""}, {"filename": "  "}):
            response = self.client.request(
                "DELETE", "/documents/file", headers={"X-Tenant-ID": "empresa_a"}, json=body,
            )
            self.assertEqual(response.status_code, 422)
        self.invalidate.assert_not_called()
        self.assertEqual(self.database.count(QDRANT_COLLECTION_NAME).count, 132)

    def test_qdrant_failure_is_reported_and_cache_is_invalidated_after_delete_attempt(self):
        with patch("app.vector_store.QdrantClient") as qdrant:
            qdrant.return_value.collection_exists.side_effect = ResponseHandlingException(
                ConnectionError("offline")
            )
            listing = self.client.get("/documents", headers={"X-Tenant-ID": "empresa_a"})
            deletion = self.client.delete("/documents", headers={"X-Tenant-ID": "empresa_a"})
        self.assertEqual(listing.status_code, 503)
        self.assertEqual(deletion.status_code, 503)
        self.invalidate.assert_called_once_with("empresa_a")

    def test_missing_collection_is_empty(self):
        self.database.delete_collection(QDRANT_COLLECTION_NAME)
        response = self.client.get("/documents", headers={"X-Tenant-ID": "empresa_a"})
        self.assertEqual(response.json(), {"tenant_id": "empresa_a", "documents": []})

    def test_deletion_invalidates_both_roles_only_for_selected_tenant(self):
        class FakeRedis:
            def __init__(self):
                self.data = {}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def get(self, key):
                return self.data.get(key)

            def set(self, key, value, ex):
                self.data[key] = value

            def incr(self, key):
                self.data[key] = str(int(self.data.get(key, "0")) + 1)

        with patch("app.cache._redis_client", return_value=FakeRedis()), \
                patch("app.main.invalidate_tenant_cache", wraps=invalidate_tenant_cache):
            for tenant, role in (
                ("empresa_a", "user"), ("empresa_a", "admin"), ("empresa_b", "user")
            ):
                _, revision = get_cached_answer(tenant, "Pregunta", role)
                store_cached_answer(tenant, "Pregunta", revision, {"answer": "Anterior", "sources": []}, role)

            response = self.client.request(
                "DELETE", "/documents/file", headers={"X-Tenant-ID": "empresa_a"},
                json={"filename": "repetido.pdf"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(get_cached_answer("empresa_a", "Pregunta", "user")[0])
            self.assertIsNone(get_cached_answer("empresa_a", "Pregunta", "admin")[0])
            self.assertEqual(get_cached_answer("empresa_b", "Pregunta", "user")[0]["answer"], "Anterior")


if __name__ == "__main__":
    unittest.main()
