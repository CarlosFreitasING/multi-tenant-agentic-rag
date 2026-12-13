import logging
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Generator, Protocol
from uuid import uuid4

import weaviate
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from weaviate.classes.config import Configure, DataType, Property, Tokenization, VectorDistances
from weaviate.classes.data import DataObject
from weaviate.classes.init import Auth
from weaviate.classes.query import Filter
from weaviate.exceptions import WeaviateBaseError

from app.config import (
    QDRANT_API_KEY,
    QDRANT_URL,
    VECTOR_DB_PROVIDER,
    WEAVIATE_API_KEY,
    WEAVIATE_URL,
)
from app.embeddings import VECTOR_SIZE

logger = logging.getLogger(__name__)
QDRANT_COLLECTION_NAME = "company_docs"
WEAVIATE_COLLECTION_NAME = "CompanyDocs"
PAGE_SIZE = 128


class VectorStoreError(Exception):
    pass


class VectorStoreConfigurationError(VectorStoreError):
    pass


@dataclass(frozen=True)
class StoredChunk:
    id: str
    tenant_id: str | None
    filename: str | None
    text: str | None
    vector_size: int | None


class VectorStore(Protocol):
    def collection_exists(self) -> bool: ...

    def store_chunks(
        self, chunks: list[str], vectors: list[list[float]], filename: str, tenant_id: str
    ) -> None: ...

    def search_chunks(self, vector: list[float], tenant_id: str, limit: int) -> list[StoredChunk]: ...

    def list_chunks(self, tenant_id: str) -> list[StoredChunk]: ...

    def delete_chunks(self, tenant_id: str, filename: str | None = None) -> None: ...

    def health(self) -> bool: ...

    def close(self) -> None: ...


class QdrantVectorStore:
    def __init__(self) -> None:
        self._client = QdrantClient(
            url=QDRANT_URL,
            api_key=QDRANT_API_KEY,
            timeout=10,
            check_compatibility=False,
        )

    def collection_exists(self) -> bool:
        return self._client.collection_exists(QDRANT_COLLECTION_NAME)

    def store_chunks(
        self, chunks: list[str], vectors: list[list[float]], filename: str, tenant_id: str
    ) -> None:
        if len(chunks) != len(vectors):
            raise VectorStoreError("La cantidad de fragmentos y vectores no coincide.")
        if not self.collection_exists():
            try:
                self._client.create_collection(
                    collection_name=QDRANT_COLLECTION_NAME,
                    vectors_config=models.VectorParams(
                        size=VECTOR_SIZE,
                        distance=models.Distance.COSINE,
                    ),
                )
            except UnexpectedResponse as exc:
                if exc.status_code != 409 or not self.collection_exists():
                    raise

        vector_config = self._client.get_collection(QDRANT_COLLECTION_NAME).config.params.vectors
        if not isinstance(vector_config, models.VectorParams) or (
            vector_config.size != VECTOR_SIZE or vector_config.distance != models.Distance.COSINE
        ):
            raise VectorStoreError("La colección de Qdrant tiene una configuración incompatible.")

        points = [
            models.PointStruct(
                id=str(uuid4()),
                vector=vector,
                payload={"text": chunk, "filename": filename, "tenant_id": tenant_id},
            )
            for chunk, vector in zip(chunks, vectors)
        ]
        self._client.upsert(collection_name=QDRANT_COLLECTION_NAME, points=points, wait=True)

    def search_chunks(self, vector: list[float], tenant_id: str, limit: int) -> list[StoredChunk]:
        results = self._client.query_points(
            collection_name=QDRANT_COLLECTION_NAME,
            query=vector,
            query_filter=_qdrant_filter(tenant_id),
            limit=limit,
            with_payload=True,
        )
        chunks = []
        for point in results.points:
            payload = point.payload if isinstance(point.payload, dict) else {}
            chunks.append(
                StoredChunk(
                    id=str(point.id),
                    tenant_id=payload.get("tenant_id"),
                    filename=payload.get("filename"),
                    text=payload.get("text"),
                    vector_size=None,
                )
            )
        return chunks

    def list_chunks(self, tenant_id: str) -> list[StoredChunk]:
        if not self.collection_exists():
            return []

        collection = self._client.get_collection(QDRANT_COLLECTION_NAME)
        vector_config = collection.config.params.vectors
        if not isinstance(vector_config, models.VectorParams):
            raise VectorStoreError("La colección de Qdrant usa vectores con nombre no compatibles.")
        if vector_config.size != VECTOR_SIZE:
            raise VectorStoreError("La colección de Qdrant tiene una dimensión de vector incompatible.")

        chunks = []
        offset = None
        while True:
            points, offset = self._client.scroll(
                collection_name=QDRANT_COLLECTION_NAME,
                scroll_filter=_qdrant_filter(tenant_id),
                limit=PAGE_SIZE,
                offset=offset,
                with_payload=["tenant_id", "filename", "text"],
                with_vectors=False,
            )
            for point in points:
                payload = point.payload if isinstance(point.payload, dict) else {}
                chunks.append(
                    StoredChunk(
                        id=str(point.id),
                        tenant_id=payload.get("tenant_id"),
                        filename=payload.get("filename"),
                        text=payload.get("text"),
                        vector_size=vector_config.size,
                    )
                )
            if offset is None:
                break
        return chunks

    def delete_chunks(self, tenant_id: str, filename: str | None = None) -> None:
        if self.collection_exists():
            self._client.delete(
                collection_name=QDRANT_COLLECTION_NAME,
                points_selector=models.FilterSelector(filter=_qdrant_filter(tenant_id, filename)),
                wait=True,
            )

    def health(self) -> bool:
        self._client.get_collections()
        return True

    def close(self) -> None:
        self._client.close()


class WeaviateVectorStore:
    def __init__(self) -> None:
        if not WEAVIATE_URL or not WEAVIATE_API_KEY:
            raise VectorStoreConfigurationError(
                "Faltan configurar WEAVIATE_URL y WEAVIATE_API_KEY."
            )
        self._client = weaviate.connect_to_weaviate_cloud(
            cluster_url=WEAVIATE_URL,
            auth_credentials=Auth.api_key(WEAVIATE_API_KEY),
        )

    def collection_exists(self) -> bool:
        return self._client.collections.exists(WEAVIATE_COLLECTION_NAME)

    def _ensure_collection(self) -> None:
        if self.collection_exists():
            return
        try:
            self._client.collections.create(
                name=WEAVIATE_COLLECTION_NAME,
                vector_config=Configure.Vectors.self_provided(
                    vector_index_config=Configure.VectorIndex.hfresh(
                        distance_metric=VectorDistances.COSINE
                    )
                ),
                properties=[
                    Property(name="text", data_type=DataType.TEXT),
                    Property(
                        name="filename",
                        data_type=DataType.TEXT,
                        tokenization=Tokenization.FIELD,
                    ),
                    Property(
                        name="tenant_id",
                        data_type=DataType.TEXT,
                        tokenization=Tokenization.FIELD,
                    ),
                ],
            )
        except WeaviateBaseError:
            if not self.collection_exists():
                raise

    def store_chunks(
        self, chunks: list[str], vectors: list[list[float]], filename: str, tenant_id: str
    ) -> None:
        if len(chunks) != len(vectors):
            raise VectorStoreError("La cantidad de fragmentos y vectores no coincide.")
        self._ensure_collection()
        collection = self._client.collections.use(WEAVIATE_COLLECTION_NAME)
        result = collection.data.insert_many(
            [
                DataObject(
                    properties={"text": chunk, "filename": filename, "tenant_id": tenant_id},
                    uuid=uuid4(),
                    vector=vector,
                )
                for chunk, vector in zip(chunks, vectors)
            ]
        )
        if result.has_errors:
            raise VectorStoreError("Weaviate no pudo guardar todos los fragmentos.")

    def search_chunks(self, vector: list[float], tenant_id: str, limit: int) -> list[StoredChunk]:
        collection = self._client.collections.use(WEAVIATE_COLLECTION_NAME)
        results = collection.query.near_vector(
            near_vector=vector,
            filters=Filter.by_property("tenant_id").equal(tenant_id),
            limit=limit,
            return_properties=["text", "filename", "tenant_id"],
        )
        return [
            _weaviate_chunk(obj)
            for obj in results.objects
        ]

    def list_chunks(self, tenant_id: str) -> list[StoredChunk]:
        if not self.collection_exists():
            return []
        collection = self._client.collections.use(WEAVIATE_COLLECTION_NAME)
        chunks = []
        after = None
        while True:
            page = collection.query.fetch_objects(
                after=after,
                filters=Filter.by_property("tenant_id").equal(tenant_id),
                limit=PAGE_SIZE,
                return_properties=["text", "filename", "tenant_id"],
            )
            chunks.extend(_weaviate_chunk(obj) for obj in page.objects)
            if len(page.objects) < PAGE_SIZE:
                break
            after = page.objects[-1].uuid
        return chunks

    def delete_chunks(self, tenant_id: str, filename: str | None = None) -> None:
        if not self.collection_exists():
            return
        filters = Filter.by_property("tenant_id").equal(tenant_id)
        if filename is not None:
            filters = filters & Filter.by_property("filename").equal(filename)
        result = self._client.collections.use(WEAVIATE_COLLECTION_NAME).data.delete_many(
            where=filters
        )
        if result.failed:
            raise VectorStoreError("Weaviate no pudo borrar todos los fragmentos.")

    def health(self) -> bool:
        return self._client.is_ready()

    def close(self) -> None:
        self._client.close()


def _qdrant_filter(tenant_id: str, filename: str | None = None) -> models.Filter:
    conditions = [
        models.FieldCondition(key="tenant_id", match=models.MatchValue(value=tenant_id))
    ]
    if filename is not None:
        conditions.append(
            models.FieldCondition(key="filename", match=models.MatchValue(value=filename))
        )
    return models.Filter(must=conditions)


def _weaviate_chunk(obj: object) -> StoredChunk:
    properties = getattr(obj, "properties", None)
    if not isinstance(properties, dict):
        properties = {}
    return StoredChunk(
        id=str(getattr(obj, "uuid", "")),
        tenant_id=properties.get("tenant_id"),
        filename=properties.get("filename"),
        text=properties.get("text"),
        vector_size=VECTOR_SIZE,
    )


@contextmanager
def vector_store() -> Generator[VectorStore, None, None]:
    if VECTOR_DB_PROVIDER not in {"qdrant", "weaviate"}:
        raise VectorStoreConfigurationError(
            "VECTOR_DB_PROVIDER debe ser 'qdrant' o 'weaviate'."
        )
    provider_name = "Qdrant" if VECTOR_DB_PROVIDER == "qdrant" else "Weaviate"
    try:
        store: VectorStore = (
            QdrantVectorStore() if VECTOR_DB_PROVIDER == "qdrant" else WeaviateVectorStore()
        )
    except VectorStoreError:
        raise
    except (
        ResponseHandlingException,
        UnexpectedResponse,
        WeaviateBaseError,
        OSError,
        TimeoutError,
    ) as exc:
        logger.warning("%s connection failed: %s", provider_name, type(exc).__name__)
        raise VectorStoreError(f"No se pudo conectar con {provider_name}.") from exc

    try:
        yield store
    except VectorStoreError:
        raise
    except (
        ResponseHandlingException,
        UnexpectedResponse,
        WeaviateBaseError,
        OSError,
        TimeoutError,
    ) as exc:
        logger.warning("%s operation failed: %s", provider_name, type(exc).__name__)
        raise VectorStoreError(f"No se pudo completar la operación en {provider_name}.") from exc
    finally:
        store.close()
