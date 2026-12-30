"""Tools MCP para os relatórios agregados da Oficina (`workshop/reports/*`).
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ..errors import OfficegestNotFoundError
from ._shared import validar_data_iso

_DIAS_HISTORICO = Literal[0, 7, 30, 90]
_AGRUPAR_TEMPOS = {"mecanico": "mechanic", "departamento": "department", "viatura": "vehicle"}
_ORDENAR_TEMPOS = {"nome": "name", "horas_picadas": "time_spent", "horas_faturadas": "time_invoiced"}


def _sem_nulos(**valores: Any) -> dict[str, Any]:
    return {k: v for k, v in valores.items() if v is not None}


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def relatorio_viaturas_em_parque() -> dict[str, Any]:
        """Recomendada para "que viaturas estão agora na oficina?". Lista atual
        das viaturas no parque da oficina: Ordens de
        Serviço abertas com estado ESP ou EXE, não anuladas, mais
        recentes primeiro, uma entrada por OS (`GET
        /workshop/reports/vehicles-in-park`). Para só as contagens por
        estado, usa `relatorio_viaturas_em_parque_por_estado`; para a
        contagem do dia e histórico, `relatorio_viaturas_em_parque_dia`;
        para filtros por estado/datas com intervenções e mecânicos,
        `relatorio_estados_ordens_servico`; para o monitor paginado,
        `listar_monitor_oficina`.

        Sem parâmetros nem paginação. Restrito às séries de faturação do
        utilizador (sem séries configuradas, vê todas).

        Returns:
            {"viaturas": [{"service_order_id",
            "vehicle_ref" (matrícula), "brand", "model", "customer"
            ({"id", "name"}), "entry_date"}]}.
        """
        response = await client.get("/workshop/reports/vehicles-in-park")
        return {"viaturas": response.get("data", [])}

    @mcp.tool()
    async def relatorio_viaturas_em_parque_por_estado() -> dict[str, Any]:
        """Contagem atual das viaturas no parque em três grupos — em
        espera, em execução e a aguardar peças — só números, sem a lista
        (`GET /workshop/reports/vehicles-in-park-by-status`). Para a
        lista de viaturas, usa `relatorio_viaturas_em_parque`; para o
        total do parque no dia e histórico,
        `relatorio_viaturas_em_parque_dia`.

        "Aguarda peças" ganha ao estado: uma OS em espera ou em execução
        a aguardar peças só conta em `awaiting_parts`. OS noutros estados
        (ex. personalizados do tenant) não contam em nenhum grupo, por
        isso os três valores podem não somar o total do parque.

        Returns:
            {"estados": [{"status" ("waiting"/"in_execution"/
            "awaiting_parts"), "count"}]} — sempre as três linhas, por
            esta ordem.
        """
        response = await client.get("/workshop/reports/vehicles-in-park-by-status")
        return {"estados": response.get("data", [])}

    @mcp.tool()
    async def relatorio_viaturas_em_parque_dia(
        id_armazem: int | None = None,
        dias_historico: _DIAS_HISTORICO | None = None,
        dias_comparacao: int | None = None,
    ) -> dict[str, Any]:
        """Número de Ordens de Serviço no parque no fim do dia de hoje,
        com comparação e série diária opcionais (`GET
        /workshop/reports/vehicles-in-park-by-day`). Conta todas as OS
        exceto rascunhos, anuladas, faturadas, entregues e marcações —
        critério diferente do ESP/EXE de `relatorio_viaturas_em_parque`
        (lista) e de `relatorio_viaturas_em_parque_por_estado`
        (contagens por estado). Conta por OS: duas OS da mesma viatura
        contam duas vezes.

        Args:
            id_armazem: ID do armazém (ver `listar_armazens`); omitido =
                todos.
            dias_historico: acrescenta a série diária "history" a
                terminar hoje; só 0, 7, 30 ou 90 (outro valor dá 422). A
                série é não-decrescente por construção da API: não a leias
                como evolução real do parque.
            dias_comparacao: acrescenta um bloco "comparison" com a
                contagem de N dias antes (ex. 1, 7, 30, 365).

        Returns:
            {"date", "count"} e, conforme os parâmetros,
            "warehouse_id", "comparison" ({"date", "count"}),
            "history".
        """
        response = await client.get(
            "/workshop/reports/vehicles-in-park-by-day",
            params=_sem_nulos(
                warehouse_id=id_armazem, history_days=dias_historico, compare_days=dias_comparacao
            ),
        )
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_ordens_servico_faturadas(
        id_armazem: int | None = None,
        dias_historico: _DIAS_HISTORICO | None = None,
        dias_comparacao: int | None = None,
        incluir_totais: bool | None = None,
    ) -> dict[str, Any]:
        """Número de Ordens de Serviço faturadas hoje (estado FAC), com
        valores faturados, comparação e série diária opcionais (`GET
        /workshop/reports/invoiced-service-orders`) — para "quantas OS
        faturámos hoje/esta semana". Para a faturação global de vendas,
        usa `resumo_vendas`.

        A série é um fluxo diário (dia sem faturação = zero real).
        `total` e `total_without_vat` são somados de forma independente:
        não subtraias um ao outro para obter o IVA.

        Args:
            id_armazem: ID do armazém (ver `listar_armazens`); omitido =
                todos.
            dias_historico: acrescenta a série diária "history"; só 0, 7,
                30 ou 90 (outro valor dá 422).
            dias_comparacao: acrescenta um bloco "comparison" para o dia
                N dias antes.
            incluir_totais: true para incluir "total" e
                "total_without_vat".

        Returns:
            {"date", "count"} e, conforme os parâmetros, "total",
            "total_without_vat", "comparison", "history".
        """
        response = await client.get(
            "/workshop/reports/invoiced-service-orders",
            params=_sem_nulos(
                warehouse_id=id_armazem,
                history_days=dias_historico,
                compare_days=dias_comparacao,
                include_totals=None if incluir_totais is None else int(incluir_totais),
            ),
        )
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_estados_ordens_servico(
        estados: list[str] | None = None,
        armazens: list[int] | None = None,
        departamentos: list[int] | None = None,
        series: list[int] | None = None,
        data_rececao_inicio: str | None = None,
        data_rececao_fim: str | None = None,
        data_entrega_inicio: str | None = None,
        data_entrega_fim: str | None = None,
        tem_data_entrega: bool | None = None,
        estados_orcamento: list[str] | None = None,
    ) -> dict[str, Any]:
        """Quadro de estados da oficina: uma entrada por Ordem de Serviço
        com estado, datas, viatura, intervenções, mecânicos com picagem
        ativa neste momento e documentos de venda ligados, filtrável por
        estado, armazém, departamento, série e datas (`GET
        /workshop/reports/service-order-statuses`). É a tool para saber que
        intervenções de uma OS já estão feitas. Para a lista simples
        do parque, usa `relatorio_viaturas_em_parque`; para listagem
        paginada de OS, `listar_ordens_servico`.

        Sem `estados`, a API usa ESP, EXE e MAR. ATENÇÃO: enviar
        `armazens`, `departamentos` ou `series` anula essa omissão e a
        resposta passa a abranger TODOS os estados — envia `estados`
        explicitamente sempre que o conjunto importar. Sem paginação.

        Args:
            estados: lista de códigos de estado (ver
                `listar_estados_configurados_ordem_servico`), ex. ["ESP",
                "EXE"]; omitida = ESP, EXE e MAR (ver aviso acima).
            armazens: lista de IDs de armazém (ver `listar_armazens`).
            departamentos: lista de IDs de departamento (ver
                `listar_tabela_apoio(tabela="departamentos")`).
            series: lista de números de série de faturação (ver
                `listar_series_documento`).
            data_rececao_inicio: data de receção mínima, "AAAA-MM-DD".
            data_rececao_fim: data de receção máxima, "AAAA-MM-DD".
            data_entrega_inicio: data de entrega mínima, "AAAA-MM-DD".
            data_entrega_fim: data de entrega máxima, "AAAA-MM-DD".
            tem_data_entrega: true = só OS com data de entrega; false =
                só sem.
            estados_orcamento: só OS com um orçamento ligado num destes estados
                (campo "status" de "budgets"; códigos dos orçamentos em
                `listar_estados_documento`, ex. ["RC"] = recusado); as OS sem
                orçamento ficam de fora. É a forma de responder a "que OS têm o
                orçamento recusado / por aprovar?" — os orçamentos em si não
                indicam a OS a que pertencem. Combina com `estados` (ex. todos os
                estados de OS) para não ficar limitado a ESP, EXE e MAR.

        Returns:
            {"ordens_servico": [{"number" (ID interno da OS),
            "document_number", "status", "date",
            "expected_delivery_date", "customer_id", "invoice_name",
            "vehicle_plate", "awaiting_parts", "priority",
            "completion_percentage", "interventions" ([{"sequence_number",
            "description", "is_executed" (true = feita), "estimated_time",
            "department", "observations"}]), "mechanics" (só os que têm
            picagem aberta agora: [{"employee_id", "name", "started_at",
            "show_in_monitor"}]), "budgets" ([{"number", "document_number",
            "document_type", "date", "status", "status_description"}]),
            "vehicle", ...}]}.
        """
        params = _sem_nulos(
            date_reception_start=data_rececao_inicio,
            date_reception_end=data_rececao_fim,
            date_delivery_start=data_entrega_inicio,
            date_delivery_end=data_entrega_fim,
            has_delivery_date=None if tem_data_entrega is None else int(tem_data_entrega),
        )
        if estados is not None:
            params["status[]"] = estados
        if armazens is not None:
            params["warehouses[]"] = armazens
        if departamentos is not None:
            params["departments[]"] = departamentos
        if series is not None:
            params["series[]"] = series
        if estados_orcamento is not None:
            params["budget_status[]"] = estados_orcamento
        response = await client.get("/workshop/reports/service-order-statuses", params=params)
        return {"ordens_servico": response.get("data", [])}

    @mcp.tool()
    async def relatorio_tempos_ordens_servico(
        data_inicio: str | None = None,
        data_fim: str | None = None,
    ) -> dict[str, Any]:
        """Horas picadas em Ordens de Serviço vs horas de mão-de-obra
        faturadas, por mês civil, para toda a oficina (`GET
        /workshop/reports/service-order-times`). Para as mesmas horas por
        mecânico, departamento ou viatura, usa
        `relatorio_tempos_ordens_servico_agrupado`; para horas por
        colaborador face ao objetivo,
        `relatorio_objetivos_mao_obra_por_colaborador`.

        As datas são expandidas aos meses completos a que pertencem;
        todos os meses da janela aparecem, com zeros se não houver horas.

        Args:
            data_inicio: "AAAA-MM-DD". Com as datas omitidas, usa o mês
                corrente e os três anteriores.
            data_fim: "AAAA-MM-DD".

        Returns:
            {"meses": [{"month" ("AAAA-MM"), "time_spent" (horas
            picadas), "time_invoiced" (horas de mão-de-obra faturadas,
            rateadas pelas mesmas tarefas)}]}.
        """
        response = await client.get(
            "/workshop/reports/service-order-times",
            params=_sem_nulos(start_date=data_inicio, end_date=data_fim),
        )
        return {"meses": response.get("data", [])}

    @mcp.tool()
    async def relatorio_tempos_ordens_servico_agrupado(
        agrupar_por: Literal["mecanico", "departamento", "viatura"] | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        ids_colaboradores: list[int] | None = None,
        ids_departamentos: list[int] | None = None,
        matriculas: list[str] | None = None,
        por_mes: bool | None = None,
        ordenar_por: Literal["nome", "horas_picadas", "horas_faturadas"] | None = None,
        descendente: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Horas picadas em Ordens de Serviço e horas de mão-de-obra
        faturadas, uma linha por mecânico, por departamento ou por viatura
        (`GET /workshop/reports/service-order-times/grouped`). Para "que
        mecânico picou mais horas?", "horas por departamento" ou "horas
        gastas em cada viatura". Os números são os do separador
        Colaboradores do relatório de tempos da aplicação. Para o total da
        oficina por mês, usa `relatorio_tempos_ordens_servico`.

        A janela conta pelo dia da picagem, sem expandir aos meses
        completos. As OS sem viatura e as horas de colaboradores sem
        departamento formam um grupo com "id" e "name" a null.

        Args:
            agrupar_por: "mecanico" (omissão), "departamento" ou "viatura"
                (matrícula da OS).
            data_inicio: primeiro dia, "AAAA-MM-DD"; omissão: dia 1 do mês
                corrente.
            data_fim: último dia, "AAAA-MM-DD"; omissão: fim do mês
                corrente. A janela tem no máximo 24 meses civis.
            ids_colaboradores: só as horas destes colaboradores (ver
                `listar_mecanicos`).
            ids_departamentos: só as horas de colaboradores destes
                departamentos (ver
                `listar_tabela_apoio(tabela="departamentos")`).
            matriculas: só as OS destas matrículas.
            por_mes: `True` repete cada grupo por mês ("month" "AAAA-MM")
                em que picou horas; os meses somam o total do grupo.
            ordenar_por: "nome" (omissão), "horas_picadas" ou
                "horas_faturadas".
            descendente: `True` ordena do maior para o menor.
            limit: grupos por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            {"grupos": [{"group" ({"id" (código do colaborador, ID do
            departamento ou matrícula, em texto), "name"}), "month" (null sem
            `por_mes`), "time_spent" (horas picadas), "time_invoiced" (horas
            de mão-de-obra faturadas, rateadas pelas mesmas picagens)}],
            "pagina", "por_pagina", "tem_mais"}.

        Erros:
            422 se `data_inicio` for depois de `data_fim`, se a janela passar
            de 24 meses ou se uma data não existir. Um ID de colaborador ou de
            departamento tem de ser maior que 0.
        """
        for valor, nome in ((data_inicio, "data_inicio"), (data_fim, "data_fim")):
            if valor is not None:
                validar_data_iso(valor, nome)
        params = _sem_nulos(
            start_date=data_inicio,
            end_date=data_fim,
            group_by=None if agrupar_por is None else _AGRUPAR_TEMPOS[agrupar_por],
            split_by_month=None if por_mes is None else ("true" if por_mes else "false"),
            order=None if ordenar_por is None else _ORDENAR_TEMPOS[ordenar_por],
            sorder=None if descendente is None else ("desc" if descendente else "asc"),
            limit=limit,
            page=page,
        )
        if ids_colaboradores:
            params["employee_id[]"] = ids_colaboradores
        if ids_departamentos:
            params["department_id[]"] = ids_departamentos
        if matriculas:
            params["plate[]"] = matriculas
        response = await client.get(
            "/workshop/reports/service-order-times/grouped", params=params
        )
        meta = response.get("meta", {})
        return {
            "grupos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    def _pagina(response: Any, chave: str) -> dict[str, Any]:
        meta = response.get("meta", {}) if isinstance(response, dict) else {}
        return {
            chave: response.get("data", []) if isinstance(response, dict) else [],
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    def _datas(data_inicio: str | None, data_fim: str | None) -> None:
        for valor, nome in ((data_inicio, "data_inicio"), (data_fim, "data_fim")):
            if valor is not None:
                validar_data_iso(valor, nome)

    @mcp.tool()
    async def relatorio_intervencoes_oficina(
        data_inicio: str | None = None,
        data_fim: str | None = None,
        ids_intervencoes: list[int] | None = None,
        ids_departamentos: list[int] | None = None,
        incluir_sem_intervencao: bool | None = None,
        ordenar_por: Literal["name", "orders_count", "time_spent", "cost", "invoiced_sale", "margin"]
        | None = None,
        descendente: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Ordens de serviço agregadas por tipo de intervenção numa janela de
        datas da OS (`GET /workshop/reports/interventions`): número de OS,
        horas previstas, picadas e faturadas, custo, venda faturada sem IVA e
        margem. Para "que intervenções fazemos mais?" ou "quais dão mais
        margem?". As OS em rascunho (RAS) e anuladas ficam de fora. A
        mão-de-obra faturada de cada OS reparte-se pelas suas intervenções
        pelas horas faturáveis, e o custo é o das horas picadas; só as OS com
        horas picadas recebem mão-de-obra faturada.

        Args:
            data_inicio: primeiro dia, "AAAA-MM-DD"; omissão: dia 1 do mês
                corrente.
            data_fim: último dia, "AAAA-MM-DD"; omissão: fim do mês corrente.
                A janela tem no máximo 24 meses civis.
            ids_intervencoes: só estas intervenções ("id" de
                `listar_intervencoes`).
            ids_departamentos: só estes departamentos.
            incluir_sem_intervencao: `True` acrescenta a linha com
                "intervention" null (horas e artigos sem intervenção).
            ordenar_por: "orders_count" (omissão), "name", "time_spent",
                "cost", "invoiced_sale" ou "margin".
            descendente: `False` ordena do menor para o maior (omissão: do
                maior).
            limit: linhas por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            {"intervencoes": [{"intervention" ({"id", "name"} ou null),
            "orders_count", "time_planned", "time_spent", "time_invoiced"
            (horas), "cost", "invoiced_sale", "margin"}], "pagina",
            "por_pagina", "tem_mais"}.

        Erros:
            422 se a janela passar de 24 meses ou `data_inicio` for depois de
            `data_fim`.
        """
        _datas(data_inicio, data_fim)
        params = _sem_nulos(
            start_date=data_inicio,
            end_date=data_fim,
            include_unassigned=None if incluir_sem_intervencao is None
            else ("true" if incluir_sem_intervencao else "false"),
            order=ordenar_por,
            sorder=None if descendente is None else ("desc" if descendente else "asc"),
            limit=limit,
            page=page,
        )
        if ids_intervencoes:
            params["intervention_id[]"] = ids_intervencoes
        if ids_departamentos:
            params["department_id[]"] = ids_departamentos
        response = await client.get("/workshop/reports/interventions", params=params)
        return _pagina(response, "intervencoes")

    @mcp.tool()
    async def relatorio_faturado_por_marca(
        data_inicio: str | None = None,
        data_fim: str | None = None,
        ids_marcas: list[int] | None = None,
        ordenar_por: Literal["invoiced_total", "documents_count", "brand"] | None = None,
        descendente: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Total faturado e número de documentos por marca de viatura numa
        janela de datas do documento (`GET /workshop/reports/invoiced-by-brand`),
        os mesmos números do relatório "Marcas mais intervencionadas" da
        aplicação. Contam os documentos não anulados que mexem na conta
        corrente e têm viatura com marca (faturas, faturas-recibo,
        simplificadas e notas de crédito). O total é com IVA e as notas de
        crédito somam como positivas, como na aplicação. Respeita as séries a
        que o utilizador tem acesso. Para as marcas atendidas no mês (por OS),
        usa `relatorio_marcas_atendidas_mes`.

        Args:
            data_inicio: primeiro dia, "AAAA-MM-DD"; omissão: dia 1 do mês
                corrente.
            data_fim: último dia, "AAAA-MM-DD"; omissão: fim do mês corrente.
            ids_marcas: só estas marcas ("id" de `listar_marcas_viatura`).
            ordenar_por: "invoiced_total" (omissão), "documents_count" ou
                "brand".
            descendente: sentido da ordenação (omissão: do maior para os
                totais, alfabética para a marca).
            limit: linhas por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            {"marcas": [{"brand" ({"id", "name"}), "documents_count"
            (linhas de documento, não OS), "invoiced_total"}], "pagina",
            "por_pagina", "tem_mais"}.
        """
        _datas(data_inicio, data_fim)
        params = _sem_nulos(
            start_date=data_inicio,
            end_date=data_fim,
            order=ordenar_por,
            sorder=None if descendente is None else ("desc" if descendente else "asc"),
            limit=limit,
            page=page,
        )
        if ids_marcas:
            params["brand_id[]"] = ids_marcas
        response = await client.get("/workshop/reports/invoiced-by-brand", params=params)
        return _pagina(response, "marcas")

    @mcp.tool()
    async def relatorio_rentabilidade_mecanicos(
        data_inicio: str | None = None,
        data_fim: str | None = None,
        ids_colaboradores: list[int] | None = None,
        ids_departamentos: list[int] | None = None,
        por_mes: bool | None = None,
        ordenar_por: Literal["name", "difference", "cost", "invoiced_sale", "time_spent"] | None = None,
        descendente: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Rentabilidade de cada mecânico numa janela (`GET
        /workshop/reports/service-order-times/profitability`): horas picadas,
        horas de mão-de-obra faturadas, custo dessas horas, venda faturada
        sem IVA atribuída ao mecânico e a diferença. Para "que mecânico dá
        mais lucro?" ou "quem custa mais do que fatura?". Os números são os do
        separador Colaboradores do relatório de tempos da aplicação, somados
        por mecânico. Para só as horas, usa
        `relatorio_tempos_ordens_servico_agrupado`.

        Args:
            data_inicio: primeiro dia (dia da picagem), "AAAA-MM-DD"; omissão:
                dia 1 do mês corrente.
            data_fim: último dia, "AAAA-MM-DD"; omissão: fim do mês corrente.
                A janela tem no máximo 24 meses civis.
            ids_colaboradores: só estes mecânicos ("id" de
                `listar_mecanicos`); a venda de cada OS continua repartida por
                todos os mecânicos dela.
            ids_departamentos: só horas de colaboradores destes departamentos.
            por_mes: `True` repete cada mecânico por mês ("month" "AAAA-MM").
            ordenar_por: "name" (omissão), "difference", "cost",
                "invoiced_sale" ou "time_spent".
            descendente: `True` ordena do maior para o menor.
            limit: linhas por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            {"mecanicos": [{"group" ({"id" (código, em texto), "name"}),
            "month" (null sem `por_mes`), "time_spent", "time_invoiced",
            "cost", "invoiced_sale", "difference"}], "pagina", "por_pagina",
            "tem_mais"}.

        Erros:
            422 se a janela passar de 24 meses ou `data_inicio` for depois de
            `data_fim`.
        """
        _datas(data_inicio, data_fim)
        params = _sem_nulos(
            start_date=data_inicio,
            end_date=data_fim,
            split_by_month=None if por_mes is None else ("true" if por_mes else "false"),
            order=ordenar_por,
            sorder=None if descendente is None else ("desc" if descendente else "asc"),
            limit=limit,
            page=page,
        )
        if ids_colaboradores:
            params["employee_id[]"] = ids_colaboradores
        if ids_departamentos:
            params["department_id[]"] = ids_departamentos
        response = await client.get(
            "/workshop/reports/service-order-times/profitability", params=params
        )
        return _pagina(response, "mecanicos")

    @mcp.tool()
    async def relatorio_objetivos_mao_obra_por_colaborador(
        data_inicio: str | None = None,
        data_fim: str | None = None,
        ids_colaboradores: list[int] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Horas de Ordens de Serviço e de tarefas de mecânico por
        colaborador e por mês, face ao objetivo mensal de horas de
        mão-de-obra (`GET /workshop/reports/objectives-by-employee`).
        Para o total da oficina sem objetivos, usa
        `relatorio_tempos_ordens_servico`.

        Só aparecem pares colaborador/mês com objetivo positivo e horas
        picadas em OS; sem objetivos configurados, devolve lista vazia. Um
        intervalo que cobre só parte de um mês compara horas parciais
        com o objetivo mensal completo. Pagina: com "tem_mais" `True`, pede
        a página seguinte antes de tirar conclusões sobre a equipa toda.

        Args:
            data_inicio: data mínima de picagem, "AAAA-MM-DD". Com as
                datas omitidas, usa o mês corrente.
            data_fim: data máxima de picagem, "AAAA-MM-DD".
            ids_colaboradores: só estes colaboradores ("employee_id"; ver
                `listar_mecanicos`).
            limit: linhas colaborador/mês por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            {"objetivos": [{"employee_id", "employee_name", "year", "month",
            "osv_hours" (horas picadas em OS), "task_hours" (horas de tarefas
            de mecânico), "total_hours" (soma das duas), "objective_hours"
            (objetivo do mês), "difference_hours" (total menos objetivo),
            "achievement_percent" (% do objetivo)}], "pagina", "por_pagina",
            "tem_mais"}.
        """
        for valor, nome in ((data_inicio, "data_inicio"), (data_fim, "data_fim")):
            if valor is not None:
                validar_data_iso(valor, nome)
        params: dict[str, Any] = _sem_nulos(
            **{"filter[clock_at][gte]": data_inicio, "filter[clock_at][lte]": data_fim},
            limit=limit,
            page=page,
        )
        if ids_colaboradores:
            params["filter[employees][]"] = ids_colaboradores
        try:
            response = await client.get(
                "/workshop/reports/objectives-by-employee", params=params
            )
        except OfficegestNotFoundError:
            return {"objetivos": [], "pagina": page, "por_pagina": limit, "tem_mais": False}
        meta = response.get("meta", {}) if isinstance(response, dict) else {}
        return {
            "objetivos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def relatorio_marcas_atendidas_mes() -> dict[str, Any]:
        """Número de Ordens de Serviço do mês civil corrente por marca de
        viatura (`GET /workshop/reports/brands-served-current-month`).
        Sem parâmetros: só o mês corrente.

        Exclui anuladas, rascunhos, faturadas e marcações; as entregues
        contam. Conta por OS (a mesma viatura em duas OS conta duas
        vezes).

        Returns:
            {"month" ("AAAA-MM"), "brands": [{"brand", "count"}]}.
        """
        response = await client.get("/workshop/reports/brands-served-current-month")
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_alertas_inspecao(dias: int | None = None) -> dict[str, Any]:
        """Viaturas cuja próxima inspeção periódica cai entre hoje e daqui
        a N dias (`GET /workshop/reports/inspection-alerts`). Único
        alerta com limite inferior: inspeções já em atraso NÃO aparecem.
        Viaturas sem proprietário são excluídas. Para seguro, IUC, carta
        ADR e planos de manutenção, usa os outros `relatorio_alertas_*`.

        Args:
            dias: tamanho da janela em dias, a contar de hoje.

        Returns:
            {"alertas": [{"vehicle_ref", "brand", "model", "owner"
            ({"id", "name"}), "due_date"}]}.
        """
        response = await client.get(
            "/workshop/reports/inspection-alerts", params=_sem_nulos(days=dias)
        )
        return {"alertas": response.get("data", [])}

    @mcp.tool()
    async def relatorio_alertas_seguro(dias: int | None = None) -> dict[str, Any]:
        """Viaturas cujo seguro expira até daqui a N dias, incluindo
        apólices já expiradas há muito (sem limite inferior) (`GET
        /workshop/reports/insurance-alerts`). Para inspeções, usa
        `relatorio_alertas_inspecao`.

        Args:
            dias: tamanho da janela em dias, a contar de hoje.

        Returns:
            {"alertas": lista de viaturas}.
        """
        response = await client.get(
            "/workshop/reports/insurance-alerts", params=_sem_nulos(days=dias)
        )
        return {"alertas": response.get("data", [])}

    @mcp.tool()
    async def relatorio_alertas_iuc(dias: int | None = None) -> dict[str, Any]:
        """Viaturas cujo IUC (imposto único de circulação) expira até
        daqui a N dias, com o último valor pago, incluindo já expirados
        (sem limite inferior) (`GET /workshop/reports/road-tax-alerts`).

        Args:
            dias: tamanho da janela em dias, a contar de hoje.

        Returns:
            {"alertas": lista de viaturas}.
        """
        response = await client.get(
            "/workshop/reports/road-tax-alerts", params=_sem_nulos(days=dias)
        )
        return {"alertas": response.get("data", [])}

    @mcp.tool()
    async def relatorio_alertas_carta_conducao(dias: int | None = None) -> dict[str, Any]:
        """Condutores cuja carta ADR expira até daqui a N dias, incluindo
        já expiradas (sem limite inferior) (`GET
        /workshop/reports/driver-licence-alerts`).

        Args:
            dias: tamanho da janela em dias, a contar de hoje.

        Returns:
            {"alertas": lista de condutores}.
        """
        response = await client.get(
            "/workshop/reports/driver-licence-alerts", params=_sem_nulos(days=dias)
        )
        return {"alertas": response.get("data", [])}

    @mcp.tool()
    async def relatorio_alertas_plano_manutencao(
        dias: int | None = None,
        tolerancia_km: int | None = None,
    ) -> dict[str, Any]:
        """Planos de manutenção pendentes que já estão devidos (`GET
        /workshop/reports/maintenance-plan-alerts`): o contador do plano
        está dentro da tolerância de km da leitura atual da viatura, ou
        a data limite cai na janela, ou o plano não tem data limite
        (estes vêm no fim). Para a lista bruta de avisos configurados,
        sem este filtro, usa `listar_avisos_manutencao`.

        Args:
            dias: janela em dias para a data limite, a contar de hoje.
            tolerancia_km: tolerância em km entre o contador limite do
                plano e a leitura atual da viatura.

        Returns:
            {"alertas": [{"plan_id", "vehicle_ref", "limit_reading",
            "current_reading", "services", "service_count",
            "due_date"}]}.
        """
        response = await client.get(
            "/workshop/reports/maintenance-plan-alerts",
            params=_sem_nulos(days=dias, km_tolerance=tolerancia_km),
        )
        return {"alertas": response.get("data", [])}
