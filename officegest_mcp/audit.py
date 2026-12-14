"""Registo de auditoria local (JSON Lines) das chamadas às tools e das
escritas feitas pelo MCP, com dados pessoais, pesquisas e texto livre
ocultados.
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("officegest_mcp.audit")

# Identificador da chamada de tool em curso (definido por
# `mcp_app.OfficegestMCP` à volta de cada chamada) — liga o registo da
# chamada aos registos de escrita que ela produzir.
id_correlacao: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "id_correlacao", default=None
)

# Argumentos com dados pessoais, segredos ou texto livre (que pode trazer dados
# pessoais: pesquisas, mensagens, observações): o valor nunca vai para o log.
_CHAVES_SENSIVEIS = re.compile(
    r"(nif|tax|email|telef|telemovel|phone|morada|address|iban|password|senha|token|nome|name|"
    r"conteudo|content|base64|imagem|image|pesquisa|termo|query|search|matricula|plate|"
    r"mensagem|message|destinat|observa|nota|texto|text|assunto|subject|corpo|body|"
    r"descri|motivo|contexto|login|extra|valores|linhas)",
    re.IGNORECASE,
)

_DEFAULT_LOG_PATH = "officegest_mcp_audit.jsonl"


def _log_path() -> Path:
    return Path(os.getenv("OFFICEGEST_AUDIT_LOG_PATH") or _DEFAULT_LOG_PATH)


def registar(acao: str, *, utilizador_id: int | None, detalhe: dict[str, Any]) -> None:
    """Acrescenta um registo de auditoria ao ficheiro JSONL local.

    Args:
        acao: nome da tool que executou a ação (ex.
            "criar_documento_venda", "anular_recibo").
        utilizador_id: id do utilizador Officegest autenticado (ver
            `OfficegestClient.ensure_user_id()`), ou `None` se não for
            possível determinar (token estático — nunca há login, logo
            nunca há como saber a que utilizador pertence).
        detalhe: resumo do pedido/resposta — nunca o payload completo
            com dados pessoais desnecessários, só o essencial para
            rastreabilidade (tipo/número de documento, id de cliente,
            número de linhas, total, identificadores devolvidos).
    """
    registo = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "acao": acao,
        "utilizador_id": utilizador_id,
        "correlacao": id_correlacao.get(),
        **detalhe,
    }
    _escrever(registo, acao)


def chamadas_ativas() -> bool:
    """`OFFICEGEST_AUDIT_ALL_CALLS` (omissão true): regista também as
    leituras, não só as escritas."""
    return (os.getenv("OFFICEGEST_AUDIT_ALL_CALLS") or "true").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def resumir_argumentos(argumentos: dict[str, Any]) -> dict[str, Any]:
    """Argumentos da chamada para o log: valores sensíveis ocultados,
    textos longos cortados, listas e objetos resumidos ao tamanho."""
    resumo: dict[str, Any] = {}
    for chave, valor in argumentos.items():
        if valor is None:
            continue
        if _CHAVES_SENSIVEIS.search(chave):
            resumo[chave] = "***"
        elif isinstance(valor, str):
            resumo[chave] = valor if len(valor) <= 80 else valor[:80] + "…"
        elif isinstance(valor, (list, dict)):
            resumo[chave] = f"<{type(valor).__name__} com {len(valor)} elementos>"
        elif isinstance(valor, (int, float, bool)):
            resumo[chave] = valor
        # outros tipos (ex. o Context do MCP) não interessam ao registo
    return resumo


def registar_chamada(
    tool: str,
    *,
    argumentos: dict[str, Any],
    ok: bool,
    segundos: float,
    erro: str | None = None,
    utilizador_id: int | None = None,
) -> None:
    """Uma linha por chamada de tool (leitura ou escrita), com o
    identificador de correlação, duração e resultado."""
    registo: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "tipo": "chamada",
        "tool": tool,
        "correlacao": id_correlacao.get(),
        "utilizador_id": utilizador_id,
        "argumentos": resumir_argumentos(argumentos),
        "ok": ok,
        "segundos": round(segundos, 3),
    }
    if erro:
        registo["erro"] = erro[:300]
    _escrever(registo, tool)


def _escrever(registo: dict[str, Any], acao: str) -> None:
    try:
        with _log_path().open("a", encoding="utf-8") as f:
            f.write(json.dumps(registo, ensure_ascii=False, default=str) + "\n")
    except OSError:
        logger.exception(
            "Falha ao escrever no audit log local (%s) — a ação '%s' em si já "
            "tinha sido concluída com sucesso na API Officegest antes desta "
            "falha; só o registo de auditoria é que não foi guardado.",
            _log_path(),
            acao,
        )
