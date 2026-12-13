import logging

import httpx
from google import genai
from google.genai import errors, types

logger = logging.getLogger(__name__)
EMBEDDING_MODEL = "gemini-embedding-2"
VECTOR_SIZE = 768


class EmbeddingError(Exception):
    pass


def embed_text(client: genai.Client, text: str) -> list[float]:
    try:
        result = client.models.embed_content(
            model=EMBEDDING_MODEL,
            contents=text,
            config=types.EmbedContentConfig(output_dimensionality=VECTOR_SIZE),
        )
    except (errors.APIError, httpx.HTTPError) as exc:
        logger.warning("Gemini embedding failed: %s", type(exc).__name__)
        raise EmbeddingError("No se pudo generar el embedding con Gemini.") from exc

    if not result.embeddings or len(result.embeddings) != 1:
        raise EmbeddingError("Gemini no devolvió un vector.")
    values = result.embeddings[0].values
    if values is None or len(values) != VECTOR_SIZE:
        raise EmbeddingError("Gemini devolvió un vector de tamaño incorrecto.")
    return values
