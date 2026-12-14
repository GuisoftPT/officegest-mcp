from __future__ import annotations

import asyncio
from typing import Any

import httpx

from .capabilities import Capabilities, capabilities_from_login_response
from .config import Config
from .errors import MENSAGEM_MUDAR_PASSWORD, OfficegestAuthError, codigo_erro_api

# Login da API v2 (ver docs/API_NOTES.md).
LOGIN_ENDPOINT = "/auth/login"

# Nomes de campo candidatos para o token na resposta de login, por ordem de
# prioridade. `data.access_token` é o confirmado contra a API real (ver
# docs/API_NOTES.md); os restantes ficam como rede de segurança.
_TOKEN_FIELD_PATHS: tuple[tuple[str, ...], ...] = (
    ("data", "access_token"),
    ("data", "token"),
    ("access_token",),
    ("token",),
)


class AuthManager:
    """Gere o token Bearer usado em todos os pedidos: login automático,
    refresh após 401, ou token estático fornecido via OFFICEGEST_TOKEN.

    O token vive apenas em memória (nunca em disco, nunca em logs).
    """

    def __init__(self, config: Config, http_client: httpx.AsyncClient) -> None:
        self._config = config
        self._http = http_client
        self._token: str | None = config.token
        self._capabilities: Capabilities | None = None
        self._user_id: int | None = None
        # Este MCP incentiva chamadas de tools em paralelo (ver instruções
        # do agente) — sem isto, N chamadas concorrentes com token ainda
        # por obter disparariam N POST /auth/login simultâneos contra uma
        # API com rate limit confirmado (`throttle_limit` em toda a
        # `meta`). O lock serializa a obtenção/renovação do token; o
        # "double-checked locking" em `ensure_token`/`refresh` evita
        # voltar a fazer login se outra chamada já o fez entretanto.
        self._login_lock = asyncio.Lock()

    @property
    def token(self) -> str | None:
        return self._token

    @property
    def capabilities(self) -> Capabilities | None:
        """Módulos/addons ativos no tenant, obtidos do último login real
        (`POST /auth/login`). None se ainda não houve login, se a
        autenticação usa um `OFFICEGEST_TOKEN` estático (nesse caso nunca
        chamamos `/auth/login`, logo não há como saber), ou se a resposta
        não tinha a forma esperada."""
        return self._capabilities

    @property
    def user_id(self) -> int | None:
        """ID do utilizador Officegest destas credenciais (`data.user.id`
        do último login real). Usado por `verificar_permissoes_agente`
        (tools/permissoes.py) para saber a que utilizador perguntar à API
        de permissões. Mesmas limitações que `capabilities`: None sem
        login real (token estático) ou se a resposta não tinha a forma
        esperada."""
        return self._user_id

    async def ensure_token(self) -> str:
        if self._token is not None:
            return self._token
        async with self._login_lock:
            # Repetir a verificação: outra chamada pode ter ganho a
            # corrida pelo lock e já ter feito login enquanto esperávamos.
            if self._token is None:
                await self.login()
        assert self._token is not None
        return self._token

    async def login(self) -> str:
        if self._config.uses_static_token:
            assert self._config.token is not None
            self._token = self._config.token
            return self._token

        response = await self._http.post(
            LOGIN_ENDPOINT,
            json={
                "username": self._config.username,
                "password": self._config.password,
            },
        )
        if response.is_error:
            try:
                codigo = codigo_erro_api(response.json())
            except ValueError:
                codigo = None
            if codigo == "PASSWORD_CHANGE_REQUIRED":
                espera = " O " + MENSAGEM_MUDAR_PASSWORD[2:]
            elif response.status_code == 423 or codigo == "ACCOUNT_LOCKED":
                espera = (
                    " A conta deste utilizador está temporariamente bloqueada por "
                    "demasiadas tentativas de login falhadas: espera uns minutos ou pede "
                    "a um administrador que a desbloqueie, e confirma a password."
                )
            elif response.status_code == 429:
                espera = " Limite de pedidos atingido: espera alguns segundos e repete."
            elif response.status_code in (401, 403, 422):
                espera = (
                    " Confirma OFFICEGEST_USERNAME e OFFICEGEST_PASSWORD (login e password "
                    "do separador Acesso Web do colaborador) e OFFICEGEST_BASE_URL."
                )
            else:
                espera = ""
            raise OfficegestAuthError(
                f"Login falhou ({response.status_code}) em {LOGIN_ENDPOINT}.{espera}"
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise OfficegestAuthError(
                "Resposta de login não é JSON válido."
            ) from exc

        token = _extract_token(data)
        if token is None:
            raise OfficegestAuthError(
                "Resposta de login sem token num campo reconhecido "
                f"({', '.join('.'.join(p) for p in _TOKEN_FIELD_PATHS)})."
            )

        self._token = token
        self._capabilities = capabilities_from_login_response(data)
        self._user_id = _extract_user_id(data)
        return token

    async def refresh(self, stale_token: str | None = None) -> str:
        """Renova o token depois de um 401. `stale_token` é o token que
        provocou o 401 (visto por quem chamou) — se o token atual já for
        diferente, outra chamada concorrente já fez o refresh entretanto
        e este pedido pode simplesmente reutilizá-lo, sem duplicar o
        `POST /auth/login`."""
        async with self._login_lock:
            if stale_token is None or self._token == stale_token:
                await self.login()
        assert self._token is not None
        return self._token


def _extract_token(data: Any) -> str | None:
    for path in _TOKEN_FIELD_PATHS:
        value: Any = data
        for key in path:
            if not isinstance(value, dict) or key not in value:
                value = None
                break
            value = value[key]
        if isinstance(value, str) and value:
            return value
    return None


def _extract_user_id(data: Any) -> int | None:
    if not isinstance(data, dict):
        return None
    inner = data.get("data")
    if not isinstance(inner, dict):
        return None
    user = inner.get("user")
    if not isinstance(user, dict):
        return None
    user_id = user.get("id")
    return user_id if isinstance(user_id, int) else None
