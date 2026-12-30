"""Tools MCP para os relatórios agregados de vendas (`sales/reports/*`).
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ..errors import OfficegestNotFoundError
from . import _agregados as agregados
from ._shared import (
    acrescentar_dias_atraso,
    mesclar_extra,
    nao_encontrado,
    obter_rota_recente_completa,
    ordenacao_por_vencimento,
    validar_data_iso,
)

AgrupamentoGeralDocumentos = Literal[
    "customer", "document", "employee", "salesperson", "series", "zone",
    "customer_classification",
]
OrdemGrupos = Literal["code", "label", "total_without_vat", "vat_value", "total", "document_count"]


def _sem_nulos(**valores: Any) -> dict[str, Any]:
    return {k: v for k, v in valores.items() if v is not None}


def _params_geral_documentos(
    *,
    data_inicio: str | None,
    data_fim: str | None,
    conjunto: str | None,
    tipos_documento: list[str] | None,
    ids_clientes: list[int] | None,
    series: list[str] | None,
    filtrar_por: str | None,
    anulados: str | None,
    ordenar_por: str | None,
    sentido: str | None,
    limit: int | None,
    page: int | None,
    extra: dict[str, Any] | None,
    **outros: Any,
) -> dict[str, Any]:
    """Parâmetros comuns aos três relatórios "Geral Documentos"; as listas
    vão como `chave[]` repetida, que é o formato que a API aceita."""
    if data_inicio is not None:
        validar_data_iso(data_inicio, "data_inicio")
    if data_fim is not None:
        validar_data_iso(data_fim, "data_fim")
    params = _sem_nulos(
        start_date=data_inicio,
        end_date=data_fim,
        preset=conjunto,
        filter_by=filtrar_por,
        canceled=anulados,
        order=ordenar_por,
        sorder=sentido,
        limit=limit,
        page=page,
        **outros,
    )
    for chave, valores in (
        ("document_types[]", tipos_documento),
        ("customers[]", ids_clientes),
        ("series[]", series),
    ):
        if valores:
            params[chave] = valores
    mesclar_extra(params, extra)
    return params


# Linhas e grupos do relatório "Artigos por documento" de vendas.
_CAMPOS_LINHA_VENDA = (
    "document_type", "document_number", "date", "customer_id", "name", "article_id",
    "description", "quantity", "selling_price", "total_without_vat", "credit", "canceled",
)


def _params_linhas_venda(
    *,
    data_inicio: str | None,
    data_fim: str | None,
    id_cliente: int | None,
    matricula: str | None,
    tipo_documento: str | None,
    tipos_documento: list[str] | None,
    familias: list[str] | None,
    artigos: list[str] | None,
    so_conta_corrente: bool,
    incluir_anulados: bool,
    serie: str | None = None,
    id_comercial: int | None = None,
    id_colaborador: int | None = None,
    nif_cliente: str | None = None,
) -> dict[str, Any]:
    """Filtros comuns às linhas e aos grupos de "Artigos por documento"
    (`familias` já em códigos)."""
    if data_inicio is not None:
        validar_data_iso(data_inicio, "data_inicio")
    if data_fim is not None:
        validar_data_iso(data_fim, "data_fim")
    if artigos and len(artigos) > agregados.MAX_ARTIGOS_FILTRO:
        raise ValueError(f"artigos aceita no máximo {agregados.MAX_ARTIGOS_FILTRO} códigos por pedido.")
    params = _sem_nulos(
        start_date=data_inicio,
        end_date=data_fim,
        customer_id=id_cliente,
        plate=matricula,
        serie=serie,
        vendor_code=id_comercial,
        employee_code=id_colaborador,
        customer_tax_id=nif_cliente,
    )
    if tipo_documento is not None:
        params["filter[type_saft]"] = tipo_documento
    for chave, valores in (
        ("filter[document_types][]", tipos_documento),
        ("filter[families][]", familias),
        ("filter[articles][]", artigos),
    ):
        if valores:
            params[chave] = valores
    if so_conta_corrente:
        params["updated_current_account"] = "true"
    if not incluir_anulados:
        params["canceled"] = "false"
    return params


async def _geral_documentos(
    client: OfficegestClient, relatorio: str, params: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """`GET /sales/reports/general-documents/{relatorio}`, devolvendo
    `data` e `meta`; o 404 de rota inexistente passa a dizê-lo."""
    try:
        response = await client.get(f"/sales/reports/general-documents/{relatorio}", params=params)
    except OfficegestNotFoundError as exc:
        raise nao_encontrado(
            exc,
            "Este relatório ainda não está disponível na versão da API desta empresa.",
        ) from exc
    return response.get("data") or {}, response.get("meta") or {}


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def obter_objetivo_mensal_vendas(
        mes: int | None = None,
        ano: int | None = None,
        id_colaborador: int | None = None,
        id_comercial: int | None = None,
    ) -> dict[str, Any]:
        """Objetivo de vendas de um mês e quanto já foi vendido face a ele
        (`GET /sales/reports/monthly-goal`) — responde a "estamos a
        cumprir o objetivo?". Para a empresa inteira (sem `id_colaborador`
        nem `id_comercial`), um colaborador ou um comercial. Para
        objetivos de faturação ou de margem por série de faturação, usa
        `relatorio_objetivos_por_serie`; para o faturado sem objetivo,
        `resumo_vendas`.

        Sem objetivo definido, a API devolve `goal: 0` e
        `percentage_achieved: null`; `achieved` continua a ser o valor
        real vendido.

        Args:
            mes: mês (1-12); omitido = mês corrente do servidor.
            ano: ano (ex. 2026); omitido = ano corrente.
            id_colaborador: ID do colaborador (ver
                `procurar_colaboradores`); exclusivo com `id_comercial`.
            id_comercial: código do comercial/vendedor (ver
                `procurar_comerciais`); exclusivo com `id_colaborador`.

        Returns:
            {"employee_id", "commercial_id", "year", "month", "goal"
            (objetivo, sem IVA), "achieved" (vendido, sem IVA, notas de
            crédito subtraídas), "percentage_achieved", "remaining",
            "percentage_remaining"}.

        Erros:
            `ValueError` se passares `id_colaborador` e `id_comercial`
            ao mesmo tempo.
        """
        if id_colaborador is not None and id_comercial is not None:
            raise ValueError(
                "id_colaborador e id_comercial são mutuamente exclusivos — "
                "indica só um (ou nenhum, para o objetivo da empresa)."
            )
        response = await client.get(
            "/sales/reports/monthly-goal",
            params=_sem_nulos(
                month=mes, year=ano, employee_id=id_colaborador, commercial_id=id_comercial
            ),
        )
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_objetivos_por_serie(
        metrica: Literal["sales", "profit"],
        ano: int | None = None,
        mes: int | None = None,
    ) -> dict[str, Any]:
        """Objetivos de faturação ou de margem por série de faturação e
        quanto de cada um já foi atingido, num mês ou num ano (`GET
        /sales/reports/goals-by-billing-series`). Para o objetivo mensal
        da empresa, de um colaborador ou de um comercial, usa
        `obter_objetivo_mensal_vendas`.

        Só aparecem séries com objetivo configurado para a janela e a que
        o utilizador tem acesso; uma lista vazia é uma resposta válida.
        Sem `mes`, devolve os objetivos ANUAIS, que são registos próprios
        e não a soma dos doze mensais.

        Args:
            metrica: "sales" (objetivos de faturação: vendas líquidas sem
                IVA) ou "profit" (objetivos de margem). Obrigatório.
            ano: ano (ex. 2026); omitido = ano corrente.
            mes: mês (1-12); omitido = objetivos anuais.

        Returns:
            {"metric", "year", "month", "series": [...]} — cada série com
            o objetivo e o atingido; `achieved` pode ser negativo (notas
            de crédito), as percentagens vêm limitadas a 0-100.
        """
        response = await client.get(
            "/sales/reports/goals-by-billing-series",
            params=_sem_nulos(metric=metrica, year=ano, month=mes),
        )
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_margem(
        mes: int | None = None,
        ano: int | None = None,
        mes_inicio: int | None = None,
        ano_inicio: int | None = None,
        mes_fim: int | None = None,
        ano_fim: int | None = None,
    ) -> dict[str, Any]:
        """Vendas líquidas (sem IVA) e margem de lucro em valor de um mês
        ou intervalo de meses completos, num único total (não por mês)
        (`GET /sales/reports/profit`) — responde a "qual foi a margem?".
        Não devolve percentagem: calcula-a como `profit / total * 100`.
        Para margem por família de artigo, usa
        `relatorio_margem_por_familia`; para a margem das mercadorias no
        mês/ano corrente, `resumo_vendas`.

        Usa `mes`/`ano` OU o intervalo `mes_inicio`..`ano_fim`. Só conta
        documentos que atualizam conta corrente, não anulados, não
        recibos, não adiantamentos e com linhas. Os totais podem ser 0 ou
        negativos.

        Args:
            mes: mês único (1-12); exclusivo com o intervalo. Sem nenhum
                parâmetro, usa o mês corrente.
            ano: ano do mês único (ex. 2026); exclusivo com o intervalo.
            mes_inicio: mês inicial do intervalo (1-12); omitido = três
                meses antes do fim.
            ano_inicio: ano inicial do intervalo; omitido = três meses
                antes do fim.
            mes_fim: mês final do intervalo (1-12); omitido = mês
                corrente.
            ano_fim: ano final do intervalo; omitido = ano corrente.

        Returns:
            {"month", "year" (só quando a janela é um mês), "from_month",
            "from_year", "to_month", "to_year" (janela usada), "total"
            (vendas sem IVA), "profit" (margem em valor)}.

        Erros:
            `ValueError` se combinares `mes`/`ano` com o intervalo; 422
            se o início for depois do fim.
        """
        forma_mes = mes is not None or ano is not None
        forma_intervalo = any(
            v is not None for v in (mes_inicio, ano_inicio, mes_fim, ano_fim)
        )
        if forma_mes and forma_intervalo:
            raise ValueError(
                "mes/ano não podem ser combinados com mes_inicio/ano_inicio/"
                "mes_fim/ano_fim — usa uma das duas formas."
            )
        response = await client.get(
            "/sales/reports/profit",
            params=_sem_nulos(
                month=mes,
                year=ano,
                from_month=mes_inicio,
                from_year=ano_inicio,
                to_month=mes_fim,
                to_year=ano_fim,
            ),
        )
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_margem_por_familia(
        mes: int | None = None,
        ano: int | None = None,
    ) -> dict[str, Any]:
        """Margem de lucro em valor de um mês completo, por família de
        artigo (`GET /sales/reports/profit-by-article-family`). Só
        devolve a margem (sem vendas, por isso sem margem %). Para a
        margem total da empresa e as vendas, usa `relatorio_margem`; para
        vendas (não margem) por família, `relatorio_vendas_por_familia`.

        O total desta tool NÃO reconcilia com `relatorio_margem`: aqui
        soma-se a margem das LINHAS, lá a do DOCUMENTO. Linhas cujo
        artigo não tem família caem numa única entrada com
        `family_code: null`.

        Args:
            mes: mês (1-12); omitido = mês corrente.
            ano: ano (ex. 2026); omitido = ano corrente.

        Returns:
            {"month", "year", "families": [{"family_code",
            "family_name", "profit"}]} — `profit` pode ser negativo.
        """
        response = await client.get(
            "/sales/reports/profit-by-article-family",
            params=_sem_nulos(month=mes, year=ano),
        )
        return response.get("data", {})

    @mcp.tool()
    async def resumo_vendas() -> dict[str, Any]:
        """Faturação (sem IVA) do mês corrente, do mês anterior, média
        mensal do ano e total do ano, numa só chamada (`GET
        /sales/reports/sales-summary`) — a tool para "quanto faturámos
        este mês/ano?". Quatro linhas: faturação, mercadorias, serviços e
        margem das mercadorias, cada uma com detalhe por série. Para
        outros períodos, usa `relatorio_vendas_diarias` (por dia),
        `relatorio_vendas_por_serie` (dia ou mês) ou
        `relatorio_vendas_por_ano`; para o objetivo,
        `obter_objetivo_mensal_vendas`.

        Sem parâmetros (janelas do relógio do servidor). `billing` é um
        total por documento e `goods`/`services` são por linha, por isso
        não somam necessariamente o mesmo. `null` = sem documentos na
        janela; `0` = documentos que somam zero.

        Returns:
            {"as_of", "current_month", "previous_month",
            "monthly_average", "current_year" (as janelas), "rows":
            [{"kind" ("billing"/"goods"/"services"/"goods_profit"), os
            mesmos quatro campos com os valores, "series" (por série)}]}.
        """
        response = await client.get("/sales/reports/sales-summary")
        return response.get("data", {})

    @mcp.tool()
    async def resumo_fluxo_caixa() -> dict[str, Any]:
        """Recebimentos de clientes e pagamentos a fornecedores lado a
        lado, para o mês corrente, o mês anterior, a média mensal do ano
        e o total do ano (`GET /sales/reports/cash-flow-summary`). Para a
        faturação, usa `resumo_vendas`; para o que está por receber ou
        por pagar, `relatorio_maiores_devedores` /
        `relatorio_maiores_credores`.

        Sem parâmetros (janelas do relógio do servidor). `rows` tem
        sempre duas entradas: recebimentos primeiro, depois pagamentos.
        `null` = sem documentos na janela; `0` = documentos que somam
        zero.

        Returns:
            Mesmo formato de `resumo_vendas`, com `rows[].kind`
            "receipts"/"payments".
        """
        response = await client.get("/sales/reports/cash-flow-summary")
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_vendas_por_serie(
        data_inicio: str | None = None,
        data_fim: str | None = None,
        granularidade: Literal["day", "month"] | None = None,
    ) -> dict[str, Any]:
        """Vendas líquidas (notas de crédito subtraídas) por série de
        faturação, dia a dia ou mês a mês, numa janela de datas à escolha
        (`GET /sales/reports/sales-by-billing-series`) — para evolução e
        comparação entre séries. Para o total diário sem detalhe por
        série, usa `relatorio_vendas_diarias`; para o mês/ano corrente
        num só número, `resumo_vendas`; para objetivos por série,
        `relatorio_objetivos_por_serie`.

        Janela inclusiva nos dois extremos. Períodos sem vendas vêm a
        zero, alinhados com `dates`.

        Args:
            data_inicio: "AAAA-MM-DD". Com as datas omitidas: últimos 30
                dias com "day", últimos 12 meses com "month".
            data_fim: "AAAA-MM-DD"; omitida = hoje.
            granularidade: "day" (omissão) ou "month".

        Returns:
            {"granularity", "start_date", "end_date", "days", "dates",
            "series": [{"serie", "name", "total", "daily" (alinhado com
            "dates")}], "totals_by_date", "total"}.
        """
        response = await client.get(
            "/sales/reports/sales-by-billing-series",
            params=_sem_nulos(start_date=data_inicio, end_date=data_fim, granularity=granularidade),
        )
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_vendas_diarias(
        data_inicio: str | None = None,
        data_fim: str | None = None,
        id_colaborador: int | None = None,
    ) -> dict[str, Any]:
        """Total de vendas líquidas (sem IVA) por dia, numa janela até 90
        dias, com zeros nos dias sem vendas (`GET /sales/reports/sales`)
        — da empresa ou de um só colaborador. Para detalhe por série ou
        totais mensais, usa `relatorio_vendas_por_serie`; para totais por
        ano, `relatorio_vendas_por_ano`; para o mês/ano corrente,
        `resumo_vendas`.

        Máximo de 90 dias entre `data_inicio` e `data_fim` (mais dá 422):
        para períodos maiores, divide em blocos.

        Args:
            data_inicio: "AAAA-MM-DD"; omitida = 30 dias antes de hoje.
            data_fim: "AAAA-MM-DD"; omitida = hoje.
            id_colaborador: ID do colaborador (ver
                `procurar_colaboradores`); omitido = todos.

        Returns:
            {"vendas_por_dia": {"AAAA-MM-DD": total}}.
        """
        response = await client.get(
            "/sales/reports/sales",
            params=_sem_nulos(start_date=data_inicio, end_date=data_fim, employee_id=id_colaborador),
        )
        return {"vendas_por_dia": response.get("data", {})}

    @mcp.tool()
    async def relatorio_vendas_por_ano(id_cliente: int | None = None) -> dict[str, Any]:
        """Vendas líquidas (sem IVA, notas de crédito subtraídas) por ano
        civil, sobre todo o histórico, da empresa ou de um só cliente
        (`GET /sales/reports/sales-by-year`) — para "quanto faturámos por
        ano" ou "quanto nos comprou o cliente X". Para o mês/ano corrente
        com média mensal, usa `resumo_vendas`; para os maiores clientes
        de um ano, `relatorio_top_clientes`.

        Args:
            id_cliente: ID interno do cliente (ver `procurar_clientes`);
                omitido = toda a empresa.

        Returns:
            {"anos": [{"year", "total"}]}, por ano ascendente.
        """
        response = await client.get(
            "/sales/reports/sales-by-year", params=_sem_nulos(customer_id=id_cliente)
        )
        return {"anos": response.get("data", [])}

    @mcp.tool()
    async def relatorio_vendas_por_familia(limit: int | None = None) -> dict[str, Any]:
        """Vendas líquidas (sem IVA) por família raiz de artigo, sobre
        TODO o histórico — sem janela de datas (`GET
        /sales/reports/sales-by-article-family`), por total descendente.
        Para um período (esta semana, um mês, um trimestre), usa
        `relatorio_vendas_por_grupo` com `agrupar_por="family"`; para a
        margem por família num mês, `relatorio_margem_por_familia`. Artigos
        sem família não entram.

        Args:
            limit: número de famílias a devolver; omissão da API: 10.

        Returns:
            {"familias": [{"family_code", "family_name", "total"}]}.
        """
        response = await client.get(
            "/sales/reports/sales-by-article-family", params=_sem_nulos(limit=limit)
        )
        return {"familias": response.get("data", [])}

    @mcp.tool()
    async def relatorio_top_clientes(
        ano: int | None = None,
        mes: int | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Maiores clientes por vendas líquidas (sem IVA) num ano ou num
        mês, com o peso de cada um (`GET /sales/reports/top-customers`).
        Para outro período (uma semana, um trimestre, datas à escolha),
        usa `relatorio_vendas_por_grupo` com `agrupar_por="customer"`. Para
        a evolução anual de um cliente, usa
        `relatorio_vendas_por_ano`; para quem nos deve dinheiro,
        `relatorio_maiores_devedores`.

        Args:
            ano: ano (ex. 2026); omitido = ano corrente.
            mes: mês (1-12) para restringir a um mês do ano; omitido =
                ano inteiro.
            limit: número de clientes; omissão 5, máximo 25 (mais dá
                422).

        Returns:
            {"year", "month", "customers": [{"customer_id",
            "customer_name", "total", "percentage" (peso no conjunto
            devolvido)}], "total"}.
        """
        response = await client.get(
            "/sales/reports/top-customers", params=_sem_nulos(year=ano, month=mes, limit=limit)
        )
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_artigos_mais_vendidos(limit: int | None = None) -> dict[str, Any]:
        """Artigos mais vendidos por total líquido (sem IVA) em TODO o
        histórico — a API não aceita janela de datas, por isso não serve
        para "os mais vendidos este mês" (`GET
        /sales/reports/top-selling-articles`). Só artigos normais (tipo
        "N"), em documentos não anulados que atualizam conta corrente.
        Para os mais vendidos num período, usa `relatorio_vendas_por_grupo`
        com `agrupar_por="article"` (por total ou por quantidade).

        Args:
            limit: número de artigos a devolver; omissão da API: 15.

        Returns:
            {"artigos": [{"article_code", "article_name", "total"}]}.
        """
        response = await client.get(
            "/sales/reports/top-selling-articles", params=_sem_nulos(limit=limit)
        )
        return {"artigos": response.get("data", [])}

    @mcp.tool()
    async def relatorio_artigos_por_documento_venda(
        data_inicio: str | None = None,
        data_fim: str | None = None,
        id_cliente: int | None = None,
        matricula: str | None = None,
        tipo_documento: str | None = None,
        tipos_documento: list[str] | None = None,
        numero_documento: str | None = None,
        familias: list[str] | None = None,
        artigos: list[str] | None = None,
        so_conta_corrente: bool = True,
        incluir_anulados: bool = False,
        detalhado: bool = False,
        limit: int | None = None,
        page: int | None = None,
        serie: str | None = None,
        id_comercial: int | None = None,
        id_colaborador: int | None = None,
        nif_cliente: str | None = None,
        marcas: list[str] | None = None,
        tipos_artigo: list[Literal["N", "S", "O"]] | None = None,
    ) -> dict[str, Any]:
        """Linhas de artigo vendidas num período — uma por linha de documento,
        com documento, cliente, artigo, quantidade e total sem IVA (`GET
        /sales/reports/articles-by-document`), paginadas. Serve para LISTAR
        o que se vendeu ("que artigos vendemos ontem", "o que comprou o
        cliente X"). Para CONTAR ou SOMAR ("quantos artigos da família X
        vendemos", "quanto faturámos da marca Y", "os serviços mais
        faturados") usa `relatorio_vendas_por_grupo`, que soma tudo do lado
        da API e não depende de quantas linhas cabem numa resposta.

        Por omissão só conta vendas efetivas (documentos que atualizam conta
        corrente: faturas, faturas-recibo, notas de crédito) e deixa de fora
        os anulados; `so_conta_corrente=False` inclui também orçamentos,
        encomendas, OS, guias e movimentos de stock. Com "tem_mais": true,
        pede a página seguinte (`page`). "periodo" diz as datas aplicadas.

        Args:
            data_inicio: data mínima do documento, "AAAA-MM-DD"; sem datas, o
                mês corrente até hoje.
            data_fim: data máxima do documento, "AAAA-MM-DD".
            id_cliente: só documentos deste cliente (ID interno).
            matricula: só documentos desta viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            tipo_documento: só este tipo SAF-T, ex. "FT", "FR", "NC".
            tipos_documento: só estes tipos de documento da empresa (ex.
                ["FT", "FR"]; ver `listar_tipos_documento`).
            numero_documento: só este documento, número legível (ex. "FT 1/3").
            familias: só artigos destas famílias, pelo código ou pelo nome
                (ex. ["Filtros"]).
            artigos: só estes artigos (códigos, até 50).
            so_conta_corrente: `True` (omissão) só vendas efetivas; `False`
                inclui orçamentos, encomendas, OS, guias e movimentos.
            incluir_anulados: `True` inclui as linhas de documentos anulados.
            detalhado: `True` devolve todos os campos de cada linha (custo
                médio, margem, descontos, série, estado...); por omissão só
                os principais, para caberem mais linhas na resposta.
            limit: linhas por página (100 por omissão, até 250).
            page: número da página, a partir de 1.
            serie: só documentos desta série (código, ex. "2026").
            id_comercial: só documentos deste comercial/vendedor (código, ver
                `procurar_comerciais`).
            id_colaborador: só documentos emitidos por este colaborador (ver
                `procurar_colaboradores`).
            nif_cliente: só documentos com este NIF de faturação.
            marcas: só artigos destas marcas (códigos, ver
                `listar_marcas_artigo`).
            tipos_artigo: só estes tipos de artigo: "N" (normal/produto), "S"
                (serviço), "O" (outros).

        Returns:
            {"linhas": [{"document_type", "document_number", "date",
            "customer_id", "name", "article_id", "description", "quantity",
            "selling_price", "total_without_vat", "credit", "canceled",
            ...}], "periodo": {"inicio", "fim"} (null = sem limite),
            "pagina", "por_pagina", "tem_mais" (há mais páginas), "truncado"
            (igual a "tem_mais")}. Nas notas de crédito ("credit": true)
            quantidade e valores já vêm negativos.
        """
        params = _params_linhas_venda(
            data_inicio=data_inicio,
            data_fim=data_fim,
            id_cliente=id_cliente,
            matricula=matricula,
            tipo_documento=tipo_documento,
            tipos_documento=tipos_documento,
            familias=await agregados.codigos_familias(client, familias),
            artigos=artigos,
            so_conta_corrente=so_conta_corrente,
            incluir_anulados=incluir_anulados,
            serie=serie,
            id_comercial=id_comercial,
            id_colaborador=id_colaborador,
            nif_cliente=nif_cliente,
        )
        if numero_documento is not None:
            params["document_number"] = numero_documento
        if marcas:
            params["filter[brands][]"] = marcas
        if tipos_artigo:
            params["filter[article_types][]"] = tipos_artigo
        params["limit"] = limit or 100
        if page is not None:
            params["page"] = page
        periodo = agregados.periodo(data_inicio, data_fim)
        try:
            response = await client.get("/sales/reports/articles-by-document", params=params)
        except OfficegestNotFoundError:
            # A API responde 404 quando nenhum documento corresponde aos filtros.
            return {"linhas": [], "periodo": periodo, "pagina": page or 1,
                    "por_pagina": params["limit"], "tem_mais": False, "truncado": False}
        linhas = response.get("data", []) if isinstance(response, dict) else []
        meta = agregados.meta(response)
        if not detalhado:
            linhas = [
                {k: linha[k] for k in _CAMPOS_LINHA_VENDA if k in linha} if isinstance(linha, dict) else linha
                for linha in linhas
            ]
        tem_mais = bool(meta.get("has_more", len(linhas) >= params["limit"]))
        return {
            "linhas": linhas,
            "periodo": periodo,
            "pagina": meta.get("current_page", page or 1),
            "por_pagina": meta.get("per_page", params["limit"]),
            "tem_mais": tem_mais,
            "truncado": tem_mais,
        }

    @mcp.tool()
    async def relatorio_vendas_por_grupo(
        agrupar_por: Literal[
            "store", "serie", "state", "family", "customer", "brand", "salesperson",
            "opportunity", "activity_sector", "article", "cost_center",
        ],
        data_inicio: str | None = None,
        data_fim: str | None = None,
        id_cliente: int | None = None,
        matricula: str | None = None,
        tipo_documento: str | None = None,
        tipos_documento: list[str] | None = None,
        familias: list[str] | None = None,
        artigos: list[str] | None = None,
        marca: str | None = None,
        tipo_artigo: Literal["servicos", "produtos"] | None = None,
        so_conta_corrente: bool = True,
        incluir_anulados: bool = False,
        ordenar_por: Literal["total", "quantidade"] = "total",
        limit: int | None = None,
        page: int | None = None,
        serie: str | None = None,
        id_comercial: int | None = None,
        id_colaborador: int | None = None,
        nif_cliente: str | None = None,
    ) -> dict[str, Any]:
        """Quantidade, valor sem IVA, IVA e total das vendas de um período por
        grupo: loja, série, estado, família, cliente, marca, vendedor,
        oportunidade, setor de atividade, artigo ou centro de custo (`GET
        /sales/reports/articles-by-document/groups`), do maior para o menor,
        com os totais de todos os grupos em "totais". É a tool para CONTAR e
        SOMAR vendas num período:
        - "quanto vendi na semana passada?" → "totais" de qualquer
          agrupamento;
        - "quanto vendi da marca X / família Y?" → `agrupar_por="brand"` ou
          "family", ou `marca="X"` / `familias=["Y"]`;
        - "que serviços faturei mais?" → `agrupar_por="article"`,
          `tipo_artigo="servicos"`, `ordenar_por="quantidade"`;
        - "os 5 melhores clientes / vendedores / artigos do mês" →
          `agrupar_por="customer"` / "salesperson" / "article", `limit=5`.
        Para as linhas uma a uma, `relatorio_artigos_por_documento_venda`.

        Por omissão só vendas efetivas (faturas, faturas-recibo, notas de
        crédito já subtraídas), sem anulados. "periodo" diz as datas
        aplicadas. A quantidade soma unidades diferentes (peças, horas...).

        Args:
            agrupar_por: critério do agrupamento: "store" (loja), "serie",
                "state" (estado do documento), "family", "customer", "brand",
                "salesperson" (vendedor), "opportunity" (oportunidade de
                negócio), "activity_sector", "article" ou "cost_center".
            data_inicio: data mínima do documento, "AAAA-MM-DD"; sem datas, o
                mês corrente até hoje.
            data_fim: data máxima do documento, "AAAA-MM-DD".
            id_cliente: só documentos deste cliente (ID interno).
            matricula: só documentos desta viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            tipo_documento: só este tipo SAF-T, ex. "FT", "FR", "NC".
            tipos_documento: só estes tipos de documento da empresa (ex.
                ["FT", "FR"]; ver `listar_tipos_documento`).
            familias: só artigos destas famílias, pelo código ou pelo nome
                (ex. ["Filtros"]).
            artigos: só estes artigos (códigos).
            marca: só artigos desta marca de artigo, pelo nome (ex. "Bosch")
                ou pelo ID.
            tipo_artigo: "servicos" só artigos do tipo serviço (mão de obra,
                deslocações, taxas...); "produtos" só artigos normais. As
                linhas de texto livre ficam de fora.
            so_conta_corrente: `True` (omissão) só vendas efetivas; `False`
                inclui orçamentos, encomendas, OS, guias e movimentos.
            incluir_anulados: `True` conta também os documentos anulados.
            ordenar_por: "total" (sem IVA, omissão) ou "quantidade", do maior
                para o menor.
            limit: grupos por página (50 por omissão, até 250).
            page: número da página, a partir de 1.
            serie: só documentos desta série (código, ex. "2026").
            id_comercial: só documentos deste comercial/vendedor (código, ver
                `procurar_comerciais`).
            id_colaborador: só documentos emitidos por este colaborador (ver
                `procurar_colaboradores`).
            nif_cliente: só documentos com este NIF de faturação.

        Returns:
            {"grupos": [{"name" (código e nome do grupo, ex. "3 - Bosch";
            "Without Brand"/"Without Family" ou " - " para linhas sem valor
            nesse campo), "tax_id" (NIF, só ao agrupar por cliente),
            "quantity", "total_without_vat", "vat_value", "total"}],
            "totais" (soma de todos os grupos), "periodo": {"inicio", "fim"}
            (null = sem limite), "total_grupos", "pagina", "tem_mais",
            "truncado" (= "tem_mais")}.
        """
        if limit is not None and not 1 <= limit <= 250:
            raise ValueError("limit tem de estar entre 1 e 250.")
        params = _params_linhas_venda(
            data_inicio=data_inicio,
            data_fim=data_fim,
            id_cliente=id_cliente,
            matricula=matricula,
            tipo_documento=tipo_documento,
            tipos_documento=tipos_documento,
            familias=await agregados.codigos_familias(client, familias),
            artigos=None,
            so_conta_corrente=so_conta_corrente,
            incluir_anulados=incluir_anulados,
            serie=serie,
            id_comercial=id_comercial,
            id_colaborador=id_colaborador,
            nif_cliente=nif_cliente,
        )
        params["group_by"] = agrupar_por
        codigos = await agregados.artigos_a_filtrar(client, artigos, marca, tipo_artigo)
        grupos = [] if codigos == [] else await agregados.juntar_grupos(
            lambda p: obter_rota_recente_completa(client, "/sales/reports/articles-by-document/groups", p),
            params,
            codigos,
        )
        pagina, totais, tem_mais = agregados.ordenar_e_paginar(grupos, ordenar_por, limit, page)
        return {
            "grupos": pagina,
            "totais": totais,
            "periodo": agregados.periodo(data_inicio, data_fim),
            "total_grupos": len(grupos),
            "pagina": page or 1,
            "tem_mais": tem_mais,
            "truncado": tem_mais,
        }

    @mcp.tool()
    async def relatorio_faturas_clientes_por_liquidar(
        limit: int | None = None,
        ordenar_por: Literal["due_date", "date", "total", "dias_atraso"] | None = None,
        sentido: Literal["asc", "desc"] | None = None,
    ) -> dict[str, Any]:
        """Faturas de clientes ainda não totalmente pagas, uma linha por
        fatura, com valor pendente e vencimento (`GET
        /sales/reports/customer-invoices-due`) — para "que faturas estão
        por receber ou vencidas". Para o total em dívida por cliente, usa
        `relatorio_maiores_devedores`; para o saldo de um cliente,
        `obter_saldo_cliente`; para pendentes com notas de crédito/débito
        e filtro por cliente, `listar_pagamentos_pendentes`.

        Ordem por omissão: vencimento ascendente. Sem paginação (até 100
        linhas). Exclui clientes litigiosos e só mostra as séries a que o
        utilizador tem acesso. Sem vencimento, `due_date` e `dias_atraso`
        vêm `null`.

        Args:
            limit: número de faturas; omissão 25, máximo 100.
            ordenar_por: "due_date" (omissão), "date", "total" ou
                "dias_atraso" (com `sentido="desc"`, omissão: as mais
                atrasadas primeiro).
            sentido: "asc" ou "desc".

        Returns:
            {"faturas": [{"document_id", "document_type", "number",
            "customer_id", "customer_name", "date", "due_date",
            "dias_atraso" (dias desde o vencimento: positivo = vencida;
            negativo = faltam N dias), "total", "amount_paid",
            "amount_pending"}], "total" (número de linhas devolvidas),
            "truncado" (`True` = chegou ao limite e pode haver mais; repete com
            `limit=100` ou usa `relatorio_maiores_devedores` para o total por
            cliente)}.
        """
        ordem, sentido_api = ordenacao_por_vencimento(ordenar_por, sentido)
        response = await client.get(
            "/sales/reports/customer-invoices-due",
            params=_sem_nulos(limit=limit, order=ordem, sorder=sentido_api),
        )
        faturas = acrescentar_dias_atraso(response.get("data", []))
        return {
            "faturas": faturas,
            "total": response.get("meta", {}).get("total"),
            "truncado": len(faturas) >= min(limit or 25, 100),
        }

    @mcp.tool()
    async def relatorio_maiores_devedores(
        limit: int | None = None,
        ordenar_por: Literal["balance", "customer_name", "customer_id"] | None = None,
        sentido: Literal["asc", "desc"] | None = None,
    ) -> dict[str, Any]:
        """Clientes que nos devem dinheiro, com o saldo de conta corrente
        em dívida agregado por cliente (`GET /sales/reports/top-debtors`)
        — a tool para "quem nos deve?". Para o detalhe fatura a fatura
        com vencimentos, usa `relatorio_faturas_clientes_por_liquidar`;
        para o saldo de um só cliente, `obter_saldo_cliente`.

        Só saldos acima de 0,01; exclui clientes litigiosos. Ao contrário
        de `relatorio_faturas_clientes_por_liquidar`, NÃO é restrito às
        séries do utilizador, por isso os totais podem não coincidir.
        Sem paginação (até 100 linhas).

        Args:
            limit: número de clientes; omissão 25, máximo 100.
            ordenar_por: "balance" (omissão), "customer_name" ou
                "customer_id".
            sentido: "asc" ou "desc".

        Returns:
            {"devedores": [{"customer_id", "customer_name",
            "customer_tax_id", "balance"}], "total"}.
        """
        response = await client.get(
            "/sales/reports/top-debtors",
            params=_sem_nulos(limit=limit, order=ordenar_por, sorder=None if sentido is None else sentido.upper()),
        )
        return {
            "devedores": response.get("data", []),
            "total": response.get("meta", {}).get("total"),
        }

    @mcp.tool()
    async def relatorio_documentos_venda_recentes(dias: int | None = None) -> dict[str, Any]:
        """Documentos de venda que atualizam conta corrente dos últimos N
        dias a contar de hoje, pela data do documento ou de registo,
        incluindo anulados com o respetivo estado (`GET
        /sales/reports/daily-documents`) — para "o que se faturou nos
        últimos dias". Para um intervalo de datas à escolha, paginação ou
        filtro por tipo, usa `relatorio_documentos_venda`; para totais em
        vez de documentos, `relatorio_vendas_diarias`.

        Args:
            dias: tamanho da janela em dias, de hoje para trás.

        Returns:
            {"documentos": [{"document_id", "document_type",
            "document_name", "document_number", "date", "employee_name",
            "total_without_vat", "state", "state_name", "state_class"}]}
            — vazia se não houver nenhum.
        """
        response = await client.get(
            "/sales/reports/daily-documents", params=_sem_nulos(days=dias)
        )
        return {"documentos": response.get("data", [])}

    @mcp.tool()
    async def relatorio_recibos_provisorios_pendentes() -> dict[str, Any]:
        """Recibos provisórios pendentes: documentos de venda abertos
        (estado ABR, não anulados) cujo tipo está configurado como
        "recibo provisório" no parâmetro do tenant
        `clientes_cc_btn_provisorios`, por vencimento ascendente (`GET
        /sales/reports/pending-documents`). Para faturas por liquidar em
        geral, usa `relatorio_faturas_clientes_por_liquidar`.

        Sem parâmetros. Devolve lista vazia se esse parâmetro do tenant
        não estiver configurado.

        Returns:
            {"documentos": lista de documentos pendentes}.
        """
        response = await client.get("/sales/reports/pending-documents")
        return {"documentos": response.get("data", [])}

    @mcp.tool()
    async def relatorio_geral_documentos_resumo(
        agrupar_por: AgrupamentoGeralDocumentos,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        conjunto: Literal["sales", "all", "receipts"] | None = None,
        tipos_documento: list[str] | None = None,
        ids_clientes: list[int] | None = None,
        series: list[str] | None = None,
        filtrar_por: Literal["customer", "employee", "salesperson"] | None = None,
        anulados: Literal["exclude", "all", "only"] | None = None,
        ordenar_por: OrdemGrupos | None = None,
        sentido: Literal["ASC", "DESC"] | None = None,
        limit: int | None = None,
        page: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Totais dos documentos de venda de um período, uma linha por
        cliente, tipo de documento, colaborador, vendedor, série, zona ou
        classificação de cliente (`GET /sales/reports/general-documents/summary`)
        — o relatório "Geral Documentos" do OfficeGest em modo resumo. Serve
        para "quanto faturou cada cliente este mês" ou "os 5 maiores clientes
        do ano" (`ordenar_por="total"`, `sentido="DESC"`, `limit=5`). Conta
        documentos inteiros, não linhas de artigo: para totais por família,
        marca ou artigo, usa `relatorio_vendas_por_grupo`.

        Valores com o sinal do documento (notas de crédito negativas). Os
        anulados ficam de fora salvo `anulados`. "totais" cobre todo o
        conjunto filtrado, não só a página.

        Args:
            agrupar_por: "customer", "document" (tipo de documento),
                "employee", "salesperson", "series", "zone" ou
                "customer_classification" (exige `filtrar_por="customer"`,
                a omissão).
            data_inicio: data mínima do documento, "AAAA-MM-DD"; sem datas, o
                mês corrente.
            data_fim: data máxima do documento, "AAAA-MM-DD".
            conjunto: que tipos de documento entram: "sales" (omissão: os
                que atualizam a conta corrente), "all" (todos menos recibos)
                ou "receipts" (só recibos). `tipos_documento` substitui-o.
            tipos_documento: só estes tipos, ex. ["FT", "FR", "NC"] (ver
                `listar_tipos_documento`); recibos e outros tipos juntos dão 422.
            ids_clientes: só documentos destes clientes (IDs internos).
            series: só documentos destas séries (códigos, ex. ["1", "2026"]).
            filtrar_por: a que se aplicam os filtros de pessoas: "customer"
                (omissão), "employee" (colaborador) ou "salesperson" (vendedor).
            anulados: "exclude" (omissão), "all" ou "only".
            ordenar_por: "code" (omissão), "label", "total_without_vat",
                "vat_value", "total" ou "document_count".
            sentido: "ASC" (omissão) ou "DESC".
            limit: máximo por página (50 por omissão, até 250).
            page: página (começa em 1).
            extra: outros filtros com os nomes da API, ex. {"zones[]":
                ["POM"], "salespersons[]": [3], "families[]": ["01"],
                "brands[]": ["BOSCH"], "articles[]": ["A1"], "advances":
                "exclude", "attachments": "with"}.

        Returns:
            {"grupos": [{"code", "label", "extra" (ex. {"tax_id"} por
            cliente), "totals": {"total_without_vat", "vat_value", "total",
            "document_count"}}], "totais" (do conjunto filtrado), "periodo",
            "ordem", "pagina", "por_pagina", "tem_mais"}.

        Erros:
            422 com combinações que a API recusa (ex. `agrupar_por="salesperson"`
            com recibos) ou filtros de módulos inativos.
        """
        params = _params_geral_documentos(
            data_inicio=data_inicio, data_fim=data_fim, conjunto=conjunto,
            tipos_documento=tipos_documento, ids_clientes=ids_clientes, series=series,
            filtrar_por=filtrar_por, anulados=anulados, ordenar_por=ordenar_por,
            sentido=sentido, limit=limit, page=page, extra=extra,
            group_by=agrupar_por,
        )
        dados, meta = await _geral_documentos(client, "summary", params)
        return {
            "grupos": dados.get("groups", []),
            "totais": dados.get("totals"),
            "periodo": dados.get("period"),
            "ordem": dados.get("order"),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def relatorio_geral_documentos_detalhado(
        agrupar_por: AgrupamentoGeralDocumentos | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        conjunto: Literal["sales", "all", "receipts"] | None = None,
        tipos_documento: list[str] | None = None,
        ids_clientes: list[int] | None = None,
        series: list[str] | None = None,
        filtrar_por: Literal["customer", "employee", "salesperson"] | None = None,
        anulados: Literal["exclude", "all", "only"] | None = None,
        ordenar_por: Literal[
            "code", "label", "total_without_vat", "vat_value", "total", "document_count",
            "date", "document_number", "document_type", "customer_code",
        ] | None = None,
        sentido: Literal["ASC", "DESC"] | None = None,
        limit: int | None = None,
        page: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Os documentos de venda de um período, um a um, com tipo, número,
        série, data, cliente e totais, opcionalmente agrupados (`GET
        /sales/reports/general-documents/detailed`) — o relatório "Geral
        Documentos" do OfficeGest em modo detalhado. Serve para "que faturas
        emitimos esta semana" ou "os documentos do cliente X por série". Para
        só os totais por grupo, usa `relatorio_geral_documentos_resumo`.

        O período vai até 366 dias. As páginas contam documentos, não grupos:
        um grupo partido entre páginas vem com "continues_on_next_page": true
        e repete-se na página seguinte. Sem `agrupar_por`, há um único grupo
        (code null) com todas as linhas. Valores com o sinal do documento;
        "totais" cobre todo o conjunto filtrado.

        Args:
            agrupar_por: opcional; "customer", "document" (tipo de
                documento), "employee", "salesperson", "series", "zone" ou
                "customer_classification".
            data_inicio: data mínima do documento, "AAAA-MM-DD"; sem datas, o
                mês corrente.
            data_fim: data máxima do documento, "AAAA-MM-DD".
            conjunto: que tipos de documento entram: "sales" (omissão: os
                que atualizam a conta corrente), "all" (todos menos recibos)
                ou "receipts" (só recibos). `tipos_documento` substitui-o.
            tipos_documento: só estes tipos, ex. ["FT", "FR", "NC"] (ver
                `listar_tipos_documento`); recibos e outros tipos juntos dão 422.
            ids_clientes: só documentos destes clientes (IDs internos).
            series: só documentos destas séries (códigos, ex. ["1", "2026"]).
            filtrar_por: a que se aplicam os filtros de pessoas: "customer"
                (omissão), "employee" (colaborador) ou "salesperson" (vendedor).
            anulados: "exclude" (omissão), "all" ou "only".
            ordenar_por: para os grupos, "code" (omissão), "label",
                "total_without_vat", "vat_value", "total" ou "document_count";
                sem `agrupar_por`, "date" (omissão), "document_number",
                "document_type", "customer_code", "total_without_vat",
                "vat_value" ou "total".
            sentido: "ASC" (omissão) ou "DESC".
            limit: máximo por página (50 por omissão, até 250).
            page: página (começa em 1).
            extra: outros filtros com os nomes da API, ex. {"zones[]":
                ["POM"], "salespersons[]": [3], "families[]": ["01"],
                "brands[]": ["BOSCH"], "articles[]": ["A1"], "advances":
                "exclude", "attachments": "with"}.

        Returns:
            {"grupos": [{"code", "label", "extra", "document_count", "totals",
            "continues_on_next_page", "lines": [{"document_type": {"code",
            "label"}, "document_number" (ex. "FT 1/120"), "series", "date",
            "customer": {"code", "name", "tax_id"}, "total_without_vat",
            "vat_value", "total"}]}], "totais", "periodo", "ordem", "pagina",
            "por_pagina", "tem_mais"}.

        Erros:
            422 com mais de 366 dias ou combinações que a API recusa.
        """
        params = _params_geral_documentos(
            data_inicio=data_inicio, data_fim=data_fim, conjunto=conjunto,
            tipos_documento=tipos_documento, ids_clientes=ids_clientes, series=series,
            filtrar_por=filtrar_por, anulados=anulados, ordenar_por=ordenar_por,
            sentido=sentido, limit=limit, page=page, extra=extra,
            group_by=agrupar_por,
        )
        dados, meta = await _geral_documentos(client, "detailed", params)
        return {
            "grupos": dados.get("groups", []),
            "totais": dados.get("totals"),
            "periodo": dados.get("period"),
            "ordem": dados.get("order"),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def relatorio_geral_documentos_por_periodo(
        granularidade: Literal["month", "day"],
        agrupar_por: AgrupamentoGeralDocumentos | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        conjunto: Literal["sales", "all", "receipts"] | None = None,
        tipos_documento: list[str] | None = None,
        ids_clientes: list[int] | None = None,
        series: list[str] | None = None,
        filtrar_por: Literal["customer", "employee", "salesperson"] | None = None,
        anulados: Literal["exclude", "all", "only"] | None = None,
        ordenar_por: OrdemGrupos | None = None,
        sentido: Literal["ASC", "DESC"] | None = None,
        limit: int | None = None,
        page: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Totais dos documentos de venda por mês ou por dia, para a empresa
        ou por grupo (cliente, tipo de documento, vendedor, série...) (`GET
        /sales/reports/general-documents/by-period`) — o relatório "Geral
        Documentos" mensal ou diário do OfficeGest. Serve para "vendas de
        cada mês deste ano" ou "faturação diária por série esta semana".
        Para totais por família ou artigo, usa `relatorio_vendas_por_grupo`.

        Por dia exige `agrupar_por` e cobre no máximo 15 dias. Os anulados
        ficam de fora por omissão; `anulados` inclui-os ("all") ou mostra
        só esses ("only"). "periodos" lista todos os meses/dias do
        intervalo; cada grupo só traz os períodos com documentos.

        Args:
            granularidade: "month" ou "day".
            agrupar_por: "customer", "document" (tipo de documento),
                "employee", "salesperson", "series", "zone" ou
                "customer_classification"; obrigatório com "day".
            data_inicio: data mínima do documento, "AAAA-MM-DD"; sem datas, o
                mês corrente.
            data_fim: data máxima do documento, "AAAA-MM-DD".
            conjunto: que tipos de documento entram: "sales" (omissão: os
                que atualizam a conta corrente), "all" (todos menos recibos)
                ou "receipts" (só recibos). `tipos_documento` substitui-o.
            tipos_documento: só estes tipos, ex. ["FT", "FR", "NC"] (ver
                `listar_tipos_documento`); recibos e outros tipos juntos dão 422.
            ids_clientes: só documentos destes clientes (IDs internos).
            series: só documentos destas séries (códigos, ex. ["1", "2026"]).
            filtrar_por: a que se aplicam os filtros de pessoas: "customer"
                (omissão), "employee" (colaborador) ou "salesperson" (vendedor).
            anulados: "exclude" (omissão), "all" ou "only".
            ordenar_por: ordem dos grupos: "code" (omissão), "label",
                "total_without_vat", "vat_value", "total" ou "document_count".
            sentido: "ASC" (omissão) ou "DESC".
            limit: máximo por página (50 por omissão, até 250).
            page: página (começa em 1).
            extra: outros filtros com os nomes da API, ex. {"zones[]":
                ["POM"], "salespersons[]": [3], "families[]": ["01"],
                "brands[]": ["BOSCH"], "articles[]": ["A1"], "advances":
                "exclude", "attachments": "with"}.

        Returns:
            {"periodos" ("AAAA-MM" por mês, "AAAA-MM-DD" por dia), "grupos":
            [{"code", "label", "extra", "totals", "periods": {"AAAA-MM":
            {"total_without_vat", "vat_value", "total", "document_count"}}}],
            "totais_por_periodo", "totais_por_ano"
            (só por mês), "totais", "periodo", "ordem", "pagina",
            "por_pagina", "tem_mais"}.

        Erros:
            422 por dia sem `agrupar_por` ou com mais de 15 dias.
        """
        params = _params_geral_documentos(
            data_inicio=data_inicio, data_fim=data_fim, conjunto=conjunto,
            tipos_documento=tipos_documento, ids_clientes=ids_clientes, series=series,
            filtrar_por=filtrar_por, anulados=anulados, ordenar_por=ordenar_por,
            sentido=sentido, limit=limit, page=page, extra=extra,
            granularity=granularidade, group_by=agrupar_por,
        )
        dados, meta = await _geral_documentos(client, "by-period", params)
        return {
            "periodos": dados.get("periods", []),
            "grupos": dados.get("groups", []),
            "totais_por_periodo": dados.get("period_totals"),
            "totais_por_ano": dados.get("year_totals"),
            "totais": dados.get("totals"),
            "periodo": dados.get("period"),
            "ordem": dados.get("order"),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }
