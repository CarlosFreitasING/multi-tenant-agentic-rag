import logging
from pathlib import Path
from typing import Literal

import markdown
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from redis import Redis
from redis.exceptions import RedisError

from app.agent import AgentServiceError, run_agent
from app.cache import get_cached_answer, invalidate_tenant_cache, store_cached_answer
from app.config import PUBLIC_DEMO_TENANT, PUBLIC_DEMO_TENANTS, REDIS_URL, VECTOR_DB_PROVIDER
from app.documents import DocumentServiceError, delete_documents, list_documents
from app.ingestion import IngestionServiceError, InvalidDocumentError, ingest_pdf
from app.retrieval import RetrievalServiceError
from app.vector_store import VectorStoreError, vector_store

logger = logging.getLogger(__name__)
app = FastAPI()
PROJECT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = PROJECT_DIR / "app" / "static"
SAMPLE_DOCUMENTS_DIR = PROJECT_DIR / "documentos_ejemplo"
GUIDE_PATH = PROJECT_DIR / "PRUEBA_PASO_A_PASO.md"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount(
    "/documentos_ejemplo",
    StaticFiles(directory=SAMPLE_DOCUMENTS_DIR),
    name="documentos_ejemplo",
)


@app.get("/", include_in_schema=False)
def frontend() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/runtime-config", include_in_schema=False)
def runtime_config() -> dict:
    return {
        "public_demo_tenant": PUBLIC_DEMO_TENANT if not PUBLIC_DEMO_TENANTS else None,
        "public_demo_tenants": list(PUBLIC_DEMO_TENANTS),
        "vector_db_provider": VECTOR_DB_PROVIDER,
    }


@app.get("/guia", include_in_schema=False)
def project_guide(theme: Literal["light", "dark"] = "light") -> HTMLResponse:
    guide_markdown = GUIDE_PATH.read_text(encoding="utf-8")
    guide_html = markdown.markdown(guide_markdown, extensions=["fenced_code", "tables"])
    page = f"""<!doctype html>
<html lang="es" data-theme="{theme}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Prueba paso a paso · RAG Workspace</title>
  <link rel="stylesheet" href="/static/style.css">
</head>
<body>
  <main class="guide-content">{guide_html}</main>
</body>
</html>"""
    response = HTMLResponse(page)
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1)


class DeleteDocumentRequest(BaseModel):
    filename: str = Field(..., min_length=1)


def require_tenant(x_tenant_id: str | None = Header(default=None, min_length=1)) -> str:
    if PUBLIC_DEMO_TENANT and not PUBLIC_DEMO_TENANTS:
        return PUBLIC_DEMO_TENANT
    if x_tenant_id is None:
        raise HTTPException(status_code=422, detail="Falta la cabecera X-Tenant-ID.")
    tenant_id = x_tenant_id.strip()
    if not tenant_id:
        raise HTTPException(status_code=422, detail="X-Tenant-ID no puede estar vacío.")
    if PUBLIC_DEMO_TENANTS and tenant_id not in PUBLIC_DEMO_TENANTS:
        raise HTTPException(status_code=403, detail="La empresa no está habilitada en esta demo.")
    return tenant_id


def check_vector_db() -> bool:
    try:
        with vector_store() as store:
            return store.health()
    except VectorStoreError as exc:
        logger.warning("%s health check failed: %s", VECTOR_DB_PROVIDER, type(exc).__name__)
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
    vector_db_name = (
        VECTOR_DB_PROVIDER if VECTOR_DB_PROVIDER in {"qdrant", "weaviate"} else "vector_db"
    )
    services = {
        vector_db_name: "ok" if check_vector_db() else "error",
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


@app.get("/documents")
def documents(tenant_id: str = Depends(require_tenant)) -> dict:
    try:
        return {"tenant_id": tenant_id, "documents": list_documents(tenant_id)}
    except DocumentServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.delete("/documents/file")
def delete_document(request: DeleteDocumentRequest, tenant_id: str = Depends(require_tenant)) -> dict:
    if not request.filename.strip():
        raise HTTPException(status_code=422, detail="El nombre del documento no puede estar vacío.")
    try:
        delete_documents(tenant_id, request.filename)
    except DocumentServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        invalidate_tenant_cache(tenant_id)
    return {"status": "ok", "tenant_id": tenant_id, "filename": request.filename}


@app.delete("/documents")
def clear_documents(tenant_id: str = Depends(require_tenant)) -> dict:
    try:
        delete_documents(tenant_id)
    except DocumentServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        invalidate_tenant_cache(tenant_id)
    return {"status": "ok", "tenant_id": tenant_id}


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
