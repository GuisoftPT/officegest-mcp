"""Tools MCP para os relatórios da área social da API v2 (`reports/social*`).

Fonte: especificação OpenAPI pública oficial. No ambiente de testes
`GET /reports/social` responde `200` com lista vazia; ocorrências e
medicação dão `403` (módulo SOCIAL inativo), por isso o formato segue a
especificação.

Ocorrências e medicação de utentes são dados de saúde: as descrições das
tools pedem ao agente que só mostre o necessário.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import validar_data_iso


def _validar_datas(**datas: str | None) -> None:
    for nome, valor in datas.items():
        if valor is not None:
            validar_data_iso(valor, nome)


def _sem_nulos(**valores: Any) -> dict[str, Any]:
    return {k: v for k, v in valores.items() if v is not None}


def _e_privada(ocorrencia: Any) -> bool:
    """Marca "private" da ocorrência; na dúvida (valor desconhecido), conta
    como privada para nunca a mostrar num pedido de "só não privadas"."""
    if not isinstance(ocorrencia, dict):
        return True
    valor = ocorrencia.get("private")
    if valor is None or valor is False:
        return False
    if valor is True:
        return True
    return str(valor).strip().upper() not in {"F", "N", "0", "FALSE", ""}


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_relatorios_social() -> dict[str, Any]:
        """Relatórios da área social a que o utilizador tem acesso, conforme
        os módulos ativos da empresa (`GET /reports/social`). Usa para saber
        se os relatórios de ocorrências (`relatorio_ocorrencias_social`) e de
        medicação (`relatorio_medicacao_social`) estão disponíveis. Lista
        vazia = nenhum relatório disponível.

        Returns:
            {"relatorios": lista de relatórios disponíveis}.
        """
        response = await client.get("/reports/social")
        return {"relatorios": response.get("data") or []}

    @mcp.tool()
    async def relatorio_ocorrencias_social(
        id_cliente: int | None = None,
        id_colaborador: int | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        privadas: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Ocorrências registadas sobre utentes da área social (lares, apoio
        social): data, hora, descrição, resolução e colaborador responsável,
        com filtros e paginação (`GET /reports/social/incidents`). Exige o
        módulo Social.

        São dados sensíveis (saúde e vida privada dos utentes): mostra só o
        que o utilizador pediu e não os copies para outros sítios sem ele o
        pedir. As ocorrências marcadas como privadas ("private") merecem
        ainda mais cuidado.

        Args:
            id_cliente: ID interno do utente, que é um cliente (ver
                `procurar_clientes`).
            id_colaborador: ID do colaborador responsável (ver
                `procurar_colaboradores`).
            data_inicio: só ocorrências nesta data ou depois, "AAAA-MM-DD".
            data_fim: só ocorrências nesta data ou antes, "AAAA-MM-DD".
            privadas: true só as privadas; false só as não privadas (as
                privadas nunca são devolvidas, mesmo que a API as envie);
                omitido = todas.
            limit: resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "ocorrencias": lista com "id", "customer" (ID do utente),
            "employee" (ID do colaborador), "date", "hour", "description",
            "resolved", "observations", "private". "pagina", "por_pagina",
            "tem_mais".

        Erros:
            403 se o módulo Social não estiver ativo ou faltar a permissão;
            422 com datas inválidas.
        """
        _validar_datas(data_inicio=data_inicio, data_fim=data_fim)
        params = _sem_nulos(
            customer_id=id_cliente,
            employee_id=id_colaborador,
            from_date=data_inicio,
            to_date=data_fim,
            # "true"/"false" em texto: a API ignora private=0 e devolveria
            # também as privadas; "false" filtra pelas não privadas.
            private=None if privadas is None else ("true" if privadas else "false"),
            limit=limit,
            page=page,
        )
        response = await client.get("/reports/social/incidents", params=params)
        meta = response.get("meta") or {}
        ocorrencias = response.get("data") or []
        if privadas is not None:
            # Segunda barreira: dados de saúde; nunca deixar passar uma
            # ocorrência do tipo contrário ao pedido.
            ocorrencias = [o for o in ocorrencias if _e_privada(o) == privadas]
        return {
            "ocorrencias": ocorrencias,
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def relatorio_medicacao_social(
        id_cliente: int | None = None,
        tipo: str | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Medicação prescrita aos utentes da área social (lares, apoio
        social): medicamento, período, quantidade e tomas por refeição
        (jejum, pequeno-almoço, almoço, lanche, jantar, ceia), com filtros e
        paginação (`GET /reports/social/medicine`). Exige o módulo Social ou
        Lares.

        São dados de saúde, muito sensíveis: mostra só o que o utilizador
        pediu e não os copies para outros sítios sem ele o pedir. Não
        interpretes nem alteres doses: reporta-as como vêm.

        Args:
            id_cliente: ID interno do utente, que é um cliente (ver
                `procurar_clientes`).
            tipo: tipo de medicação, tal como aparece no campo "type".
            data_inicio: só medicação que começa nesta data ou depois,
                "AAAA-MM-DD".
            data_fim: só medicação que termina nesta data ou antes,
                "AAAA-MM-DD".
            limit: resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "medicacao": lista com "id", "customer_id", "type",
            "medication", "start_date", "end_date", "fasting", "breakfast",
            "lunch", "snack", "dinner", "supper", "periodicity", "quantity",
            "observation". "pagina", "por_pagina", "tem_mais".

        Erros:
            403 se o módulo Social/Lares não estiver ativo ou faltar a
            permissão; 422 com datas inválidas.
        """
        _validar_datas(data_inicio=data_inicio, data_fim=data_fim)
        params = _sem_nulos(
            customer_id=id_cliente,
            type=tipo,
            from_date=data_inicio,
            to_date=data_fim,
            limit=limit,
            page=page,
        )
        response = await client.get("/reports/social/medicine", params=params)
        meta = response.get("meta") or {}
        return {
            "medicacao": response.get("data") or [],
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }
