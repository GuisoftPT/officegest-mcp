"""Tools MCP para as permissões do utilizador autenticado e os grupos de
permissões, usadas para saber o que o agente pode fazer antes de tentar.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_modulos_organizacao() -> dict[str, Any]:
        """Lista os módulos e addons ativos na organização (tenant)
        inteira, independentemente do utilizador. Para saber o que as credenciais
        deste servidor podem mesmo usar, usa `verificar_permissoes_agente`.
        Os nomes vêm em português e MAIÚSCULAS (ex. "STOCKS",
        "RHUMANOS"); `verificar_permissoes_agente` usa minúsculas e o
        login usa nomes em inglês: não compares nomes entre fontes
        diferentes sem normalizar.

        Returns:
            Objeto com "modulos_ativos" (lista de strings) e
            "addons_ativos" (lista de strings, pode vir vazia).
        """
        response = await client.get("/ai/organization/permissions")
        data = response.get("data", {})
        return {
            "modulos_ativos": data.get("modules_enabled", []),
            "addons_ativos": data.get("addons_enabled", []),
        }

    @mcp.tool()
    async def verificar_permissoes_agente() -> dict[str, Any]:
        """Mostra o perfil e os módulos que o utilizador Officegest destas
        credenciais (OFFICEGEST_USERNAME) pode efetivamente usar. Para os módulos da organização
        inteira, usa `listar_modulos_organizacao`.

        As credenciais devem ser de um utilizador dedicado com
        permissões mínimas: "e_administrador" True indica acesso a mais
        do que o necessário.

        Returns:
            {"utilizador_id", "perfil" (ex. "Administrador"),
            "e_administrador" (bool), "modulos_organizacao",
            "modulos_utilizador", "modulos_efetivos" (interseção dos
            dois: o que pode mesmo usar)}. Nomes em minúsculas (ex.
            "stocks").

        Erros:
            `ValueError` com autenticação por OFFICEGEST_TOKEN estático
            (não se sabe a que utilizador pertence); requer
            OFFICEGEST_USERNAME/PASSWORD.
        """
        user_id = await client.ensure_user_id()
        if user_id is None:
            raise ValueError(
                "Não foi possível determinar o utilizador destas credenciais "
                "— isto acontece com autenticação por OFFICEGEST_TOKEN "
                "estático (sem login real, não há como saber a que "
                "utilizador o token pertence). Usa "
                "OFFICEGEST_USERNAME/PASSWORD para esta tool funcionar."
            )

        response = await client.get(f"/ai/users/{user_id}/permissions")
        data = response.get("data", {})
        return {
            "utilizador_id": data.get("user_id"),
            "perfil": data.get("perfil"),
            "e_administrador": data.get("is_admin"),
            "modulos_organizacao": data.get("organization_modules", []),
            "modulos_utilizador": data.get("user_modules", []),
            "modulos_efetivos": data.get("effective_modules", []),
        }
