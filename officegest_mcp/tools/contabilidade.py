"""Tools MCP para a contabilidade (`accounting`): centros de custo.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ..errors import OfficegestNotFoundError
from ._shared import nao_encontrado

_SEM_DATA_INICIO = (
    "A API só aceita a data de fim de vigência acompanhada da data de início: "
    "indica também data_inicio."
)


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_centros_custo(
        codigo: str | None = None,
        pesquisa: str | None = None,
        ativo: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os centros de custo da contabilidade (`GET
        /accounting/cost-centers`). Cada centro identifica-se pelo código
        ("code"), não por um ID numérico.

        Args:
            codigo: só o centro de custo com este código exato (ex.
                "CC01").
            pesquisa: texto a procurar (parcial) no código, no nome ou nas
                datas de vigência.
            ativo: True só os ativos; False só os inativos. Centros sem
                estado gravado ("active" ausente) não aparecem com nenhum
                dos valores.
            limit: máximo de resultados por página (omissão 50).
            page: número da página, a partir de 1.

        Returns:
            "centros_custo": lista de {"code" (identificador, para
            `obter_centro_custo`/`atualizar_centro_custo`), "name",
            "active", "start_date", "end_date"}; "pagina", "por_pagina",
            "tem_mais".
        """
        params: dict[str, Any] = {
            "code": codigo,
            "search": pesquisa,
            "active": None if ativo is None else int(ativo),
            "limit": limit,
            "page": page,
        }
        response = await client.get(
            "/accounting/cost-centers", params={k: v for k, v in params.items() if v is not None}
        )
        meta = response.get("meta", {})
        return {
            "centros_custo": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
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
            O centro de custo: {"code", "name", "active" (ausente se não
            tiver estado gravado), "start_date", "end_date", "created_at",
            "updated_at"}.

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
        ativo: bool | None = None,
    ) -> dict[str, Any]:
        """Cria um centro de custo da contabilidade (`POST
        /accounting/cost-centers`). O código passa a ser o identificador
        permanente (não pode ser alterado depois); verifica antes em
        `listar_centros_custo` que ainda não existe.

        Args:
            codigo: código único do centro de custo (campo "code"; ex.
                "CC01"; até 15 caracteres), sem "/" nem espaços: esses
                caracteres tornam o registo inacessível às outras tools,
                por isso a tool recusa-os.
            nome: nome do centro de custo.
            data_inicio: início de vigência, "AAAA-MM-DD"; opcional.
            data_fim: fim de vigência, "AAAA-MM-DD", igual ou posterior a
                `data_inicio`; exige `data_inicio`.
            ativo: estado do centro de custo; omitido fica sem estado
                gravado.

        Returns:
            O centro de custo criado: {"code", "name", "active",
            "start_date", "end_date", "created_at", "updated_at"}.

        Erros:
            `ValueError` se `codigo` tiver "/" ou espaços, ou se indicares
            `data_fim` sem `data_inicio`. 422 se o código já existir.
        """
        if "/" in codigo or " " in codigo:
            raise ValueError(
                f"codigo={codigo!r} contém '/' ou espaço — a API aceita a "
                "criação, mas o registo fica inacessível em "
                "obter_centro_custo/atualizar_centro_custo. Escolhe um código "
                "sem estes caracteres."
            )
        if data_fim is not None and data_inicio is None:
            raise ValueError(_SEM_DATA_INICIO)

        dados: dict[str, Any] = {"code": codigo, "name": nome}
        if data_inicio is not None:
            dados["start_date"] = data_inicio
        if data_fim is not None:
            dados["end_date"] = data_fim
        if ativo is not None:
            dados["active"] = ativo

        response = await client.post("/accounting/cost-centers", json=dados)
        return (response or {}).get("data", {})

    @mcp.tool()
    async def atualizar_centro_custo(
        codigo: str,
        nome: str | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        ativo: bool | None = None,
    ) -> dict[str, Any]:
        """Atualiza parcialmente um centro de custo (`PUT
        /accounting/cost-centers/{code}`): só os campos indicados mudam
        (a tool completa o nome e a data de início atuais quando a API os
        exige). O código não pode ser alterado. Para o desativar, usa
        `ativo=False`.

        Args:
            codigo: código do centro de custo (campo "code" de
                `listar_centros_custo`; ex. "CC01").
            nome: novo nome.
            data_inicio: nova data de início de vigência, "AAAA-MM-DD".
            data_fim: nova data de fim de vigência, "AAAA-MM-DD", igual ou
                posterior à data de início.
            ativo: True ativa; False desativa.

        Returns:
            O centro de custo atualizado, no formato de
            `obter_centro_custo`.

        Erros:
            `ValueError` se `codigo` for vazio ou tiver "/" ou espaços, se
            não indicares nenhum campo, ou se mudares `data_fim` num centro
            sem data de início (indica também `data_inicio`). 404 se não
            existir centro de custo com esse código.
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
        if ativo is not None:
            dados["active"] = ativo
        if not dados:
            raise ValueError("Indica pelo menos um campo a alterar.")

        endpoint = f"/accounting/cost-centers/{codigo}"
        # A API exige sempre o nome e só aceita a data de fim acompanhada da
        # data de início: completa-se com os valores atuais.
        if nome is None or (data_fim is not None and data_inicio is None):
            try:
                atual = (await client.get(endpoint)).get("data") or {}
            except OfficegestNotFoundError as exc:
                raise nao_encontrado(
                    exc,
                    f"Não existe nenhum centro de custo com o código '{codigo}' "
                    "(ver listar_centros_custo).",
                ) from exc
            dados.setdefault("name", atual.get("name"))
            if data_fim is not None and data_inicio is None:
                if not atual.get("start_date"):
                    raise ValueError(_SEM_DATA_INICIO)
                dados["start_date"] = atual["start_date"]

        response = await client.put(endpoint, json=dados)
        return (response or {}).get("data", {})
