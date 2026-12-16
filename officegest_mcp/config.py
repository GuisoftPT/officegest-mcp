from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from .toolsets import GRUPOS, GRUPOS_POR_OMISSAO, validar_grupos

# Carrega o .env a partir da raiz do projeto (um nível acima deste
# ficheiro), em vez de depender do diretório de trabalho atual — um
# cliente MCP (Claude Desktop/Code) pode arrancar este servidor a partir
# de qualquer pasta, não necessariamente a raiz do projeto.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")


class ConfigError(RuntimeError):
    """Configuração em falta ou inconsistente — o servidor não deve arrancar."""


@dataclass(frozen=True)
class Config:
    base_url: str
    username: str | None
    password: str | None
    token: str | None
    capability_gating: bool = False
    # Permite desligar a emissão fiscal por configuração
    # (OFFICEGEST_ALLOW_EMIT=false em ambientes sensíveis). Por omissão True (mesma filosofia de
    # `capability_gating`: nunca esconder capacidade sem pedido
    # explícito) — quando False, as tools de emissão/anulação de
    # documentos fiscais de `tools/vendas.py` (criar_documento_venda,
    # criar_nota_credito, clonar_documento_venda, criar_recibo,
    # anular_documento_venda, anular_recibo) nem sequer são registadas.
    allow_emit: bool = True
    # Mesmo padrão de `allow_emit`, para todas as tools de eliminação real
    # (verbo HTTP DELETE, `eliminar_*`/`remover_grupo_campos_extra_artigo`).
    # Quando False, nenhuma é registada. `remover_validacao_linha_documento`
    # não depende disto: é reversível.
    allow_delete: bool = True
    # Grupos de tools a registar no arranque (`OFFICEGEST_TOOLSETS`, ver
    # toolsets.py); None = todos. Sem a variável: `GRUPOS_POR_OMISSAO`.
    toolsets: frozenset[str] | None = None
    # `OFFICEGEST_READ_ONLY`: só regista tools de leitura.
    read_only: bool = False
    # `OFFICEGEST_RETRY_WRITES=false`: uma escrita recusada com 401 ou 429
    # devolve o erro em vez de se repetir (o 401 renova o token na mesma,
    # para os pedidos seguintes). As leituras repetem-se sempre.
    retry_writes: bool = True

    @property
    def uses_static_token(self) -> bool:
        return self.token is not None


def _normalize_base_url(raw: str) -> str:
    return raw.rstrip("/")


def load_config() -> Config:
    base_url = os.getenv("OFFICEGEST_BASE_URL")
    if not base_url:
        raise ConfigError(
            "OFFICEGEST_BASE_URL não está definida. Define-a no .env "
            "(ex: https://a-tua-empresa.officegest.com/api/v2)."
        )

    username = os.getenv("OFFICEGEST_USERNAME") or None
    password = os.getenv("OFFICEGEST_PASSWORD") or None
    token = os.getenv("OFFICEGEST_TOKEN") or None

    has_token = token is not None
    has_credentials = username is not None and password is not None

    if not has_token and not has_credentials:
        raise ConfigError(
            "Nenhuma forma de autenticação configurada. Define OFFICEGEST_TOKEN, "
            "ou OFFICEGEST_USERNAME + OFFICEGEST_PASSWORD."
        )

    capability_gating = (os.getenv("OFFICEGEST_CAPABILITY_GATING") or "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    allow_emit = (os.getenv("OFFICEGEST_ALLOW_EMIT") or "true").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    allow_delete = (os.getenv("OFFICEGEST_ALLOW_DELETE") or "true").strip().lower() in (
        "1",
        "true",
        "yes",
    )

    toolsets_raw = (os.getenv("OFFICEGEST_TOOLSETS") or "").strip()
    toolsets: frozenset[str] | None = GRUPOS_POR_OMISSAO
    if toolsets_raw.lower() in ("todos", "all", "*"):
        toolsets = None
    elif toolsets_raw:
        nomes = [n.strip().lower() for n in toolsets_raw.split(",") if n.strip()]
        desconhecidos = validar_grupos(nomes)
        if desconhecidos:
            raise ConfigError(
                f"OFFICEGEST_TOOLSETS tem grupos desconhecidos: {desconhecidos}. "
                f"Grupos válidos: {', '.join(GRUPOS)}."
            )
        toolsets = frozenset(nomes)

    return Config(
        base_url=_normalize_base_url(base_url),
        username=username,
        password=password,
        token=token,
        capability_gating=capability_gating,
        allow_emit=allow_emit,
        allow_delete=allow_delete,
        toolsets=toolsets,
        read_only=(os.getenv("OFFICEGEST_READ_ONLY") or "").strip().lower() in ("1", "true", "yes"),
        retry_writes=(os.getenv("OFFICEGEST_RETRY_WRITES") or "true").strip().lower()
        in ("1", "true", "yes"),
    )
