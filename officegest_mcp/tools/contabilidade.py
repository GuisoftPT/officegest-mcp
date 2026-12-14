"""Tools MCP para a contabilidade (`accounting`): centros de custo.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_centros_custo(
        codigo: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista os centros de custo da contabilidade (`GET
        /accounting/cost-centers`). Pagina por cursor, não por número de
        página. Cada centro identifica-se pelo código ("code"), não por
        um ID numérico.

        Args:
            codigo: só o centro de custo com este código exato (ex.
                "CC01").
            limit: máximo de resultados por página.
            cursor: token de paginação: o "cursor_seguinte" (avançar) ou
                "cursor_anterior" (recuar) da chamada anterior; omitido
                devolve a primeira página.

        Returns:
            "centros_custo": lista de {"code" (identificador, para
            `obter_centro_custo`/`atualizar_centro_custo`), "name",
            "start_date", "end_date"}. "cursor_seguinte",
            "cursor_anterior", "tem_mais".
        """
        params: dict[str, Any] = {}
        if codigo is not None:
            params["code"] = codigo
        if limit is not None:
            params["limit"] = limit
        if cursor is not None:
            params["cursor"] = cursor

        response = await client.get("/accounting/cost-centers", params=params)
        meta = response.get("meta", {})
        return {
            "centros_custo": response.get("data", []),
            "cursor_seguinte": meta.get("next"),
            "cursor_anterior": meta.get("previous"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_centro_custo(codigo: str) -> dict[str, Any]:
        """Obtém um centro de custo pelo código (`GET
        /accounting/cost-centers/{code}`). Para ver todos ou procurar o
        código, usa `listar_centros_custo`.

        Args:
            codigo: código do centro de custo (campo "code" de
                `listar_centros_custo`; ex. "CC01"); não pode ser vazio.

        Returns:
            O centro de custo: {"code", "name", "start_date", "end_date",
            "created_at", "updated_at"}.

        Erros:
            404 se não existir centro de custo com esse código.
            `ValueError` se `codigo` for vazio.
        """
        if not codigo.strip():
            raise ValueError(
                "codigo não pode ser uma string vazia — indica o código do "
                "centro de custo (ver listar_centros_custo)."
            )
        response = await client.get(f"/accounting/cost-centers/{codigo}")
        return response.get("data", {})

    @mcp.tool()
    async def criar_centro_custo(
        codigo: str,
        nome: str,
        data_inicio: str | None = None,
        data_fim: str | None = None,
    ) -> dict[str, Any]:
        """Cria um centro de custo da contabilidade (`POST
        /accounting/cost-centers`). O código passa a ser o identificador
        permanente (não pode ser alterado depois); verifica antes em
        `listar_centros_custo` que ainda não existe.

        Args:
            codigo: código único do centro de custo (campo "code"; ex.
                "CC01"), sem "/" nem espaços: esses caracteres tornam o
                registo inacessível às outras tools, por isso a tool
                recusa-os.
            nome: nome do centro de custo.
            data_inicio: início de vigência, "AAAA-MM-DD"; opcional.
            data_fim: fim de vigência, "AAAA-MM-DD"; opcional.

        Returns:
            O centro de custo criado: {"code", "name", "start_date",
            "end_date", "created_at", "updated_at"}.

        Erros:
            `ValueError` se `codigo` tiver "/" ou espaços.
        """
        if "/" in codigo or " " in codigo:
            raise ValueError(
                f"codigo={codigo!r} contém '/' ou espaço — a API aceita a "
                "criação, mas o registo fica inacessível em "
                "obter_centro_custo/atualizar_centro_custo. Escolhe um código "
                "sem estes caracteres."
            )

        dados: dict[str, Any] = {"code": codigo, "name": nome}
        if data_inicio is not None:
            dados["start_date"] = data_inicio
        if data_fim is not None:
            dados["end_date"] = data_fim

        response = await client.post("/accounting/cost-centers", json=dados)
        return (response or {}).get("data", {})

    @mcp.tool()
    async def atualizar_centro_custo(
        codigo: str,
        nome: str | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
    ) -> dict[str, Any]:
        """Atualiza parcialmente um centro de custo (`PUT
        /accounting/cost-centers/{code}`): apesar do verbo PUT, só os
        campos indicados mudam. O código não pode ser alterado.

        Args:
            codigo: código do centro de custo (campo "code" de
                `listar_centros_custo`; ex. "CC01").
            nome: novo nome.
            data_inicio: nova data de início de vigência, "AAAA-MM-DD".
            data_fim: nova data de fim de vigência, "AAAA-MM-DD".

        Returns:
            O centro de custo atualizado, no formato de
            `obter_centro_custo`.

        Erros:
            `ValueError` se `codigo` for vazio ou tiver "/" ou espaços.
        """
        if not codigo.strip() or "/" in codigo or " " in codigo:
            raise ValueError(
                f"codigo={codigo!r} inválido — indica o código exato do centro de custo "
                "(sem '/' nem espaços; ver listar_centros_custo)."
            )
        dados: dict[str, Any] = {}
        if nome is not None:
            dados["name"] = nome
        if data_inicio is not None:
            dados["start_date"] = data_inicio
        if data_fim is not None:
            dados["end_date"] = data_fim

        response = await client.put(f"/accounting/cost-centers/{codigo}", json=dados)
        return (response or {}).get("data", {})
