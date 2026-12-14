"""Tools MCP para a integração Drive360 (fotografia e vídeo 360º de
viaturas). Só leitura: as credenciais nunca são devolvidas em claro.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def obter_definicoes_drive360() -> dict[str, Any]:
        """Obtém as definições da integração Drive360 (fotografia/vídeo
        360º de viaturas) deste tenant (`PATCH /drive360/settings` com
        corpo vazio, que só lê e não altera nada). Só leitura: este MCP
        não altera estas definições. As credenciais nunca vêm em claro.

        Returns:
            Só "url" (endereço do serviço Drive360 configurado),
            "username", e "has_password"/"has_hash"/"has_token" (bool —
            se cada credencial está definida; o valor nunca é
            devolvido). Campos que a API não devolva vêm a `None`.
        """
        response = await client.patch("/drive360/settings", json={})
        dados = (response or {}).get("data") or {}
        # Só estes campos chegam ao agente: qualquer outro que a API venha a
        # devolver (ex. uma credencial em claro) fica de fora.
        return {
            "url": dados.get("url"),
            "username": dados.get("username"),
            "has_password": dados.get("has_password"),
            "has_hash": dados.get("has_hash"),
            "has_token": dados.get("has_token"),
        }
