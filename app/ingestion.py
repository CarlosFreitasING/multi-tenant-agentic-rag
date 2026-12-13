import logging
from typing import BinaryIO

from google import genai
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.config import GEMINI_API_KEY
from app.embeddings import EmbeddingError, embed_text
from app.vector_store import VectorStoreError, vector_store

logger = logging.getLogger(__name__)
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
    try:
        with vector_store() as store:
            store.store_chunks(chunks, vectors, filename, tenant_id)
    except VectorStoreError as exc:
        raise IngestionServiceError(str(exc)) from exc


def ingest_pdf(file: BinaryIO, filename: str, tenant_id: str) -> int:
    chunks = extract_chunks(file)
    vectors = generate_embeddings(chunks, filename)
    store_chunks(chunks, vectors, filename, tenant_id)
    return len(chunks)
