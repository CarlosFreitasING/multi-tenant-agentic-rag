import hashlib
import logging

from pydantic import BaseModel, ValidationError
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from app.config import REDIS_URL

logger = logging.getLogger(__name__)
CACHE_TTL_SECONDS = 3600


class CachedAnswer(BaseModel):
    answer: str
    sources: list[str]


def _tenant_key(tenant_id: str) -> str:
    tenant_hash = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()
    return f"rag:tenant:{tenant_hash}"


def _answer_key(tenant_id: str, question: str, revision: str, role: str = "user") -> str:
    question_hash = hashlib.sha256(question.encode("utf-8")).hexdigest()
    return f"{_tenant_key(tenant_id)}:revision:{revision}:role:{role}:question:{question_hash}"


def _redis_client() -> Redis:
    return Redis.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=1,
        retry=Retry(NoBackoff(), 0),
    )


def get_cached_answer(tenant_id: str, question: str, role: str = "user") -> tuple[dict | None, str | None]:
    try:
        with _redis_client() as client:
            revision = client.get(f"{_tenant_key(tenant_id)}:revision")
            if revision is None:
                revision = "0"
            if not isinstance(revision, str) or not revision.isdecimal():
                logger.warning("Redis cache revision is invalid")
                return None, None
            value = client.get(_answer_key(tenant_id, question, revision, role))
        if value is None:
            return None, revision
        return CachedAnswer.model_validate_json(value).model_dump(), revision
    except (RedisError, OSError, ValueError, UnicodeError, ValidationError) as exc:
        logger.warning("Redis cache read failed: %s", type(exc).__name__)
        return None, None


def store_cached_answer(tenant_id: str, question: str, revision: str, answer: dict, role: str = "user") -> None:
    try:
        value = CachedAnswer.model_validate(answer).model_dump_json()
        with _redis_client() as client:
            client.set(_answer_key(tenant_id, question, revision, role), value, ex=CACHE_TTL_SECONDS)
    except (RedisError, OSError, ValueError, UnicodeError, ValidationError) as exc:
        logger.warning("Redis cache write failed: %s", type(exc).__name__)


def invalidate_tenant_cache(tenant_id: str) -> None:
    try:
        with _redis_client() as client:
            client.incr(f"{_tenant_key(tenant_id)}:revision")
    except (RedisError, OSError, ValueError, UnicodeError) as exc:
        logger.warning("Redis cache invalidation failed: %s", type(exc).__name__)
