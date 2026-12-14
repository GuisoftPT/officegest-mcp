"""Tools MCP para o módulo `external-agent` do Officegest: lista de intenções
que o módulo de agentes conhece e os respetivos parâmetros.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_intents_agente_externo() -> dict[str, Any]:
        """Lista o catálogo oficial de "intents" de agente da Officegest
        para este tenant — ações descritas em linguagem natural com
        esquema de parâmetros (`GET /external-agent/intents`). Não são
        tools deste MCP nem se executam por aqui: servem de referência,
        sobretudo pelos enums já traduzidos para o tenant (ex. códigos
        de estado de Ordem de Serviço com rótulo). Consulta-os antes de
        adivinhar um valor de enum nas tools de Oficina, Vendas ou
        Entidades.

        Returns:
            Objeto com "intents": lista de {"name" (ex.
            "workshop.list_os"), "label", "description", "params_schema"
            (por parâmetro: "label", "type", "required", "enum",
            "description"), "module" (ex. "oficinas", "vendas"; null no
            intent de recurso), "subscribable" (bool)}.
        """
        response = await client.get("/external-agent/intents")
        return {"intents": response.get("intents", [])}
