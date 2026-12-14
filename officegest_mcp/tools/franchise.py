"""Tools MCP para o módulo Franchise da API v2.

Notas internas (não vão para o agente):

- As 4 leituras de `/franchise/documents/*` exigem `connection_id` e `date`
  ("Y-m-d"; outro formato dá `422`) e paginam por `page`/`limit`
  (`meta.current_page`, `per_page`, `has_more`). Leem os documentos DA
  PRÓPRIA EMPRESA: o `connection_id` não filtra nada, só é repetido em cada
  linha (identifica a loja junto da sede). A data é um "a partir de":
  cabeçalhos e linhas com data (ou anulação) >= `date`; pagamentos por modo
  com data prevista >= `date`; meios de pagamento com data >= `date`.
  `payment-methods` exige um privilégio próprio.
- `POST /franchise/connections` grava a ligação (url, user, hash, database)
  e devolve-a com o `hash`; não há rota para listar, alterar ou apagar
  ligações. A tool oculta o `hash` na simulação e na resposta.
- `POST /franchise/execute-command` aplica nesta empresa um comando gerado
  pela sede do franchising, sem forma de o MCP validar o conteúdo nem de o
  desfazer: a tool nunca o executa (simula sempre).
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import audit
from ..client import OfficegestClient
from ._shared import simular_escrita, validar_data_iso

_OCULTO = "***"


async def _listar(
    client: OfficegestClient,
    rota: str,
    id_ligacao: int,
    data: str,
    limit: int | None,
    page: int | None,
) -> tuple[list[Any], dict[str, Any]]:
    validar_data_iso(data, "data")
    params: dict[str, Any] = {"connection_id": id_ligacao, "date": data}
    if limit is not None:
        params["limit"] = limit
    if page is not None:
        params["page"] = page
    response = await client.get(f"/franchise/documents/{rota}", params=params)
    resposta = response if isinstance(response, dict) else {}
    meta = resposta.get("meta", {})
    paginacao = {
        "pagina": meta.get("current_page"),
        "por_pagina": meta.get("per_page"),
        "tem_mais": meta.get("has_more"),
    }
    return resposta.get("data") or [], paginacao


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_documentos_franchise(
        id_ligacao: int,
        data: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os cabeçalhos dos documentos de venda desta empresa (loja
        franchisada) a enviar à sede do franchising, com data ou anulação a
        partir de `data`, por tipo e número (`GET /franchise/documents/headers`).
        Exige o módulo Franchise. As linhas estão em
        `listar_linhas_documentos_franchise`; para consultar vendas fora do
        franchising usa `listar_documentos_venda`.

        Args:
            id_ligacao: ID da ligação desta loja na sede do franchising (ex. 7);
                não filtra os documentos, só é repetido em cada linha.
            data: data inicial "AAAA-MM-DD"; devolve os
                documentos desse dia em diante.
            limit: documentos por página; omissão 50, máximo 250.
            page: página a devolver, a começar em 1.

        Returns:
            "documentos": lista de {connection_id, num, tipoop, documentnumber,
            data, total, totalsiva, valoriva, valorpago, anulado, estado,
            codterc, nomefact, ncontribfact}. "pagina", "por_pagina", "tem_mais".

        Erros:
            422 se a data não estiver no formato "AAAA-MM-DD".
        """
        documentos, paginacao = await _listar(client, "headers", id_ligacao, data, limit, page)
        return {"documentos": documentos, **paginacao}

    @mcp.tool()
    async def listar_linhas_documentos_franchise(
        id_ligacao: int,
        data: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as linhas dos documentos de venda desta empresa (loja
        franchisada) a enviar à sede do franchising, com data ou anulação a
        partir de `data`, por tipo, número e linha
        (`GET /franchise/documents/lines`). Exige o módulo Franchise.
        Os cabeçalhos estão em `listar_documentos_franchise` (ligam por `num` e
        `tipoop`).

        Args:
            id_ligacao: ID da ligação desta loja na sede do franchising (ex. 7);
                não filtra as linhas, só é repetido em cada linha.
            data: data inicial "AAAA-MM-DD"; devolve as
                linhas dos documentos desse dia em diante.
            limit: linhas por página; omissão 50, máximo 250.
            page: página a devolver, a começar em 1.

        Returns:
            "linhas": lista de {connection_id, num, tipoop, nlinha, codartigo,
            designacao, codloja, qtd, precouni, iva, discounts, totalsiva,
            valoriva, total, precocustomed, codlote}. "pagina", "por_pagina",
            "tem_mais".

        Erros:
            422 se a data não estiver no formato "AAAA-MM-DD".
        """
        linhas, paginacao = await _listar(client, "lines", id_ligacao, data, limit, page)
        return {"linhas": linhas, **paginacao}

    @mcp.tool()
    async def listar_totais_pagamento_franchise(
        id_ligacao: int,
        data: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista o total recebido por modo de pagamento base (numerário,
        multibanco, ...) desta empresa (loja franchisada), com data prevista a
        partir de `data` (`GET /franchise/documents/payments`). Exige o módulo
        Franchise. Para cada pagamento por documento usa
        `listar_meios_pagamento_franchise`.

        Args:
            id_ligacao: ID da ligação desta loja na sede do franchising (ex. 7);
                não filtra os valores, só é repetido em cada linha.
            data: data inicial "AAAA-MM-DD".
            limit: linhas por página; omissão 50, máximo 250.
            page: página a devolver, a começar em 1.

        Returns:
            "totais": lista de {connection_id, modobase, valor}. "pagina",
            "por_pagina", "tem_mais".

        Erros:
            422 se a data não estiver no formato "AAAA-MM-DD".
        """
        totais, paginacao = await _listar(client, "payments", id_ligacao, data, limit, page)
        return {"totais": totais, **paginacao}

    @mcp.tool()
    async def listar_meios_pagamento_franchise(
        id_ligacao: int,
        data: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os pagamentos de cada documento desta empresa (loja
        franchisada), com meio de pagamento, valor, banco, cheque e caixa, a
        partir de `data` (`GET /franchise/documents/payment-methods`). Exige o
        módulo Franchise e o privilégio de meios de pagamento do franchising.
        Para os totais por modo de pagamento usa
        `listar_totais_pagamento_franchise`.

        Args:
            id_ligacao: ID da ligação desta loja na sede do franchising (ex. 7);
                não filtra os pagamentos, só é repetido em cada linha.
            data: data inicial "AAAA-MM-DD".
            limit: linhas por página; omissão 50, máximo 250.
            page: página a devolver, a começar em 1.

        Returns:
            "pagamentos": lista de {connection_id, num, tipoop, nlinha,
            codmodopag, modopag, valor, codmoeda, banco, ncheque, data, ncaixa,
            caixa}. "pagina", "por_pagina", "tem_mais".

        Erros:
            403 sem o privilégio de meios de pagamento; 422 se a data não
            estiver no formato "AAAA-MM-DD".
        """
        pagamentos, paginacao = await _listar(
            client, "payment-methods", id_ligacao, data, limit, page
        )
        return {"pagamentos": pagamentos, **paginacao}

    @mcp.tool()
    async def criar_ligacao_franchise(
        url: str,
        utilizador: str,
        senha_hash: str,
        base_dados: str,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista uma ligação de franchising a uma loja (endereço, utilizador,
        credencial e base de dados) (`POST /franchise/connections`). Exige o
        módulo Franchise e os privilégios de franchising e de franchisados.
        Simula por omissão: sem `confirm=True` só mostra o pedido. A API não
        permite listar, alterar nem apagar ligações, por isso confirma os
        dados com o utilizador antes de gravar. A credencial nunca é mostrada
        na simulação nem na resposta.

        Args:
            url: endereço da instalação Officegest da loja (ex.
                "https://loja.exemplo.com").
            utilizador: utilizador de acesso da ligação, dado pela loja.
            senha_hash: credencial (hash) de acesso da ligação, dada pela loja.
            base_dados: nome da base de dados da loja.
            confirm: False (omissão) simula; True grava.

        Returns:
            Simulação ({"simulacao", "aviso", "pedido"}) ou "ligacao": {id, url,
            user, database, date_reg, oper_reg}; o `id` é o ID de ligação usado
            nas listagens do franchising.

        Erros:
            403 sem os privilégios; 422 se faltar algum campo.
        """
        corpo = {"url": url, "user": utilizador, "hash": senha_hash, "database": base_dados}
        if not confirm:
            return simular_escrita(
                f"registar a ligação de franchising a '{url}' (base de dados '{base_dados}')",
                "POST", "/franchise/connections", {**corpo, "hash": _OCULTO},
            )
        response = await client.post("/franchise/connections", json=corpo)
        dados = response.get("data") if isinstance(response, dict) else None
        ligacao = dict(dados) if isinstance(dados, dict) else {}
        if "hash" in ligacao:
            ligacao["hash"] = _OCULTO
        audit.registar(
            "criar_ligacao_franchise",
            utilizador_id=await client.ensure_user_id(),
            detalhe={"id": ligacao.get("id"), "url": url, "database": base_dados},
        )
        return {"ligacao": ligacao}

    @mcp.tool()
    async def enviar_comando_franchise(texto_comando: str) -> dict[str, Any]:
        """Mostra o pedido de execução de um comando de franchising nesta
        empresa (`POST /franchise/execute-command`), SEM o executar. Exige o
        módulo Franchise e o privilégio de execução de eventos.
        O comando aplica alterações nesta empresa que não se podem verificar
        antes nem desfazer depois. Por isso esta tool devolve sempre uma
        simulação: a execução fica a cargo da integração de franchising da
        sede, nunca do agente.

        Args:
            texto_comando: comando cifrado gerado pela sede do franchising (texto).

        Returns:
            "simulacao": True, "executado": False, "aviso" e "pedido" (o
            comando aparece só pelo número de caracteres).
        """
        return {
            "simulacao": True,
            "executado": False,
            "aviso": (
                "Nenhuma alteração foi feita. Este comando aplicaria alterações nesta empresa "
                "que não se podem verificar nem desfazer, e não pode ser executado através "
                "deste MCP: a execução tem de ser feita pela integração de franchising da sede."
            ),
            "pedido": {
                "metodo": "POST",
                "endpoint": "/franchise/execute-command",
                "corpo": {"command": f"<{len(texto_comando)} caracteres>"},
            },
        }
