import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from weaviate.classes.config import DataType, Tokenization
from weaviate.classes.config import VectorDistances
from weaviate.classes.query import Filter

from app.embeddings import VECTOR_SIZE
from app.vector_store import (
    PAGE_SIZE,
    WEAVIATE_COLLECTION_NAME,
    VectorStoreConfigurationError,
    VectorStoreError,
    vector_store,
)


class WeaviateVectorStoreTests(unittest.TestCase):
    def _weaviate_patches(self, client):
        return (
            patch("app.vector_store.VECTOR_DB_PROVIDER", "weaviate"),
            patch("app.vector_store.WEAVIATE_URL", "https://weaviate.example"),
            patch("app.vector_store.WEAVIATE_API_KEY", "weaviate-test-key"),
            patch("app.vector_store.weaviate.connect_to_weaviate_cloud", return_value=client),
        )

    def test_ingestion_creates_collection_and_saves_gemini_vectors(self):
        client = Mock()
        client.collections.exists.return_value = False
        collection = client.collections.use.return_value
        collection.data.insert_many.return_value = SimpleNamespace(has_errors=False)
        vector = [0.25] * VECTOR_SIZE
        provider, url, api_key, connect_patch = self._weaviate_patches(client)

        with (
            provider,
            url,
            api_key,
            connect_patch as connect,
            vector_store() as store,
        ):
            store.store_chunks(["fragmento"], [vector], "demo.pdf", "empresa_a")

        connect.assert_called_once()
        create = client.collections.create.call_args.kwargs
        self.assertEqual(create["name"], WEAVIATE_COLLECTION_NAME)
        vector_index_config = create["vector_config"].vectorIndexConfig
        self.assertEqual(type(vector_index_config).__name__, "VectorIndexConfigHFreshCreate")
        self.assertEqual(vector_index_config.distance, VectorDistances.COSINE)
        filename_property, tenant_property = create["properties"][1:]
        self.assertEqual(filename_property.dataType, DataType.TEXT)
        self.assertEqual(filename_property.tokenization, Tokenization.FIELD)
        self.assertEqual(tenant_property.tokenization, Tokenization.FIELD)
        inserted = collection.data.insert_many.call_args.args[0][0]
        self.assertEqual(inserted.properties, {
            "text": "fragmento",
            "filename": "demo.pdf",
            "tenant_id": "empresa_a",
        })
        self.assertEqual(inserted.vector, vector)
        client.close.assert_called_once()

    def test_search_is_filtered_to_the_requested_tenant(self):
        client = Mock()
        obj = SimpleNamespace(
            uuid=uuid4(),
            properties={"tenant_id": "empresa_a", "filename": "demo.pdf", "text": "fragmento"},
        )
        collection = client.collections.use.return_value
        collection.query.near_vector.return_value = SimpleNamespace(objects=[obj])
        provider, url, api_key, connect = self._weaviate_patches(client)

        with (
            provider,
            url,
            api_key,
            connect,
            vector_store() as store,
        ):
            chunks = store.search_chunks([0.5] * VECTOR_SIZE, "empresa_a", limit=4)

        query = collection.query.near_vector.call_args.kwargs
        self.assertEqual(query["filters"], Filter.by_property("tenant_id").equal("empresa_a"))
        self.assertEqual(query["limit"], 4)
        self.assertEqual(chunks[0].tenant_id, "empresa_a")
        self.assertEqual(chunks[0].text, "fragmento")

    def test_listing_paginates_using_the_last_object_uuid(self):
        client = Mock()
        collection = client.collections.use.return_value
        first_page = [
            SimpleNamespace(
                uuid=uuid4(),
                properties={"tenant_id": "empresa_a", "filename": "demo.pdf", "text": str(index)},
            )
            for index in range(PAGE_SIZE)
        ]
        last_page = [
            SimpleNamespace(
                uuid=uuid4(),
                properties={"tenant_id": "empresa_a", "filename": "demo.pdf", "text": "último"},
            )
        ]
        collection.query.fetch_objects.side_effect = [
            SimpleNamespace(objects=first_page),
            SimpleNamespace(objects=last_page),
        ]
        client.collections.exists.return_value = True
        provider, url, api_key, connect = self._weaviate_patches(client)

        with (
            provider,
            url,
            api_key,
            connect,
            vector_store() as store,
        ):
            chunks = store.list_chunks("empresa_a")

        self.assertEqual(len(chunks), PAGE_SIZE + 1)
        self.assertEqual(collection.query.fetch_objects.call_count, 2)
        second_page = collection.query.fetch_objects.call_args_list[1].kwargs
        self.assertEqual(second_page["after"], first_page[-1].uuid)
        self.assertEqual(
            second_page["filters"],
            Filter.by_property("tenant_id").equal("empresa_a"),
        )

    def test_partial_batch_failure_is_not_reported_as_success(self):
        client = Mock()
        client.collections.exists.return_value = True
        client.collections.use.return_value.data.insert_many.return_value = SimpleNamespace(
            has_errors=True
        )
        provider, url, api_key, connect = self._weaviate_patches(client)

        with (
            provider,
            url,
            api_key,
            connect,
            self.assertRaises(VectorStoreError),
            vector_store() as store,
        ):
            store.store_chunks(["fragmento"], [[0.1] * VECTOR_SIZE], "demo.pdf", "empresa_a")

        client.close.assert_called_once()

    def test_file_deletion_requires_both_tenant_and_filename_filters(self):
        client = Mock()
        client.collections.exists.return_value = True
        client.collections.use.return_value.data.delete_many.return_value = SimpleNamespace(failed=0)
        provider, url, api_key, connect = self._weaviate_patches(client)

        with (
            provider,
            url,
            api_key,
            connect,
            vector_store() as store,
        ):
            store.delete_chunks("empresa_a", "demo.pdf")

        filters = client.collections.use.return_value.data.delete_many.call_args.kwargs["where"]
        self.assertEqual(
            [(item.target, item.value) for item in filters.filters],
            [("tenant_id", "empresa_a"), ("filename", "demo.pdf")],
        )

    def test_missing_credentials_fail_before_connecting(self):
        with (
            patch("app.vector_store.VECTOR_DB_PROVIDER", "weaviate"),
            patch("app.vector_store.WEAVIATE_URL", None),
            patch("app.vector_store.WEAVIATE_API_KEY", None),
            patch("app.vector_store.weaviate.connect_to_weaviate_cloud") as connect,
            self.assertRaises(VectorStoreConfigurationError),
            vector_store(),
        ):
            pass

        connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
