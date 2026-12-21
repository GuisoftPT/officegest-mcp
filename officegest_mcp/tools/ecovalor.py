"""Tools MCP para o módulo Ecovalor (EVM) da API v2.

Implementadas a partir da especificação OpenAPI pública (o módulo não está
ativo no tenant de testes: todas as rotas `/evm/*` dão 403 sem ele).

- `listar_totais_ecovalor`: `GET /evm/articles`, `/evm/customers`,
  `/evm/warehouses` (mesmos filtros, totais de entradas/saídas agrupados).
- `listar_movimentos_ecovalor`: `GET /evm/documents`, `/evm/entries`,
  `/evm/exits` (mesmos filtros e formato; entradas = quantidade > 0,
  saídas = quantidade < 0).
- `obter_metricas_ecovalor`: `GET /evm/metrics` (formato da resposta não
  descrito na especificação: devolve-se o `data` tal como vem).
- `consultar_artigo_ecovalor`: `GET /evm/articles/{article}/documents|
  customers|warehouses`.
- `consultar_cliente_ecovalor`: `GET /evm/customers/{customer}/documents|
  articles` (os documentos trazem `meta.balance`).
- `relatorio_cliente_ecovalor`: `GET /evm/customers/{customer}/report`
  (PDF; a especificação declara `application/json` com uma string, por
  isso aceitam-se as duas formas).

Filtros múltiplos: a API aceita `warehouse_id` (um valor) ou
`warehouse_id[]` (vários); o mesmo para `article_id` e `customer_id`.
Paginação simples (`page`, `limit` até 250, `meta.has_more`).
"""

from __future__ import annotations

import base64
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import segmento_artigo, validar_data_iso

_ROTAS_TOTAIS = {
    "artigo": "/evm/articles",
    "cliente": "/evm/customers",
    "armazem": "/evm/warehouses",
}

_ROTAS_MOVIMENTOS = {
    "todos": "/evm/documents",
    "entradas": "/evm/entries",
    "saidas": "/evm/exits",
}

_VISTAS_ARTIGO = {
    "documentos": "documents",
    "clientes": "customers",
    "armazens": "warehouses",
}

_VISTAS_CLIENTE = {
    "documentos": "documents",
    "artigos": "articles",
}


def _juntar_lista(params: dict[str, Any], chave: str, valores: list[Any] | None) -> None:
    """Um valor vai como `chave`; vários como `chave[]` (forma que a API
    aceita para filtros múltiplos)."""
    if not valores:
        return
    textos = [str(v) for v in valores]
    if len(textos) == 1:
        params[chave] = textos[0]
    else:
        params[f"{chave}[]"] = textos


def _filtros(
    ids_armazem: list[int] | None,
    ids_artigo: list[str] | None,
    ids_cliente: list[int] | None,
    data_inicio: str | None,
    data_fim: str | None,
) -> dict[str, Any]:
    params: dict[str, Any] = {}
    _juntar_lista(params, "warehouse_id", ids_armazem)
    _juntar_lista(params, "article_id", ids_artigo)
    _juntar_lista(params, "customer_id", ids_cliente)
    if data_inicio is not None:
        validar_data_iso(data_inicio, "data_inicio")
        params["date_from"] = data_inicio
    if data_fim is not None:
        validar_data_iso(data_fim, "data_fim")
        params["date_to"] = data_fim
    return params


def _paginacao(params: dict[str, Any], page: int | None, limit: int | None) -> None:
    if page is not None:
        params["page"] = page
    if limit is not None:
        params["limit"] = limit


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_totais_ecovalor(
        agrupar_por: Literal["artigo", "cliente", "armazem"],
        ids_armazem: list[int] | None = None,
        ids_artigo: list[str] | None = None,
        ids_cliente: list[int] | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        page: int | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Totais de ecovalor (quantidade e valor sem IVA de entradas e de
        saídas) agrupados por artigo, cliente ou armazém, com filtros e
        intervalo de datas (`GET /evm/articles`, `GET /evm/customers` ou `GET
        /evm/warehouses`, conforme `agrupar_por`). Serve para "quanto ecovalor
        entrou/saiu por artigo este ano". Para os movimentos um a um, usa
        `listar_movimentos_ecovalor`; para os contadores gerais,
        `obter_metricas_ecovalor`.

        Exige o módulo Ecovalor (EVM) e o privilégio do painel Ecovalor; sem
        eles a API dá 403.

        Args:
            agrupar_por: "artigo", "cliente" ou "armazem".
            ids_armazem: só movimentos destes armazéns (IDs de
                `listar_armazens`), ex. [1, 2].
            ids_artigo: só movimentos destes artigos (referências de
                `procurar_artigos`), ex. ["REF-001"].
            ids_cliente: só movimentos destes clientes (IDs de
                `procurar_clientes`), ex. [42].
            data_inicio: primeira data incluída, "AAAA-MM-DD".
            data_fim: última data incluída, "AAAA-MM-DD".
            page: número da página, a partir de 1 (omissão: 1).
            limit: resultados por página (omissão 50, máximo 250).

        Returns:
            "totais": lista com a chave do grupo (article_id e description;
            customer_id e customer_name; ou warehouse_id e warehouse_name) e
            entry_quantity, entry_total_without_vat, exit_quantity,
            exit_total_without_vat. "pagina", "por_pagina", "tem_mais".

        Erros:
            403 sem o módulo Ecovalor ou sem permissão. 422 com datas ou
            filtros inválidos.
        """
        params = _filtros(ids_armazem, ids_artigo, ids_cliente, data_inicio, data_fim)
        _paginacao(params, page, limit)
        response = await client.get(_ROTAS_TOTAIS[agrupar_por], params=params)
        meta = response.get("meta", {})
        return {
            "totais": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_movimentos_ecovalor(
        tipo: Literal["todos", "entradas", "saidas"] = "todos",
        ids_armazem: list[int] | None = None,
        ids_artigo: list[str] | None = None,
        ids_cliente: list[int] | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        page: int | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Movimentos de ecovalor (documentos com artigos sujeitos a ecovalor)
        de todos os artigos e clientes, do mais antigo para o mais recente,
        com filtros e intervalo de datas (`GET /evm/documents`, `GET
        /evm/entries` ou `GET /evm/exits`, conforme `tipo`). Para os
        movimentos de um só artigo ou cliente, do mais recente para o mais
        antigo, usa `consultar_artigo_ecovalor` ou `consultar_cliente_ecovalor`;
        para totais agrupados, `listar_totais_ecovalor`.

        Exige o módulo Ecovalor (EVM); sem ele a API dá 403. "entradas" e
        "saidas" exigem ainda o privilégio do movimento respetivo.

        Args:
            tipo: "todos" (omissão), "entradas" (quantidade > 0) ou "saidas"
                (quantidade < 0).
            ids_armazem: só movimentos destes armazéns (IDs de
                `listar_armazens`), ex. [1, 2].
            ids_artigo: só movimentos destes artigos (referências de
                `procurar_artigos`), ex. ["REF-001"].
            ids_cliente: só movimentos destes clientes (IDs de
                `procurar_clientes`), ex. [42].
            data_inicio: primeira data incluída, "AAAA-MM-DD".
            data_fim: última data incluída, "AAAA-MM-DD".
            page: número da página, a partir de 1 (omissão: 1).
            limit: resultados por página (omissão 50, máximo 250).

        Returns:
            "movimentos": lista com customer_id, customer_name, article_id,
            description, display_document_number (número legível),
            operation_type, date, quantity, warehouse_id, warehouse_name,
            unit_price, total_without_vat e running_quantity (acumulado sobre
            todos os movimentos do filtro, não só desta página). "pagina",
            "por_pagina", "tem_mais".

        Erros:
            403 sem o módulo Ecovalor ou sem permissão. 422 com datas ou
            filtros inválidos.
        """
        params = _filtros(ids_armazem, ids_artigo, ids_cliente, data_inicio, data_fim)
        _paginacao(params, page, limit)
        response = await client.get(_ROTAS_MOVIMENTOS[tipo], params=params)
        meta = response.get("meta", {})
        return {
            "movimentos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_metricas_ecovalor(
        ids_armazem: list[int] | None = None,
        ids_artigo: list[str] | None = None,
        ids_cliente: list[int] | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
    ) -> dict[str, Any]:
        """Contadores do painel Ecovalor (totais gerais de entradas e saídas)
        para os filtros indicados (`GET /evm/metrics`). Para totais por
        artigo, cliente ou armazém, usa `listar_totais_ecovalor`.

        Exige o módulo Ecovalor (EVM) e o privilégio do painel Ecovalor; sem
        eles a API dá 403.

        Args:
            ids_armazem: só movimentos destes armazéns (IDs de
                `listar_armazens`), ex. [1, 2].
            ids_artigo: só movimentos destes artigos (referências de
                `procurar_artigos`), ex. ["REF-001"].
            ids_cliente: só movimentos destes clientes (IDs de
                `procurar_clientes`), ex. [42].
            data_inicio: primeira data incluída, "AAAA-MM-DD".
            data_fim: última data incluída, "AAAA-MM-DD".

        Returns:
            "metricas": os contadores tal como a API os devolve.

        Erros:
            403 sem o módulo Ecovalor ou sem permissão.
        """
        params = _filtros(ids_armazem, ids_artigo, ids_cliente, data_inicio, data_fim)
        response = await client.get("/evm/metrics", params=params)
        metricas = response.get("data", response) if isinstance(response, dict) else response
        return {"metricas": metricas}

    @mcp.tool()
    async def consultar_artigo_ecovalor(
        id_artigo: str,
        vista: Literal["documentos", "clientes", "armazens"] = "documentos",
        page: int | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Ecovalor de UM artigo: os documentos onde entrou ou saiu (do mais
        recente para o mais antigo), ou os totais de entradas e saídas por
        cliente ou por armazém (`GET /evm/articles/{id}/documents`,
        `/customers` ou `/warehouses`, conforme `vista`). Sem filtro de datas:
        para um período, usa `listar_movimentos_ecovalor` ou
        `listar_totais_ecovalor` com `ids_artigo`.

        Exige o módulo Ecovalor (EVM) e permissão de consulta de artigos; sem
        eles a API dá 403.

        Args:
            id_artigo: referência do artigo (string, ex. "REF-001"), de
                `procurar_artigos`.
            vista: "documentos" (omissão), "clientes" ou "armazens".
            page: número da página, a partir de 1 (omissão: 1).
            limit: resultados por página (omissão 50, máximo 250).

        Returns:
            "linhas": com "documentos", customer_id, customer_name,
            display_document_number, operation_type, date, quantity,
            warehouse_id, warehouse_name, unit_price, total_without_vat; com
            "clientes" ou "armazens", o cliente ou armazém e entry_quantity,
            entry_total_without_vat, exit_quantity, exit_total_without_vat.
            "pagina", "por_pagina", "tem_mais".

        Erros:
            403 sem o módulo Ecovalor ou sem permissão.
        """
        params: dict[str, Any] = {}
        _paginacao(params, page, limit)
        response = await client.get(
            f"/evm/articles/{segmento_artigo(id_artigo)}/{_VISTAS_ARTIGO[vista]}", params=params
        )
        meta = response.get("meta", {})
        return {
            "linhas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def consultar_cliente_ecovalor(
        id_cliente: int,
        vista: Literal["documentos", "artigos"] = "documentos",
        page: int | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Ecovalor de UM cliente: os documentos com ecovalor (do mais
        recente para o mais antigo) e o saldo, ou os totais de entradas e
        saídas por artigo (`GET /evm/customers/{id}/documents` ou
        `/articles`, conforme `vista`). Sem filtro de datas: para um período,
        usa `listar_movimentos_ecovalor` ou `listar_totais_ecovalor` com
        `ids_cliente`; para o relatório em PDF, `relatorio_cliente_ecovalor`.

        Exige o módulo Ecovalor (EVM) e permissão de consulta de clientes;
        sem eles a API dá 403.

        Args:
            id_cliente: ID interno do cliente, de `procurar_clientes`.
            vista: "documentos" (omissão) ou "artigos".
            page: número da página, a partir de 1 (omissão: 1).
            limit: resultados por página (omissão 50, máximo 250).

        Returns:
            "linhas": com "documentos", article_id, description,
            display_document_number, operation_type, date, quantity,
            warehouse_id, warehouse_description, unit_price,
            total_without_vat, running_quantity; com "artigos", article_id,
            description, entry_quantity, entry_total_without_vat,
            exit_quantity, exit_total_without_vat. "saldo" (só com
            "documentos": quantity e total_without_vat sobre todos os
            movimentos do cliente). "pagina", "por_pagina", "tem_mais".

        Erros:
            403 sem o módulo Ecovalor ou sem permissão. 404 se o cliente não
            existir.
        """
        params: dict[str, Any] = {}
        _paginacao(params, page, limit)
        response = await client.get(
            f"/evm/customers/{id_cliente}/{_VISTAS_CLIENTE[vista]}", params=params
        )
        meta = response.get("meta", {})
        return {
            "linhas": response.get("data", []),
            "saldo": meta.get("balance"),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def relatorio_cliente_ecovalor(
        id_cliente: int,
        data_inicio: str,
        data_fim: str,
        ids_armazem: list[int] | None = None,
        ids_artigo: list[str] | None = None,
    ) -> dict[str, Any]:
        """Relatório de ecovalor de um cliente em PDF, para enviar ou
        arquivar (`GET /evm/customers/{id}/report`). Devolve o ficheiro em
        base64; um PDF maior do que o limite de resposta do servidor chega
        sem o conteúdo. Para ler os valores, usa `consultar_cliente_ecovalor`
        ou `listar_movimentos_ecovalor` com `ids_cliente`.

        Exige o módulo Ecovalor (EVM) e permissão de consulta de clientes;
        sem eles a API dá 403.

        Args:
            id_cliente: ID interno do cliente, de `procurar_clientes`.
            data_inicio: primeira data incluída, "AAAA-MM-DD"
                (obrigatória).
            data_fim: última data incluída, "AAAA-MM-DD" (obrigatória; igual
                ou posterior a `data_inicio`).
            ids_armazem: só estes armazéns (IDs de `listar_armazens`), ex.
                [1, 2].
            ids_artigo: só estes artigos (referências de `procurar_artigos`),
                ex. ["REF-001"].

        Returns:
            "tipo_mime" ("application/pdf"), "tamanho_bytes" e "pdf_base64".

        Erros:
            403 sem o módulo Ecovalor ou sem permissão. 404 se o cliente não
            existir.
        """
        if not data_inicio or not data_fim:
            raise ValueError(
                "O relatório de ecovalor exige data_inicio e data_fim "
                "(\"AAAA-MM-DD\")."
            )
        params = _filtros(ids_armazem, ids_artigo, None, data_inicio, data_fim)
        if data_fim < data_inicio:
            raise ValueError("data_fim tem de ser igual ou posterior a data_inicio.")
        response = await client.request(
            "GET", f"/evm/customers/{id_cliente}/report", params=params
        )
        conteudo = response.content
        if not conteudo.startswith(b"%PDF") and "json" in response.headers.get(
            "content-type", ""
        ):
            corpo = response.json()
            dados = corpo.get("data", corpo) if isinstance(corpo, dict) else corpo
            texto = dados if isinstance(dados, str) else ""
            if texto.startswith("data:") and "," in texto:
                texto = texto.split(",", 1)[1]
            try:
                conteudo = base64.b64decode(texto, validate=True)
            except ValueError:
                conteudo = b""
        if not conteudo.startswith(b"%PDF"):
            raise ValueError(
                "A API não devolveu um PDF para o relatório de ecovalor deste cliente. "
                "Usa `consultar_cliente_ecovalor` para obter os valores."
            )
        return {
            "tipo_mime": "application/pdf",
            "tamanho_bytes": len(conteudo),
            "pdf_base64": base64.b64encode(conteudo).decode("ascii"),
        }
