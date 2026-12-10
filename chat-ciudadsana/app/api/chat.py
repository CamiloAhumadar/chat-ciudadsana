from __future__ import annotations

import asyncio
import logging
import re
from collections import deque
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import httpx
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.config import settings

router = APIRouter(tags=["chat en tiempo real"])
logger = logging.getLogger(__name__)


class ChatAuthUnavailable(Exception):
    pass


class ChatAuthConfigurationError(Exception):
    pass


async def _verified_identity(
    token: str,
    backend_base_url: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, str, str | None] | None:
    if not backend_base_url.strip():
        raise ChatAuthConfigurationError("BACKEND_API_BASE_URL no está configurado")
    try:
        async with httpx.AsyncClient(
            base_url=backend_base_url.rstrip("/"),
            timeout=settings.backend_auth_timeout_seconds,
            transport=transport,
        ) as client:
            response = await client.get(
                "/usuarios/me",
                headers={"Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError as exc:
        logger.warning("No se pudo validar la sesión contra el backend: %s", exc)
        raise ChatAuthUnavailable("El backend de autenticación no está disponible") from exc
    except (httpx.InvalidURL, ValueError) as exc:
        logger.warning("Configuración inválida para validar la sesión del chat: %s", exc)
        raise ChatAuthConfigurationError("Configuración inválida del backend de autenticación") from exc

    if response.status_code in {401, 403}:
        return None
    try:
        response.raise_for_status()
        profile: Any = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Error al consultar o interpretar el endpoint de perfil: %s", exc)
        raise ChatAuthUnavailable("No se pudo validar la sesión contra el backend") from exc

    if not isinstance(profile, dict):
        raise ChatAuthUnavailable("El backend devolvió un perfil inválido")
    email = profile.get("correo")
    first_name = profile.get("primerNombre")
    last_name = profile.get("primerApellido")
    role = profile.get("idRol")
    user_id = profile.get("idUsuario")
    if not isinstance(profile.get("estado"), bool):
        raise ChatAuthUnavailable("El backend devolvió un estado de cuenta inválido")
    if profile["estado"] is not True:
        return None
    if (
        not isinstance(email, str)
        or not email.strip()
        or type(role) is not int
        or role not in {1, 2, 3, 4}
        or not isinstance(user_id, str)
        or not user_id.strip()
    ):
        raise ChatAuthUnavailable("El backend devolvió un perfil incompleto")

    display_name = " ".join(
        name.strip() for name in (first_name, last_name) if isinstance(name, str) and name.strip()
    )[:80] or "Usuario"
    return email.strip().lower(), display_name, user_id


class ChatRoom:
    def __init__(self) -> None:
        self._clients: dict[WebSocket, tuple[str, str, str | None]] = {}
        self._messages: deque[dict[str, Any]] = deque(maxlen=60)
        self._lock = asyncio.Lock()

    @property
    def active_connections(self) -> list[WebSocket]:
        return list(self._clients)

    def _presence(self) -> dict[str, Any]:
        users = sorted({item[1] for item in self._clients.values()})
        return {"type": "presence", "count": len(self._clients), "users": users}

    async def join(self, websocket: WebSocket, identity: tuple[str, str, str | None]) -> tuple[list[str], list[dict[str, Any]]]:
        async with self._lock:
            self._clients[websocket] = identity
            users = sorted(item[1] for item in self._clients.values())
            messages = [
                {**{key: value for key, value in message.items() if key != "senderId"}, "mine": message.get("senderId") == identity[2] and identity[2] is not None}
                for message in self._messages
            ]
        await self.broadcast(self._presence())
        await self.broadcast({"type": "user_joined", "user": identity[1]}, exclude=websocket)
        return users, messages

    async def leave(self, websocket: WebSocket) -> str | None:
        async with self._lock:
            identity = self._clients.pop(websocket, None)
            users = sorted(item[1] for item in self._clients.values())
        if identity:
            await self.broadcast({"type": "user_left", "user": identity[1]})
            await self.broadcast(self._presence())
        return identity[1] if identity else None

    async def add_message(self, message: dict[str, Any]) -> None:
        async with self._lock:
            self._messages.append(message)
            clients = list(self._clients.items())
        failed: list[WebSocket] = []
        for client, identity in clients:
            try:
                public_message = {key: value for key, value in message.items() if key != "senderId"}
                await client.send_json({"type": "message", "message": {**public_message, "mine": message.get("senderId") == identity[2] and identity[2] is not None}})
            except Exception:
                failed.append(client)
        for client in failed:
            await self.leave(client)

    async def broadcast(self, payload: dict[str, Any], exclude: WebSocket | None = None) -> None:
        async with self._lock:
            clients = [client for client in self._clients if client is not exclude]
        failed: list[WebSocket] = []
        for client in clients:
            try:
                await client.send_json(payload)
            except Exception:
                failed.append(client)
        for client in failed:
            await self.leave(client)


chat_room = ChatRoom()


@router.websocket("/ws/chat")
async def chat(websocket: WebSocket) -> None:
    await websocket.accept()
    authenticated_identity: tuple[str, str, str | None] | None = None
    try:
        try:
            initial = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        except (asyncio.TimeoutError, ValueError, WebSocketDisconnect):
            await websocket.close(code=4401, reason="Autenticación requerida")
            return
        token = initial.get("token") if isinstance(initial, dict) and initial.get("type") == "auth" else None
        if not isinstance(token, str):
            await websocket.close(code=4401, reason="Token inválido o vencido")
            return

        try:
            authenticated_identity = await _verified_identity(
                token,
                settings.backend_api_base_url,
            )
        except ChatAuthConfigurationError:
            await websocket.close(code=4500, reason="Autenticación del chat no configurada")
            return
        except ChatAuthUnavailable:
            await websocket.close(code=4503, reason="Backend de autenticación no disponible")
            return
        if authenticated_identity is None:
            await websocket.close(code=4401, reason="Token inválido, vencido o cuenta inactiva")
            return

        users, messages = await chat_room.join(websocket, authenticated_identity)
        await websocket.send_json({
            "type": "ready",
            "user": authenticated_identity[1],
            "count": len(chat_room.active_connections),
            "users": users,
            "messages": messages,
        })

        while True:
            payload = await websocket.receive_json()
            if not isinstance(payload, dict) or payload.get("type") != "message":
                continue
            message_text = payload.get("text")
            if not isinstance(message_text, str):
                continue
            clean_text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", message_text).strip()
            if not clean_text:
                continue
            clean_text = clean_text[:1000]
            await chat_room.add_message({
                "id": str(uuid4()),
                "user": authenticated_identity[1],
                "senderId": authenticated_identity[2] or "",
                "text": clean_text,
                "sentAt": datetime.now(timezone.utc).isoformat(),
            })
    except WebSocketDisconnect:
        pass
    finally:
        if authenticated_identity:
            await chat_room.leave(websocket)
