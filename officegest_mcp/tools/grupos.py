"""Meta-tools para ativar grupos de tools a pedido (padrão "dynamic
toolsets" do GitHub MCP): o servidor arranca só com alguns grupos
(`OFFICEGEST_TOOLSETS`, ver `toolsets.py`) e o agente ativa os outros
quando precisa, em vez de carregar ~330 tools no contexto à partida.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from mcp.server.fastmcp import Context, FastMCP

from ..toolsets import CONTEUDO, DESCRICOES, GRUPOS

# Tem de ter os mesmos nomes de `toolsets.GRUPOS` (há um teste que o confirma).
NomeGrupo = Literal[
    "clientes", "entidades", "stock", "compras", "vendas", "crm", "oficina", "rh",
    "contabilidade", "anexos", "utils", "drive360", "tabelas", "ecoauto", "ecovalor",
    "tickets", "wmso", "franchise", "hotelaria", "rwm", "social", "dms",
]


def register(
    mcp: FastMCP,
    ativar: Callable[[str], list[str]],
    ativos: Callable[[], set[str]],
) -> None:
    """`ativar(grupo)` regista o grupo e devolve os nomes das tools novas;
    `ativos()` devolve os grupos já registados."""

    @mcp.tool()
    async def listar_grupos_tools() -> dict[str, Any]:
        """Lista os grupos de tools deste servidor e diz quais estão ativos
        (`GET` local, sem chamar o ERP). Se precisas de uma área que não está
        ativa (ex. oficina, stock, compras), ativa-a com `ativar_grupo_tools`
        antes de procurar a tool.

        Returns:
            "grupos": lista de {"grupo", "descricao", "inclui" (o que se pode
            pedir com esse grupo), "ativo"}.
        """
        ligados = ativos()
        return {
            "grupos": [
                {
                    "grupo": g,
                    "descricao": DESCRICOES.get(g, ""),
                    "inclui": CONTEUDO.get(g, ""),
                    "ativo": g in ligados,
                }
                for g in GRUPOS
            ]
        }

    @mcp.tool()
    async def ativar_grupo_tools(grupo: NomeGrupo, ctx: Context) -> dict[str, Any]:
        """Ativa um grupo de tools nesta sessão (ex. "oficina" para ordens de
        serviço e viaturas) e devolve os nomes das tools que passaram a estar
        disponíveis. Não altera dados do ERP. O cliente é avisado de que a
        lista de tools mudou; se as tools novas não aparecerem, pede ao
        utilizador para recarregar o servidor ou definir
        `OFFICEGEST_TOOLSETS=todos`.

        Args:
            grupo: grupo a ativar (ver `listar_grupos_tools`).

        Returns:
            "grupo", "tools_novas" (lista de nomes; vazia se já estava ativo
            ou se o módulo Officegest correspondente não está ativo nesta
            empresa) e "aviso".
        """
        novas = ativar(grupo)
        aviso = (
            f"Grupo '{grupo}' ativo: {len(novas)} tools novas."
            if novas
            else f"Grupo '{grupo}' já estava ativo, ou o módulo correspondente não está "
            "ativo nesta empresa."
        )
        if novas:
            try:
                await ctx.session.send_tool_list_changed()
            except Exception:
                aviso += " Não foi possível avisar o cliente; pode ser preciso recarregar."
        return {"grupo": grupo, "tools_novas": novas, "aviso": aviso}
