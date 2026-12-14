from __future__ import annotations

from typing import Any


def codigo_erro_api(body: Any) -> str | None:
    """Código estável do erro (`data.code`, ex. "VALIDATION_FAILED"), que a
    API v2 põe em todas as respostas de erro."""
    data = body.get("data") if isinstance(body, dict) else None
    codigo = data.get("code") if isinstance(data, dict) else None
    return codigo if isinstance(codigo, str) else None


MENSAGEM_MUDAR_PASSWORD = (
    "o utilizador destas credenciais tem de mudar a password antes de voltar a "
    "usar a API. Entra na aplicação Officegest com esse utilizador, muda a "
    "password e atualiza OFFICEGEST_PASSWORD; até lá nenhuma tool funciona."
)


class OfficegestError(Exception):
    """Base para todos os erros da integração com a API Officegest."""


class OfficegestAuthError(OfficegestError):
    """Falha de autenticação: login inicial ou refresh de token."""


class OfficegestAPIError(OfficegestError):
    """A API Officegest devolveu um erro HTTP para um pedido autenticado."""

    def __init__(
        self,
        *,
        status_code: int,
        message: str,
        endpoint: str,
        body: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.endpoint = endpoint
        self.body = body


class OfficegestModuleUnavailableError(OfficegestAPIError):
    """403 — provavelmente o módulo não está ativo neste tenant
    (os módulos licenciados variam de cliente para cliente)."""


class OfficegestNotFoundError(OfficegestAPIError):
    """404 — não existe nenhum registo com o identificador pedido (ex. ID de
    cliente inexistente). Confirmado contra a API real: distinto de 403,
    que costuma significar módulo/permissão em falta, não "não encontrado"."""
