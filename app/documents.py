import logging

from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from app.config import QDRANT_URL
from app.embeddings import VECTOR_SIZE
from app.ingestion import COLLECTION_NAME

logger = logging.getLogger(__name__)


class DocumentServiceError(Exception):
    pass


def _document_filter(tenant_id: str, filename: str | None = None) -> models.Filter:
    conditions = [
        models.FieldCondition(key="tenant_id", match=models.MatchValue(value=tenant_id))
    ]
    if filename is not None:
        conditions.append(
            models.FieldCondition(key="filename", match=models.MatchValue(value=filename))
        )
    return models.Filter(must=conditions)


def list_documents(tenant_id: str) -> list[dict]:
    client = QdrantClient(url=QDRANT_URL, timeout=10, check_compatibility=False)
    try:
        if not client.collection_exists(COLLECTION_NAME):
            return []

        collection = client.get_collection(COLLECTION_NAME)
        vector_config = collection.config.params.vectors
        if not isinstance(vector_config, models.VectorParams):
            raise DocumentServiceError("La colección de Qdrant usa vectores con nombre no compatibles.")
        if vector_config.size != VECTOR_SIZE:
            raise DocumentServiceError("La colección de Qdrant tiene una dimensión de vector incompatible.")

        documents: dict[str, list[dict]] = {}
        offset = None
        while True:
            points, offset = client.scroll(
                collection_name=COLLECTION_NAME,
                scroll_filter=_document_filter(tenant_id),
                limit=128,
                offset=offset,
                with_payload=["tenant_id", "filename", "text"],
                with_vectors=False,
            )
            for point in points:
                payload = point.payload
                if not isinstance(payload, dict) or payload.get("tenant_id") != tenant_id:
                    raise DocumentServiceError("Qdrant devolvió un documento de otra empresa.")
                filename = payload.get("filename")
                text = payload.get("text")
                if not isinstance(filename, str) or not filename or not isinstance(text, str) or not text:
                    raise DocumentServiceError("Qdrant devolvió un documento incompleto.")
                documents.setdefault(filename, []).append({
                    "id": str(point.id),
                    "text": text,
                    "tenant_id": tenant_id,
                    "filename": filename,
                    "vector_size": vector_config.size,
                })
            if offset is None:
                break

        return [
            {"filename": filename, "chunks": chunks}
            for filename, chunks in sorted(documents.items())
        ]
    except (ResponseHandlingException, UnexpectedResponse, OSError) as exc:
        logger.warning("Qdrant document listing failed: %s", type(exc).__name__)
        raise DocumentServiceError("No se pudieron consultar los documentos en Qdrant.") from exc
    finally:
        client.close()


def delete_documents(tenant_id: str, filename: str | None = None) -> None:
    if filename is not None and not filename.strip():
        raise DocumentServiceError("El nombre del documento no puede estar vacío.")

    client = QdrantClient(url=QDRANT_URL, timeout=10, check_compatibility=False)
    try:
        if client.collection_exists(COLLECTION_NAME):
            client.delete(
                collection_name=COLLECTION_NAME,
                points_selector=models.FilterSelector(filter=_document_filter(tenant_id, filename)),
                wait=True,
            )
    except (ResponseHandlingException, UnexpectedResponse, OSError) as exc:
        logger.warning("Qdrant document deletion failed: %s", type(exc).__name__)
        raise DocumentServiceError("No se pudieron borrar los documentos en Qdrant.") from exc
    finally:
        client.close()
