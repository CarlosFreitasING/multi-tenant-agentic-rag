import unittest
from unittest.mock import patch

from fastapi import HTTPException

from qdrant_client.http.exceptions import ResponseHandlingException
from redis.exceptions import ConnectionError as RedisConnectionError

from app.main import check_redis, check_vector_db, health


class HealthTests(unittest.TestCase):
    def test_qdrant_api_key_is_passed_to_client(self):
        with (
            patch("app.vector_store.VECTOR_DB_PROVIDER", "qdrant"),
            patch("app.vector_store.QDRANT_URL", "https://qdrant.example"),
            patch("app.vector_store.QDRANT_API_KEY", "qdrant-test-key"),
            patch("app.vector_store.QdrantClient") as client,
        ):
            self.assertTrue(check_vector_db())

        client.assert_called_once_with(
            url="https://qdrant.example",
            api_key="qdrant-test-key",
            timeout=10,
            check_compatibility=False,
        )

    @patch("app.vector_store.VECTOR_DB_PROVIDER", "qdrant")
    @patch("app.vector_store.QdrantClient")
    def test_qdrant_connection_error_is_reported_and_client_closed(self, client):
        client.return_value.get_collections.side_effect = ResponseHandlingException(
            ConnectionError("unavailable")
        )
        self.assertFalse(check_vector_db())
        client.return_value.close.assert_called_once()

    @patch("app.main.Redis.from_url")
    def test_redis_connection_error_is_reported(self, from_url):
        from_url.return_value.__enter__.return_value.ping.side_effect = RedisConnectionError(
            "unavailable"
        )
        self.assertFalse(check_redis())

    @patch("app.main.check_redis", return_value=True)
    @patch("app.main.VECTOR_DB_PROVIDER", "qdrant")
    @patch("app.main.check_vector_db", return_value=True)
    def test_both_services_are_healthy(self, _vector_db, _redis):
        self.assertEqual(
            health(),
            {"status": "ok", "services": {"qdrant": "ok", "redis": "ok"}},
        )

    @patch("app.main.check_redis", return_value=False)
    @patch("app.main.VECTOR_DB_PROVIDER", "qdrant")
    @patch("app.main.check_vector_db", return_value=True)
    def test_unavailable_service_returns_503(self, _vector_db, _redis):
        with self.assertRaises(HTTPException) as error:
            health()
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(error.exception.detail["services"], {"qdrant": "ok", "redis": "error"})

    @patch("app.main.VECTOR_DB_PROVIDER", "weaviate")
    @patch("app.main.check_redis", return_value=True)
    @patch("app.main.check_vector_db", return_value=True)
    def test_health_reports_the_selected_vector_database(self, _vector_db, _redis):
        self.assertEqual(
            health(),
            {"status": "ok", "services": {"weaviate": "ok", "redis": "ok"}},
        )


if __name__ == "__main__":
    unittest.main()
