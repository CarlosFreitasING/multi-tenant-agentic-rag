import unittest
from unittest.mock import patch

from fastapi import HTTPException

from qdrant_client.http.exceptions import ResponseHandlingException
from redis.exceptions import ConnectionError as RedisConnectionError

from app.main import check_qdrant, check_redis, health


class HealthTests(unittest.TestCase):
    @patch("app.main.QdrantClient")
    def test_qdrant_connection_error_is_reported_and_client_closed(self, client):
        client.return_value.get_collections.side_effect = ResponseHandlingException(
            ConnectionError("unavailable")
        )
        self.assertFalse(check_qdrant())
        client.return_value.close.assert_called_once()

    @patch("app.main.Redis.from_url")
    def test_redis_connection_error_is_reported(self, from_url):
        from_url.return_value.__enter__.return_value.ping.side_effect = RedisConnectionError(
            "unavailable"
        )
        self.assertFalse(check_redis())

    @patch("app.main.check_redis", return_value=True)
    @patch("app.main.check_qdrant", return_value=True)
    def test_both_services_are_healthy(self, _qdrant, _redis):
        self.assertEqual(
            health(),
            {"status": "ok", "services": {"qdrant": "ok", "redis": "ok"}},
        )

    @patch("app.main.check_redis", return_value=False)
    @patch("app.main.check_qdrant", return_value=True)
    def test_unavailable_service_returns_503(self, _qdrant, _redis):
        with self.assertRaises(HTTPException) as error:
            health()
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(error.exception.detail["services"], {"qdrant": "ok", "redis": "error"})


if __name__ == "__main__":
    unittest.main()
