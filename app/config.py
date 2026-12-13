import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
VECTOR_DB_PROVIDER = os.getenv("VECTOR_DB_PROVIDER", "qdrant").strip().lower()
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY") or None
WEAVIATE_URL = os.getenv("WEAVIATE_URL") or None
WEAVIATE_API_KEY = os.getenv("WEAVIATE_API_KEY") or None
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
PUBLIC_DEMO_TENANT = os.getenv("PUBLIC_DEMO_TENANT") or None
PUBLIC_DEMO_TENANTS = tuple(
    dict.fromkeys(
        tenant.strip()
        for tenant in os.getenv("PUBLIC_DEMO_TENANTS", "").split(",")
        if tenant.strip()
    )
)
