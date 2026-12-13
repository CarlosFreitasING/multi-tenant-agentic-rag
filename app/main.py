import logging

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from redis import Redis
from redis.exceptions import RedisError

from app.agent import AgentServiceError, run_agent
from app.cache import get_cached_answer, invalidate_tenant_cache, store_cached_answer
from app.config import QDRANT_URL, REDIS_URL
from app.ingestion import IngestionServiceError, InvalidDocumentError, ingest_pdf
from app.retrieval import RetrievalServiceError

logger = logging.getLogger(__name__)
app = FastAPI()


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1)


def require_tenant(x_tenant_id: str = Header(..., min_length=1)) -> str:
    tenant_id = x_tenant_id.strip()
    if not tenant_id:
        raise HTTPException(status_code=422, detail="X-Tenant-ID no puede estar vacío.")
    return tenant_id


def check_qdrant() -> bool:
    try:
        client = QdrantClient(url=QDRANT_URL, timeout=2, check_compatibility=False)
        try:
            client.get_collections()
        finally:
            client.close()
        return True
    except (ResponseHandlingException, UnexpectedResponse, OSError) as exc:
        logger.warning("Qdrant health check failed: %s", type(exc).__name__)
        return False


def check_redis() -> bool:
    try:
        with Redis.from_url(REDIS_URL, socket_connect_timeout=2, socket_timeout=2) as client:
            return bool(client.ping())
    except (RedisError, OSError) as exc:
        logger.warning("Redis health check failed: %s", type(exc).__name__)
        return False


@app.get("/health")
def health() -> dict:
    services = {
        "qdrant": "ok" if check_qdrant() else "error",
        "redis": "ok" if check_redis() else "error",
    }
    if "error" in services.values():
        raise HTTPException(status_code=503, detail={"status": "error", "services": services})
    return {"status": "ok", "services": services}


@app.post("/ingest")
def ingest(file: UploadFile = File(...), tenant_id: str = Depends(require_tenant)) -> dict:
    if file.content_type != "application/pdf" or not file.filename:
        raise HTTPException(status_code=422, detail="Se requiere un archivo PDF con nombre.")
    try:
        count = ingest_pdf(file.file, file.filename, tenant_id)
    except InvalidDocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IngestionServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        file.file.close()
    invalidate_tenant_cache(tenant_id)
    return {"status": "ok", "filename": file.filename, "tenant_id": tenant_id, "chunks": count}


@app.post("/query")
def query(
    request: QueryRequest,
    tenant_id: str = Depends(require_tenant),
    x_user_role: str = Header(default="user"),
) -> dict:
    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="La pregunta no puede estar vacía.")
    role = "admin" if x_user_role.strip() == "admin" else "user"
    cached_answer, revision = get_cached_answer(tenant_id, question, role)
    if cached_answer is not None:
        return {**cached_answer, "cached": True}
    try:
        answer = run_agent(question, tenant_id, role)
    except (AgentServiceError, RetrievalServiceError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if revision is not None:
        store_cached_answer(tenant_id, question, revision, answer, role)
    return {**answer, "cached": False}
