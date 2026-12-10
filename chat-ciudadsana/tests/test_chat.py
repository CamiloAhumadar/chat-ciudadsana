import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.api.chat import ChatAuthUnavailable, _verified_identity, chat


class FakeWebSocket:
    def __init__(self) -> None:
        self.closed: tuple[int, str] | None = None

    async def accept(self) -> None:
        pass

    async def close(self, code: int, reason: str) -> None:
        self.closed = (code, reason)

    async def receive_json(self) -> dict[str, str]:
        return {"type": "auth", "token": "test-token"}


class ChatAuthenticationTests(unittest.IsolatedAsyncioTestCase):
    async def test_accepts_identity_confirmed_by_backend_profile(self) -> None:
        def backend(request: httpx.Request) -> httpx.Response:
            self.assertEqual("Bearer test-token", request.headers["authorization"])
            self.assertEqual("/usuarios/me", request.url.path)
            return httpx.Response(200, json={
                "idUsuario": "user-123",
                "correo": "Citizen@Example.com",
                "primerNombre": "Ana",
                "primerApellido": "Pérez",
                "idRol": 3,
                "estado": True,
            })

        identity = await _verified_identity(
            "test-token",
            "http://backend.test",
            httpx.MockTransport(backend),
        )

        self.assertEqual(("citizen@example.com", "Ana Pérez", "user-123"), identity)

    async def test_rejects_token_when_backend_returns_unauthorized(self) -> None:
        identity = await _verified_identity(
            "expired-token",
            "http://backend.test",
            httpx.MockTransport(lambda _request: httpx.Response(401)),
        )

        self.assertIsNone(identity)

    async def test_rejects_disabled_account(self) -> None:
        identity = await _verified_identity(
            "disabled-user-token",
            "http://backend.test",
            httpx.MockTransport(lambda _request: httpx.Response(200, json={
                "idUsuario": "user-123",
                "correo": "citizen@example.com",
                "idRol": 3,
                "estado": False,
            })),
        )

        self.assertIsNone(identity)

    async def test_backend_failure_is_reported_as_auth_service_unavailable(self) -> None:
        with self.assertRaises(ChatAuthUnavailable):
            await _verified_identity(
                "test-token",
                "http://backend.test",
                httpx.MockTransport(lambda _request: httpx.Response(503)),
            )

    async def test_missing_backend_url_closes_with_configuration_error(self) -> None:
        websocket = FakeWebSocket()
        with patch(
            "app.api.chat.settings",
            SimpleNamespace(backend_api_base_url="", backend_auth_timeout_seconds=1),
        ):
            await chat(websocket)

        self.assertEqual((4500, "Autenticación del chat no configurada"), websocket.closed)


if __name__ == "__main__":
    unittest.main()
