"""Tools MCP para as tabelas de apoio (`tables`): países, taxas de IVA,
unidades, zonas, setores de atividade e outras listas de códigos.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import mesclar_extra, nao_encontrado, simular_escrita
from ..errors import OfficegestNotFoundError

# Campos opcionais que a API aceita ao criar ou alterar uma série; os
# restantes são descartados sem erro, por isso recusam-se antes do pedido.
_CAMPOS_SERIE = frozenset({"type", "impression_format", "final_customer_id", "limit_date"})


def _validar_campos_serie(extra: dict[str, Any] | None, aceites: frozenset[str]) -> None:
    desconhecidos = sorted(set(extra or {}) - aceites)
    if desconhecidos:
        raise ValueError(
            f"Campos não aceites numa série de documentos: {desconhecidos}. "
            f"Usa só: {sorted(aceites)}."
        )


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_series_documento(
        pesquisa: str | None = None,
        numero_serie: int | None = None,
        tipo_serie: str | None = None,
        ano: int | None = None,
        id_cliente: int | None = None,
        acessiveis: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as séries de documentos ativas, ex. séries anuais de
        faturação (`GET /tables/document-series`). É a única forma de ler
        uma série: não há leitura por número. As séries inativas e as
        internas nunca vêm na lista.

        Args:
            pesquisa: texto a procurar (parcial) na descrição ("name").
            numero_serie: só a série com este número ("id").
            tipo_serie: código do tipo ("series_type"), ex. "N" (normal).
            ano: só as séries deste ano ("year").
            id_cliente: só as séries do cliente final indicado (ID de
                `procurar_clientes`).
            acessiveis: True só as séries que o utilizador autenticado
                pode usar (as que lhe foram atribuídas e a sua série).
            limit: máximo de resultados por página (omissão 50).
            page: número da página, a partir de 1.

        Returns:
            "series": lista de {"id" (número da série), "name",
            "series_type", "series_format", "customer_id", "end_date",
            "year", "is_active"}; "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {
            "search": pesquisa,
            "id": numero_serie,
            "series_type": tipo_serie,
            "year": ano,
            "customer_id": id_cliente,
            "accessible_only": None if acessiveis is None else int(acessiveis),
            "limit": limit,
            "page": page,
        }
        response = await client.get(
            "/tables/document-series", params={k: v for k, v in params.items() if v is not None}
        )
        meta = response.get("meta", {})
        return {
            "series": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def criar_serie_documento(
        numero_serie: int,
        descricao: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria uma série de documentos, já ativa (`POST
        /tables/document-series`). Para alterar uma série existente, usa
        `atualizar_serie_documento`.

        O número escolhido passa a ser o "id" da série e a descrição
        aparece como "name" nas respostas. A série é usada na numeração
        fiscal dos documentos.

        Args:
            numero_serie: número da nova série, inteiro positivo e único
                escolhido por ti (não é automático); torna-se o "id".
                Valores <= 0 são rejeitados antes de chamar a API.
            descricao: descrição da série; aparece como "name".
            extra: campos opcionais com os nomes da API: "type" ("N"
                normal, omissão, ou "A"), "impression_format" (formato
                de impressão; volta como "series_format"),
                "final_customer_id" (ID do cliente final), "limit_date"
                (data limite "AAAA-MM-DD"; volta como "end_date"). Outros
                nomes são recusados.

        Returns:
            A série criada, com os campos de `listar_series_documento`.

        Erros:
            `ValueError` se `extra` tiver um campo que a API não aceita.
            422 se faltar um campo obrigatório, já existir uma série com
            esse número ou o formato de impressão colidir com outra série.
        """
        if numero_serie <= 0:
            raise ValueError(
                f"numero_serie={numero_serie!r} tem de ser positivo — "
                "a API aceita negativos/zero sem validar, o que não serve "
                "para numerar documentos fiscais."
            )
        _validar_campos_serie(extra, _CAMPOS_SERIE)

        dados: dict[str, Any] = {"serie": numero_serie, "description": descricao}
        mesclar_extra(dados, extra)

        response = await client.post("/tables/document-series", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_serie_documento(
        numero_serie: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera parcialmente uma série de documentos existente (`PATCH
        /tables/document-series/{id}`). A API não deixa ativar nem
        desativar séries.

        Só os campos indicados mudam. Não há leitura de uma série
        isolada: para conferir o resultado usa `listar_series_documento`.

        Args:
            numero_serie: número da série ("id" de
                `listar_series_documento`).
            extra: campos a alterar, com os nomes da API: "description",
                "type" ("N" ou "A"), "impression_format",
                "final_customer_id", "limit_date" ("AAAA-MM-DD"). Outros
                nomes são recusados.

        Returns:
            A série com o estado atualizado.

        Erros:
            `ValueError` se `extra` vier vazio ou tiver um campo que a API
            não aceita. 404 se não existir série com esse número.
        """
        if not extra:
            raise ValueError("`extra` não pode vir vazio: indica os campos a alterar.")
        _validar_campos_serie(extra, _CAMPOS_SERIE | {"description"})
        try:
            response = await client.patch(
                f"/tables/document-series/{numero_serie}", json=extra
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma série de documentos com o número {numero_serie} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_motivos_documento(
        para_anulacao: bool | None = None,
        para_nota_credito: bool | None = None,
        pesquisa: str | None = None,
        ativo: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista o catálogo de motivos de anulação de documentos/recibos e
        de Notas de Crédito (`GET /tables/document-reasons`).

        Usa o "id" como `motivo_id` em `anular_documento_venda` ou
        `anular_recibo`; alguns tenants exigem-no. Prefere um motivo
        existente a texto livre em `motivo`: um texto novo fica registado
        como entrada permanente neste catálogo partilhado.

        Args:
            para_anulacao: True só motivos de anulação
                (`is_cancellation`); False só os restantes; omite para
                não filtrar.
            para_nota_credito: True só motivos de Nota de Crédito
                (`is_credit_note`); False só os restantes; omite para não
                filtrar.
            pesquisa: texto a procurar (parcial) no motivo ("reason").
            ativo: True só motivos ativos; False só inativos.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "motivos":lista de {"id" (usa como `motivo_id`), "reason",
            "is_credit_note", "is_cancellation", "is_active"}; "pagina",
            "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if para_anulacao is not None:
            params["is_cancellation"] = para_anulacao
        if para_nota_credito is not None:
            params["is_credit_note"] = para_nota_credito
        if pesquisa is not None:
            params["search"] = pesquisa
        if ativo is not None:
            params["is_active"] = int(ativo)
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/tables/document-reasons", params=params)
        meta = response.get("meta", {})
        return {
            "motivos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    async def _listagem(path: str, chave: str, params: dict[str, Any]) -> dict[str, Any]:
        response = await client.get(path, params={k: v for k, v in params.items() if v is not None})
        meta = response.get("meta", {})
        resultado: dict[str, Any] = {chave: response.get("data", [])}
        if "current_page" in meta:
            resultado.update(
                pagina=meta.get("current_page"),
                por_pagina=meta.get("per_page"),
                tem_mais=meta.get("has_more"),
            )
        return resultado

    @mcp.tool()
    async def listar_estados_documento(tipo_documento: str | None = None) -> dict[str, Any]:
        """Lista os estados possíveis de cada tipo de documento de venda/
        compra, para traduzir o campo `state` (ex. "ABR", "FAC", "ANU")
        (`GET /tables/document-statuses`).

        Para estados de Ordem de Serviço, usa
        `listar_estados_configurados_ordem_servico`; a classificação de
        uma OS (não o estado) está em `listar_tabela_apoio(tabela="classificacoes_ordem_servico")`.
        Um estado que nenhuma transição alcança vem com `is_initial` (ex.
        ABR no Orçamento). Sem paginação (poucas dezenas de entradas).

        Args:
            tipo_documento: filtra pelo nome interno do tipo (ex.
                "Orcamento", "AcordoCom"), não pela abreviatura.

        Returns:
            "estados": lista de {"document_type", "code", "description",
            "is_initial"}.
        """
        return await _listagem(
            "/tables/document-statuses", "estados", {"document_type": tipo_documento}
        )

    @mcp.tool()
    async def listar_configuracao_tipos_documento(
        abreviatura: str | None = None,
        pesquisa: str | None = None,
        e_compra: bool | None = None,
        e_recibo: bool | None = None,
        tipo_saft: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os tipos de documento com as regras de comportamento de
        cada um (`GET /tables/document-types`): se é de compra, mexe em
        stock ou em conta corrente, é débito/crédito, entra no SAF-T, se
        pode ser criado pela API.

        Para obter só código e descrição dos tipos de venda, usa
        `listar_tipos_documento`.

        Args:
            abreviatura: filtra pela abreviatura (ex. "FT").
            pesquisa: texto a procurar (parcial) no nome do tipo.
            e_compra: True só tipos de compra; False só de venda.
            e_recibo: True só tipos de recibo; False só os restantes.
            tipo_saft: filtra pelo tipo SAF-T (ex. "FT", "FR").
            limit: máximo de resultados por página (omissão: 15).
            page: número da página, a partir de 1.

        Returns:
            "tipos": lista de {"id" (interno, ex. "documcd"),
            "abbreviation", "name", "is_purchase", "is_stock_update",
            "is_account_update", "is_debit", "is_credit", "saft_type",
            "is_api_creatable", ...}; "pagina", "por_pagina", "tem_mais".
        """
        return await _listagem(
            "/tables/document-types",
            "tipos",
            {
                "abbreviation": abreviatura,
                "search": pesquisa,
                "is_purchase": None if e_compra is None else int(e_compra),
                "is_receipt": None if e_recibo is None else int(e_recibo),
                "saft_type": tipo_saft,
                "limit": limit,
                "page": page,
            },
        )

    @mcp.tool()
    async def listar_contas_bancarias(
        id_banco: str | None = None,
        ativa: bool | None = None,
        conta_caixa: bool | None = None,
        conta_multibanco: bool | None = None,
        conta_transferencia: bool | None = None,
        id_moeda: str | None = None,
        pesquisa: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as contas bancárias da própria empresa, com banco, moeda,
        tipo e saldo de abertura (`GET /tables/bank-accounts`).

        Para o catálogo de bancos usa `listar_tabela_apoio(tabela="bancos")`; para o saldo atual
        de cada conta usa `relatorio_saldos_bancarios`.

        Args:
            id_banco: só contas deste banco (código "id" de
                `listar_tabela_apoio(tabela="bancos")`, ex. "BCP").
            ativa: True só contas ativas; False só inativas.
            conta_caixa: True só contas de caixa (numerário); False só
                as restantes.
            conta_multibanco: True só contas de terminal Multibanco/TPA;
                False só as restantes.
            conta_transferencia: True só contas de transferência; False
                só as restantes.
            id_moeda: só contas nesta moeda (ex. "EUR").
            pesquisa: texto a procurar (parcial) no código da conta ou do
                banco.
            limit: máximo de resultados por página (omissão 50).
            page: número da página, a partir de 1.

        Returns:
            "contas": lista de {"id", "description", "bank_id",
            "currency_id", "account_type", "is_cash_account",
            "is_atm_account", "is_transfer_account", "is_active",
            "opening_balance" (texto, ex. "0.00")}; "pagina", "por_pagina",
            "tem_mais".
        """
        return await _listagem(
            "/tables/bank-accounts",
            "contas",
            {
                "bank_id": id_banco,
                "is_active": None if ativa is None else int(ativa),
                "is_cash_account": None if conta_caixa is None else int(conta_caixa),
                "is_atm_account": None if conta_multibanco is None else int(conta_multibanco),
                "is_transfer_account": (
                    None if conta_transferencia is None else int(conta_transferencia)
                ),
                "currency_id": id_moeda,
                "search": pesquisa,
                "limit": limit,
                "page": page,
            },
        )

    @mcp.tool()
    async def relatorio_saldos_bancarios() -> dict[str, Any]:
        """Devolve o saldo atual (fim do dia de hoje) de todas as contas
        bancárias ativas da empresa, agrupado por banco (`GET
        /banks/reports/balances`).

        É a tool para "quanto temos no banco/em caixa". Para a
        configuração das contas usa `listar_contas_bancarias`. Contas de
        caixa incluem as caixas e a divisão entre notas/moedas e cheques.
        Uma conta sem data de abertura aparece a zero. Os valores não são
        convertidos entre moedas: vê a moeda de cada conta antes de somar.

        Returns:
            {"as_of", "groups": [{"kind" (ex. "cash"), "bank_id",
            "bank_name", "total", "accounts": [{"id", "description",
            "currency", "total", "cash_registers" (só contas de
            caixa)}]}]}.
        """
        response = await client.get("/banks/reports/balances")
        return response.get("data", {})

    # tabela → (rota, nome do filtro de texto, filtros extra aceites {parâmetro da tool: parâmetro da API})
    tabelas_apoio: dict[str, tuple[str, str | None, dict[str, str]]] = {
        "paises": ("/tables/countries", "name", {"codigo": "country_code"}),
        "taxas_iva": (
            "/tables/vats",
            "description",
            {"pesquisa": "search", "codigo": "saft_tax_code", "tipo_imposto": "tax_type"},
        ),
        "condicoes_pagamento": ("/tables/payment-methods", "description", {"pesquisa": "search"}),
        "modos_pagamento": (
            "/tables/payment-modes", "description", {"ativo": "is_active", "pesquisa": "search"}
        ),
        "bancos": ("/tables/banks", "description", {"pesquisa": "search"}),
        "caixas": ("/tables/cashs", "description", {"pesquisa": "search"}),
        "distritos": ("/tables/districts", "name", {}),
        "concelhos": ("/tables/counties", "name", {"id_pai": "district_id"}),
        "departamentos": ("/tables/departments", "name", {"pesquisa": "search"}),
        "razoes_isencao_iva": (
            "/tables/exemption-reasons",
            "description",
            {"ativo": "is_active", "pesquisa": "search", "codigo": "saft_code"},
        ),
        "grupos_permissao": ("/tables/privileges", None, {}),
        "classificacoes_entidade": ("/tables/classifications", "description", {"pesquisa": "search"}),
        "setores_atividade": ("/tables/activity-sectors", "description", {"pesquisa": "search"}),
        "setores_armazem": (
            "/tables/sectors",
            "description",
            {"ativo": "is_active", "id_pai": "warehouse_id", "codigo": "barcode", "pesquisa": "search"},
        ),
        "classificacoes_ordem_servico": (
            "/tables/service-order-classifications",
            "name",
            {"ativo": "is_active", "pesquisa": "search"},
        ),
        "metodos_envio": ("/tables/shipping-methods", "description", {"pesquisa": "search"}),
        "intervalos_tempo": ("/tables/time-intervals", None, {}),
        "zonas": ("/tables/zones", "name", {}),
    }

    @mcp.tool()
    async def listar_tabela_apoio(
        tabela: Literal[
            "paises",
            "taxas_iva",
            "condicoes_pagamento",
            "modos_pagamento",
            "bancos",
            "caixas",
            "distritos",
            "concelhos",
            "departamentos",
            "razoes_isencao_iva",
            "grupos_permissao",
            "classificacoes_entidade",
            "setores_atividade",
            "setores_armazem",
            "classificacoes_ordem_servico",
            "metodos_envio",
            "intervalos_tempo",
            "zonas",
        ],
        texto: str | None = None,
        pesquisa: str | None = None,
        codigo: str | None = None,
        ativo: bool | None = None,
        id_pai: int | None = None,
        limit: int | None = None,
        page: int | None = None,
        tipo_imposto: str | None = None,
    ) -> dict[str, Any]:
        """Lista uma tabela de apoio do Officegest, para obter o código ou ID a
        usar noutras tools (`GET /tables/...`). Tabelas:
        - paises: `country_code` para `pais` (não é sempre ISO: Espanha é "ESP").
        - taxas_iva: "id" para `vat_id` (ex. "N" = Normal 23%).
        - condicoes_pagamento: prazo ("30 Dias"); "id" para `payment_method_id`.
        - modos_pagamento: meio de pagamento (numerário, cheque, transferência).
        - bancos: catálogo de instituições. Contas da empresa: `listar_contas_bancarias`.
        - caixas: registadoras/pontos de cobrança.
        - distritos / concelhos: divisões de Portugal.
        - departamentos: traduz o `department_id` das tools de oficina.
        - razoes_isencao_iva: motivos legais de isenção de IVA, com código SAF-T.
        - grupos_permissao: "id" para `permissions_group` de colaboradores.
        - classificacoes_entidade: classificações de clientes (tabelas de preço).
        - setores_atividade: setores económicos das entidades.
        - setores_armazem: localizações físicas dentro dos armazéns.
        - classificacoes_ordem_servico: classificações de OS (não são estados).
        - metodos_envio: transportadora, viatura do cliente, ...
        - intervalos_tempo: hoje, ontem, mês corrente, ... já em datas reais.
        - zonas: zonas geográficas.

        Args:
            tabela: a tabela a listar (ver lista acima).
            texto: filtro exato pelo nome/descrição (ex. "Espanha", "30 Dias").
                Não faz pesquisa parcial. Não se aplica a grupos_permissao nem
                intervalos_tempo.
            pesquisa: texto a procurar (parcial) no nome/descrição. Não se
                aplica a paises, distritos, concelhos, zonas, grupos_permissao
                nem intervalos_tempo.
            codigo: código exato. paises: código do país (ex. "ESP");
                setores_armazem: código de barras; taxas_iva: código SAF-T
                da taxa ("NOR", "INT", "RED", "ISE", "OUT");
                razoes_isencao_iva: código SAF-T do motivo (ex. "M07").
            ativo: só modos_pagamento, razoes_isencao_iva, setores_armazem e
                classificacoes_ordem_servico.
            id_pai: só concelhos (ID do distrito) e setores_armazem (ID do
                armazém, de `listar_armazens`).
            limit: máximo de resultados por página (omissão da API: 15).
            page: número da página, a partir de 1.
            tipo_imposto: só taxas_iva: tipo de imposto exato (campo
                "tax_type", ex. "IVA").

        Returns:
            "tabela", "itens" (lista de registos da tabela, com "id"/código e
            nome/descrição) e, quando a tabela pagina, "pagina", "por_pagina",
            "tem_mais".

        Erros:
            `ValueError` se usares um filtro que a tabela não aceita.
        """
        rota, campo_texto, extras = tabelas_apoio[tabela]
        params: dict[str, Any] = {}
        if texto is not None:
            if campo_texto is None:
                raise ValueError(f"A tabela '{tabela}' não aceita o filtro 'texto'.")
            params[campo_texto] = texto
        for nome, valor in (
            ("pesquisa", pesquisa),
            ("codigo", codigo),
            ("ativo", ativo),
            ("id_pai", id_pai),
            ("tipo_imposto", tipo_imposto),
        ):
            if valor is None:
                continue
            if nome not in extras:
                aceites = ["texto"] * (campo_texto is not None) + sorted(extras)
                raise ValueError(
                    f"A tabela '{tabela}' não aceita o filtro '{nome}'. "
                    f"Filtros aceites: {aceites or 'nenhum'}."
                )
            params[extras[nome]] = int(valor) if isinstance(valor, bool) else valor
        if limit is not None and limit > 0:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        resultado = await _listagem(rota, "itens", params)
        return {"tabela": tabela, **resultado}

    # tabela → (rota, rótulo para mensagens, tool que lista os códigos)
    tabelas_com_detalhe: dict[str, tuple[str, str, str]] = {
        "taxas_iva": ("/tables/vats", "taxa de IVA", 'listar_tabela_apoio(tabela="taxas_iva")'),
        "razoes_isencao_iva": (
            "/tables/exemption-reasons",
            "razão de isenção de IVA",
            'listar_tabela_apoio(tabela="razoes_isencao_iva")',
        ),
        "condicoes_pagamento": (
            "/tables/payment-methods",
            "condição de pagamento",
            'listar_tabela_apoio(tabela="condicoes_pagamento")',
        ),
        "modos_pagamento": (
            "/tables/payment-modes",
            "modo de pagamento",
            'listar_tabela_apoio(tabela="modos_pagamento")',
        ),
        "bancos": ("/tables/banks", "banco", 'listar_tabela_apoio(tabela="bancos")'),
        "contas_bancarias": ("/tables/bank-accounts", "conta bancária", "listar_contas_bancarias"),
        "motivos_documento": (
            "/tables/document-reasons", "motivo de documento", "listar_motivos_documento"
        ),
    }

    @mcp.tool()
    async def obter_registo_tabela_apoio(
        tabela: Literal[
            "taxas_iva",
            "razoes_isencao_iva",
            "condicoes_pagamento",
            "modos_pagamento",
            "bancos",
            "contas_bancarias",
            "motivos_documento",
        ],
        codigo: str,
    ) -> dict[str, Any]:
        """Devolve um registo de uma tabela de apoio pelo código, para
        traduzir um código visto noutro registo (ex. o `vat_id` de uma linha
        ou o `payment_method_id` de um cliente) sem listar a tabela inteira
        (`GET /tables/{tabela}/{id}`). Tabelas: taxas_iva (`/tables/vats`),
        razoes_isencao_iva (`/tables/exemption-reasons`),
        condicoes_pagamento (`/tables/payment-methods`), modos_pagamento
        (`/tables/payment-modes`), bancos (`/tables/banks`),
        contas_bancarias (`/tables/bank-accounts`) e motivos_documento
        (`/tables/document-reasons`). Para listar ou filtrar, usa
        `listar_tabela_apoio`, `listar_contas_bancarias` ou
        `listar_motivos_documento`.

        Args:
            tabela: a tabela (ver lista acima).
            codigo: código ou ID do registo, tal como aparece no campo "id"
                da listagem (ex. "N" numa taxa de IVA, "30" numa condição de
                pagamento, 1 num motivo de documento).

        Returns:
            "tabela" e "registo" (os mesmos campos da listagem, ex. numa
            taxa de IVA "id", "description", "value", "tax_type",
            "saft_tax_code").

        Erros:
            404 se não existir registo com esse código.
        """
        rota, rotulo, lista = tabelas_com_detalhe[tabela]
        try:
            response = await client.get(f"{rota}/{codigo}")
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe nenhum(a) {rotulo} com o código '{codigo}' (ver {lista})."
            ) from exc
        return {"tabela": tabela, "registo": response.get("data", {})}

    @mcp.tool()
    async def criar_setor_atividade(
        codigo: str,
        descricao: str,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria um setor de atividade económica, usado na ficha das entidades
        (`POST /tables/activity-sectors`). A API não tem forma de editar nem
        apagar setores: por omissão (`confirm=False`) só simula e diz se o
        código já existe; mostra-o ao utilizador e só depois repete com
        `confirm=True`. Para ver os existentes, usa
        `listar_tabela_apoio(tabela="setores_atividade")`.

        Args:
            codigo: código do novo setor, escolhido por ti (até 8
                caracteres).
            descricao: nome do setor (1 a 30 caracteres).
            confirm: `False` (omissão) só simula; `True` cria o setor.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "ja_existe" (o setor
            com esse código, ou `None`). Com `confirm=True`: o setor criado.

        Erros:
            `ValueError` se o código tiver mais de 8 caracteres ou a
            descrição não tiver entre 1 e 30. 422 se o código já existir.
        """
        if not codigo.strip() or len(codigo) > 8:
            raise ValueError("codigo tem de ter entre 1 e 8 caracteres.")
        if not descricao.strip() or len(descricao) > 30:
            raise ValueError("descricao tem de ter entre 1 e 30 caracteres.")
        dados = {"id": codigo, "description": descricao}
        if not confirm:
            existentes = (
                await client.get("/tables/activity-sectors", params={"id": codigo, "limit": 250})
            ).get("data", [])
            ja_existe = next(
                (x for x in existentes if isinstance(x, dict) and str(x.get("id")) == codigo),
                None,
            )
            return simular_escrita(
                f"criar o setor de atividade '{codigo}' ({descricao})",
                "POST", "/tables/activity-sectors", dados,
                ja_existe=ja_existe,
            )
        response = await client.post("/tables/activity-sectors", json=dados)
        return (response or {}).get("data", {})
