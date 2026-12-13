import logging
from typing import BinaryIO
from uuid import uuid4

from google import genai
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from app.config import GEMINI_API_KEY, QDRANT_URL
from app.embeddings import EmbeddingError, VECTOR_SIZE, embed_text

logger = logging.getLogger(__name__)
COLLECTION_NAME = "company_docs"
CHUNK_SIZE = 500
CHUNK_OVERLAP = 50


class InvalidDocumentError(ValueError):
    pass


class IngestionServiceError(Exception):
    pass


def extract_chunks(file: BinaryIO) -> list[str]:
    try:
        reader = PdfReader(file)
        if reader.is_encrypted:
            raise InvalidDocumentError("El PDF está protegido con contraseña.")
        text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    except (PdfReadError, ValueError) as exc:
        if isinstance(exc, InvalidDocumentError):
            raise
        raise InvalidDocumentError("El archivo no es un PDF válido.") from exc

    if not text:
        raise InvalidDocumentError("El PDF no contiene texto extraíble.")

    chunks = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - CHUNK_OVERLAP
    return chunks


def generate_embeddings(chunks: list[str], filename: str) -> list[list[float]]:
    if not GEMINI_API_KEY:
        raise IngestionServiceError("Falta configurar GEMINI_API_KEY.")

    vectors = []
    try:
        with genai.Client(api_key=GEMINI_API_KEY) as client:
            for chunk in chunks:
                vectors.append(embed_text(client, f"title: {filename} | text: {chunk}"))
    except EmbeddingError as exc:
        raise IngestionServiceError(str(exc)) from exc
    return vectors


def store_chunks(chunks: list[str], vectors: list[list[float]], filename: str, tenant_id: str) -> None:
    client = QdrantClient(url=QDRANT_URL, timeout=10, check_compatibility=False)
    try:
        if not client.collection_exists(COLLECTION_NAME):
            try:
                client.create_collection(
                    collection_name=COLLECTION_NAME,
                    vectors_config=models.VectorParams(size=VECTOR_SIZE, distance=models.Distance.COSINE),
                )
            except UnexpectedResponse as exc:
                if exc.status_code != 409 or not client.collection_exists(COLLECTION_NAME):
                    raise

        vector_config = client.get_collection(COLLECTION_NAME).config.params.vectors
        if not isinstance(vector_config, models.VectorParams) or (
            vector_config.size != VECTOR_SIZE or vector_config.distance != models.Distance.COSINE
        ):
            raise IngestionServiceError("La colección de Qdrant tiene una configuración incompatible.")

        points = [
            models.PointStruct(
                id=str(uuid4()),
                vector=vector,
                payload={"text": chunk, "filename": filename, "tenant_id": tenant_id},
            )
            for chunk, vector in zip(chunks, vectors)
        ]
        client.upsert(collection_name=COLLECTION_NAME, points=points, wait=True)
    except (ResponseHandlingException, UnexpectedResponse, OSError) as exc:
        logger.warning("Qdrant ingestion failed: %s", type(exc).__name__)
        raise IngestionServiceError("No se pudieron guardar los vectores en Qdrant.") from exc
    finally:
        client.close()


def ingest_pdf(file: BinaryIO, filename: str, tenant_id: str) -> int:
    chunks = extract_chunks(file)
    vectors = generate_embeddings(chunks, filename)
    store_chunks(chunks, vectors, filename, tenant_id)
    return len(chunks)
