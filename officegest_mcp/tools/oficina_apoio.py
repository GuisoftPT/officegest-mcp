"""Tools MCP complementares da Oficina (`workshop/*`): mecânicos, ocupação,
sinistros, leituras de matrícula, definições de agenda, marcas, modelos e
notas de viatura.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ..errors import OfficegestAPIError, OfficegestNotFoundError
from ._shared import (
    mesclar_extra,
    nao_encontrado,
    obter_ou_404,
    resolver_numero_os,
    simular_escrita,
    validar_data_iso,
)


def _sem_nulos(**valores: Any) -> dict[str, Any]:
    return {k: v for k, v in valores.items() if v is not None}


def _paginacao(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "pagina": meta.get("current_page"),
        "por_pagina": meta.get("per_page"),
        "tem_mais": meta.get("has_more"),
    }


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_mecanicos(
        nome: str | None = None,
        pesquisa: str | None = None,
        id_departamento: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os mecânicos da oficina — colaboradores ativos marcados
        como mecânicos, sem estado de ocupação (`GET /workshop/mechanics`).
        Para saber quem está livre agora, usa
        `obter_disponibilidade_mecanicos_oficina`; para a ocupação por dia,
        `obter_ocupacao_mecanicos`; para todos os funcionários,
        `procurar_colaboradores`. Inclui linhas de produção/departamentos
        com nome "N - Secção".

        Args:
            nome: filtra pelo nome do mecânico.
            pesquisa: texto livre a procurar.
            id_departamento: ID do departamento (campo "id" de
                `listar_tabela_apoio(tabela="departamentos")`).
            limit: máximo de resultados por página; omissão da API 15.
            page: número da página, a partir de 1.

        Returns:
            "mecanicos": lista de {"id" (é o `employee_id`/`id_mecanico`
            das outras tools de oficina), "name", "department_id" (nem
            sempre presente)}. "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            "/workshop/mechanics",
            params=_sem_nulos(
                name=nome, search=pesquisa, department_id=id_departamento, limit=limit, page=page
            ),
        )
        return {"mecanicos": response.get("data", []), **_paginacao(response.get("meta", {}))}

    @mcp.tool()
    async def obter_tempo_alocado_oficina(
        inicio: str,
        id_armazem: int | None = None,
        id_mecanico: int | None = None,
    ) -> dict[str, Any]:
        """Capacidade e tempo já marcado na oficina para os próximos 5 dias
        úteis a partir de `inicio`, por departamento ou para um mecânico (`GET
        /workshop/appointments/allocated-time`): responde a "temos espaço para
        marcar esta semana?". Conta as marcações ligadas a viatura ou OS que
        não são faltas, repartidas pelos departamentos das intervenções. Salta
        dias não úteis e feriados (salvo se a oficina permitir marcações
        nesses dias). Para a ocupação por mecânico num intervalo à escolha,
        usa `obter_ocupacao_mecanicos`.

        Args:
            inicio: primeiro dia, "AAAA-MM-DD".
            id_armazem: só a oficina/armazém com este ID ("id" de
                `listar_armazens`); ignorado com `id_mecanico`.
            id_mecanico: só este mecânico ("id" de `listar_mecanicos`).

        Returns:
            Por departamento: {"departamentos": [{"department_id" (`None` =
            marcações sem departamento), "time_allocation": [{"date",
            "total_time" (capacidade, minutos), "allocated_time" (marcado,
            minutos)}]}]}. Com `id_mecanico`: {"dias": [{"date", "total_time",
            "allocated_time"}]} (capacidade 0 se o mecânico não estiver ativo).
        """
        validar_data_iso(inicio, "inicio")
        if id_mecanico is not None:
            response = await client.get(
                f"/workshop/appointments/allocated-time/{id_mecanico}", params={"start": inicio}
            )
            return {"dias": response.get("data", [])}
        response = await client.get(
            "/workshop/appointments/allocated-time",
            params=_sem_nulos(start=inicio, warehouse_id=id_armazem),
        )
        return {"departamentos": response.get("data", [])}

    @mcp.tool()
    async def obter_ocupacao_mecanicos(
        inicio: str,
        fim: str,
        id_armazem: int | None = None,
        departamentos: list[int] | None = None,
        colaboradores: list[int] | None = None,
    ) -> dict[str, Any]:
        """Mapa de ocupação de cada mecânico por dia num intervalo de
        datas: minutos ocupados por marcações vs. capacidade, e o estado
        do dia (`GET /workshop/mechanic-availability/occupancy`). Serve
        para planear marcações em dias futuros. Para quem está livre ou
        ocupado neste momento, usa `obter_disponibilidade_mecanicos_oficina`.

        Args:
            inicio: primeiro dia, "AAAA-MM-DD"; obrigatório.
            fim: último dia, "AAAA-MM-DD"; obrigatório.
            id_armazem: só a oficina/armazém com este ID (campo "id" de
                `listar_armazens`).
            departamentos: lista de IDs de departamento (de
                `listar_tabela_apoio(tabela="departamentos")`).
            colaboradores: lista de IDs de mecânico (campo "id" de
                `listar_mecanicos`).

        Returns:
            "mecanicos": lista de {"employee_id", "nome" (de
            `listar_mecanicos`; algumas entradas são secções, ex. "1 -
            Chaparia"), "department_id", "days": [{"date", "status" (ex.
            "available"), "capacity_minutes", "occupied_minutes"}]}.

        Erros:
            `ValueError` se `inicio` ou `fim` não for uma data válida em
            "AAAA-MM-DD".
        """
        validar_data_iso(inicio, "inicio")
        validar_data_iso(fim, "fim")
        params = _sem_nulos(start=inicio, end=fim, warehouse_id=id_armazem)
        if departamentos is not None:
            params["departments[]"] = departamentos
        if colaboradores is not None:
            params["employees[]"] = colaboradores
        response = await client.get("/workshop/mechanic-availability/occupancy", params=params)
        ocupacao = response.get("data", [])
        try:
            mecanicos = (
                await client.get("/workshop/mechanics", params={"limit": 100})
            ).get("data", [])
        except OfficegestAPIError:
            mecanicos = []  # os nomes são um extra; a ocupação vale por si
        nomes = {m.get("id"): m.get("name") for m in mecanicos if isinstance(m, dict)}
        for linha in ocupacao:
            if isinstance(linha, dict):
                linha["nome"] = nomes.get(linha.get("employee_id"))
        return {"mecanicos": ocupacao}

    @mcp.tool()
    async def listar_proximas_marcacoes_oficina(
        inicio: str | None = None,
        id_colaborador: int | None = None,
        concluidas: bool | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Próximas marcações de oficina DO COLABORADOR AUTENTICADO (ou de
        `id_colaborador`) ligadas a uma viatura/OS, a partir de uma data
        (omissão: hoje), sem data final, por ID descendente (`GET
        /workshop/appointments/upcoming`); por omissão só as não concluídas.
        Vazia não quer dizer que a oficina não tem marcações: para a agenda de
        todos, usa `listar_marcacoes_oficina` com `inicio`/`fim`.

        Args:
            inicio: data a partir da qual listar, "AAAA-MM-DD"; omissão
                hoje.
            id_colaborador: ID do colaborador/mecânico cujas marcações
                listar (campo "id" de `listar_mecanicos`); omissão o
                colaborador autenticado.
            concluidas: True só concluídas, False só por concluir.
            limit: máximo de resultados.

        Returns:
            "marcacoes": lista de {"id", "subject", "start", "end",
            "entities": [{"id", "type", "name"}], "vehicle_ref"}.
        """
        response = await client.get(
            "/workshop/appointments/upcoming",
            params=_sem_nulos(
                start=inicio,
                employee_id=id_colaborador,
                is_done=None if concluidas is None else int(concluidas),
                limit=limit,
            ),
        )
        return {"marcacoes": response.get("data", [])}

    @mcp.tool()
    async def obter_definicoes_agenda_oficina() -> dict[str, Any]:
        """Definições de visualização da agenda de oficina do utilizador
        autenticado e todos os perfis disponíveis — omissão, pessoal, por
        departamento (`GET /workshop/agenda-settings`). Diz que campos a
        agenda mostra em cada marcação; não devolve marcações (para isso,
        usa `listar_marcacoes_oficina`). Só leitura.

        Returns:
            {"active" (chave do perfil ativo, ex. "department_1"),
            "settings": [{"key", "type", "relation_id", "config" (que
            campos mostrar em cada marcação)}]}.
        """
        response = await client.get("/workshop/agenda-settings")
        return response.get("data", {})

    @mcp.tool()
    async def listar_notas_viatura(
        matricula: str,
        contexto: str | None = None,
    ) -> dict[str, Any]:
        """Notas em texto registadas numa viatura, mais recentes
        primeiro, com os contextos em que cada nota deve aparecer (`GET
        /workshop/vehicles/{matricula}/notes`). Não inclui peças nem
        serviços faturados: para esse histórico, usa
        `listar_historico_artigos_viatura`.

        Args:
            matricula: matrícula da viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente). Não pode ser vazia.
            contexto: só as notas marcadas para este contexto (valor de
                contexto que aparece nas notas devolvidas).

        Returns:
            "notas": lista de notas (vazia se não houver).
        """
        if not matricula.strip():
            raise ValueError("matricula não pode ser uma string vazia.")
        response = await client.get(
            f"/workshop/vehicles/{matricula}/notes", params=_sem_nulos(context=contexto)
        )
        return {"notas": response.get("data", [])}

    @mcp.tool()
    async def obter_assiduidade_marcacoes_cliente(id_cliente: int) -> dict[str, Any]:
        """Faltas de um cliente nas últimas 10 marcações já passadas, de
        oficina e de CRM (`GET
        /workshop/customers/{id}/appointment-attendance`). Útil para
        decidir se vale a pena confirmar uma marcação nova.

        Args:
            id_cliente: ID interno do cliente (campo "id" de
                `procurar_clientes`).

        Returns:
            {"no_shows" (faltas), "total" (marcações consideradas, até
            10)}.
        """
        response = await client.get(f"/workshop/customers/{id_cliente}/appointment-attendance")
        return response.get("data", {})

    @mcp.tool()
    async def listar_sinistros(
        id_estado: int | None = None,
        matricula: str | None = None,
        id_cliente: int | None = None,
        id_seguradora: int | None = None,
        id_armazem: int | None = None,
        numero_processo: str | None = None,
        pesquisa: str | None = None,
        limit: int | None = None,
        page: int | None = None,
        data_sinistro_inicio: str | None = None,
        data_sinistro_fim: str | None = None,
    ) -> dict[str, Any]:
        """Lista sinistros de seguradora tratados pela oficina, com
        estado, viatura e cliente (`GET /workshop/claims`). Para o
        detalhe de um, usa `obter_sinistro`.

        Args:
            id_estado: ID do estado do sinistro (campo "id" de
                `listar_estados_sinistro`).
            matricula: matrícula da viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            id_cliente: ID interno do cliente (campo "id" de
                `procurar_clientes`).
            id_seguradora: ID interno da seguradora (campo "insurer_id"
                de sinistros já devolvidos).
            id_armazem: ID do armazém/oficina (campo "id" de
                `listar_armazens`).
            numero_processo: número de processo do sinistro (campo
                "process_number").
            pesquisa: texto livre a procurar.
            limit: máximo de resultados por página; omissão 15.
            page: número da página, a partir de 1.
            data_sinistro_inicio: só sinistros com data do sinistro
                ("claim_date") nesta data ou depois, "AAAA-MM-DD".
            data_sinistro_fim: só sinistros com data do sinistro até esta
                data (inclusive), "AAAA-MM-DD".

        Returns:
            "sinistros": lista de {"id" (ID interno, para
            `obter_sinistro`), "process_number", "plate", "customer_id",
            "insurer_id", "status_id", "status", "repair_value",
            "claim_date", "expected_entry_date", "closed_at"}. "pagina",
            "por_pagina", "tem_mais".
        """
        params = _sem_nulos(
            status_id=id_estado,
            plate=matricula,
            customer_id=id_cliente,
            insurer_id=id_seguradora,
            warehouse_id=id_armazem,
            process_number=numero_processo,
            search=pesquisa,
            limit=limit,
            page=page,
        )
        for valor, nome, chave in (
            (data_sinistro_inicio, "data_sinistro_inicio", "filter[claim_date][gte]"),
            (data_sinistro_fim, "data_sinistro_fim", "filter[claim_date][lte]"),
        ):
            if valor is not None:
                validar_data_iso(valor, nome)
                params[chave] = valor
        response = await client.get("/workshop/claims", params=params)
        return {"sinistros": response.get("data", []), **_paginacao(response.get("meta", {}))}

    @mcp.tool()
    async def obter_sinistro(id_sinistro: int) -> dict[str, Any]:
        """Detalhe de um sinistro de seguradora tratado pela oficina,
        incluindo estado, viatura e cliente (`GET /workshop/claims/{id}`).
        Para pesquisar por matrícula, cliente ou processo, usa
        `listar_sinistros`.

        Args:
            id_sinistro: ID interno do sinistro (campo "id" de
                `listar_sinistros`; não é o número de processo).

        Returns:
            O sinistro, com os campos de `listar_sinistros`.

        Erros:
            404 se não existir sinistro com esse ID.
        """
        try:
            response = await client.get(f"/workshop/claims/{id_sinistro}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum sinistro com o ID {id_sinistro}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        return response.get("data", {})

    @mcp.tool()
    async def listar_estados_sinistro() -> dict[str, Any]:
        """Estados de sinistro configurados, pela ordem de apresentação
        (`GET /workshop/claims/statuses`). Dá os IDs para filtrar
        `listar_sinistros` por estado.

        Returns:
            Objeto com "estados": lista de {"id", "description",
            "sort_order", "has_associated_documents" (nem sempre
            presente)}.
        """
        response = await client.get("/workshop/claims/statuses")
        return {"estados": response.get("data", [])}

    @mcp.tool()
    async def criar_sinistro(
        matricula: str,
        id_estado: int,
        id_armazem: int,
        numero_processo: str,
        id_cliente: int | None = None,
        id_seguradora: int | None = None,
        designacao: str | None = None,
        descricao: str | None = None,
        dias_reparacao: int | None = None,
        data_sinistro: str | None = None,
        data_participacao: str | None = None,
        data_entrada_prevista: str | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista um sinistro de seguradora para uma viatura (`POST
        /workshop/claims`). A API não tem forma de editar nem apagar
        sinistros: por omissão (`confirm=False`) só simula e mostra a viatura
        e o cliente que ficariam associados; mostra-o ao utilizador e só
        depois repete com `confirm=True`.

        Sem `id_cliente`, o sinistro fica do proprietário da viatura. As
        datas voltam como a meia-noite de Lisboa em UTC: no horário de verão
        aparecem na véspera às 23:00 ("...T23:00:00+00:00").

        Args:
            matricula: matrícula da viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            id_estado: estado inicial (campo "id" de `listar_estados_sinistro`).
            id_armazem: ID do armazém/oficina (campo "id" de `listar_armazens`,
                no grupo stock).
            numero_processo: número do processo na seguradora (até 25 caracteres).
            id_cliente: ID interno do cliente; omissão: o proprietário da viatura.
            id_seguradora: ID interno da seguradora (campo "insurer_id" de
                `listar_sinistros`).
            designacao: nome curto mostrado na lista de sinistros (até 30 caracteres).
            descricao: descrição do sinistro.
            dias_reparacao: dias de reparação estimados.
            data_sinistro: data do sinistro, "AAAA-MM-DD".
            data_participacao: data da participação, "AAAA-MM-DD".
            data_entrada_prevista: data prevista de entrada da viatura, "AAAA-MM-DD".
            extra: outros campos com os nomes da API (ex.
                "expected_service_order_date").
            confirm: `False` (omissão) só simula; `True` regista o sinistro.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "viatura_existe" e
            "proprietario" ({"id", "name"} do dono da viatura, quando existe).
            Com `confirm=True`: o sinistro criado (formato de `obter_sinistro`),
            com "id".

        Erros:
            422 se faltar matrícula, estado, armazém ou número de processo.
        """
        for nome, valor in (
            ("data_sinistro", data_sinistro),
            ("data_participacao", data_participacao),
            ("data_entrada_prevista", data_entrada_prevista),
        ):
            if valor is not None:
                validar_data_iso(valor, nome)
        dados = _sem_nulos(
            plate=matricula,
            status_id=id_estado,
            warehouse_id=id_armazem,
            process_number=numero_processo,
            customer_id=id_cliente,
            insurer_id=id_seguradora,
            name=designacao,
            description=descricao,
            repair_days=dias_reparacao,
            claim_date=data_sinistro,
            report_date=data_participacao,
            expected_entry_date=data_entrada_prevista,
        )
        mesclar_extra(dados, extra)

        if not confirm:
            try:
                viatura = (await client.get(f"/workshop/vehicles/{matricula}")).get("data", {})
            except OfficegestNotFoundError:
                viatura = None
            return simular_escrita(
                f"registar o sinistro '{numero_processo}' da viatura {matricula}",
                "POST", "/workshop/claims", dados,
                viatura_existe=viatura is not None,
                proprietario=(
                    {"id": viatura.get("owner_customer_id"), "name": viatura.get("owner_name")}
                    if isinstance(viatura, dict) else None
                ),
            )

        response = await client.post("/workshop/claims", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def listar_leituras_matricula_camara(
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Leituras de matrícula feitas por câmaras na entrada da oficina,
        com a informação da viatura (`GET /workshop/camera-plates`). Vem
        vazia se a oficina não tiver câmaras configuradas. Para os dados
        de uma viatura, usa `obter_viatura`.

        Args:
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "leituras": lista de leituras. "pagina", "por_pagina",
            "tem_mais".
        """
        response = await client.get(
            "/workshop/camera-plates", params=_sem_nulos(limit=limit, page=page)
        )
        return {"leituras": response.get("data", []), **_paginacao(response.get("meta", {}))}

    async def _obter_tabela_viatura(rota: str, id_registo: int, rotulo: str, lista: str) -> Any:
        try:
            response = await client.get(f"{rota}/{id_registo}")
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe {rotulo} com o ID {id_registo} (ver {lista})."
            ) from exc
        return response.get("data", {})

    @mcp.tool()
    async def obter_marca_viatura(id_marca: int) -> dict[str, Any]:
        """Detalhe de uma marca de viatura (`GET /workshop/brands/{id}`). Para
        todas, usa `listar_marcas_viatura`.

        Args:
            id_marca: ID da marca (campo "id" de `listar_marcas_viatura` ou
                "brand_id" de um modelo).

        Returns:
            {"id", "name", "created_at", "updated_at"}.

        Erros:
            404 se não existir marca com esse ID.
        """
        return await _obter_tabela_viatura(
            "/workshop/brands", id_marca, "nenhuma marca de viatura", "listar_marcas_viatura"
        )

    @mcp.tool()
    async def obter_modelo_viatura(id_modelo: int) -> dict[str, Any]:
        """Detalhe de um modelo de viatura, com a marca a que pertence (`GET
        /workshop/models/{id}`). Para os modelos de uma marca, usa
        `listar_modelos_viatura`.

        Args:
            id_modelo: ID do modelo (campo "id" de `listar_modelos_viatura` ou
                "model_id" de uma versão).

        Returns:
            {"id", "name", "brand_id", "active", "created_at", "updated_at"}.

        Erros:
            404 se não existir modelo com esse ID.
        """
        return await _obter_tabela_viatura(
            "/workshop/models", id_modelo, "nenhum modelo de viatura", "listar_modelos_viatura"
        )

    @mcp.tool()
    async def obter_versao_viatura(id_versao: int) -> dict[str, Any]:
        """Detalhe de uma versão/motorização de viatura (`GET
        /workshop/versions/{id}`). Para as versões de um modelo, usa
        `listar_versoes_viatura`.

        Args:
            id_versao: ID da versão (campo "id" de `listar_versoes_viatura`).

        Returns:
            {"id", "name", "model_id", "active", "created_at", "updated_at"}.

        Erros:
            404 se não existir versão com esse ID.
        """
        return await _obter_tabela_viatura(
            "/workshop/versions", id_versao, "nenhuma versão de viatura", "listar_versoes_viatura"
        )

    @mcp.tool()
    async def obter_combustivel(id_combustivel: int) -> dict[str, Any]:
        """Detalhe de um tipo de combustível (`GET /workshop/fuels/{id}`).
        Traduz o "fuel_id" de uma viatura. Para todos, usa
        `listar_combustiveis`.

        Args:
            id_combustivel: ID do combustível (campo "id" de
                `listar_combustiveis` ou "fuel_id" de uma viatura).

        Returns:
            {"id", "name", "created_at", "updated_at"}.

        Erros:
            404 se não existir combustível com esse ID.
        """
        return await _obter_tabela_viatura(
            "/workshop/fuels", id_combustivel, "nenhum combustível", "listar_combustiveis"
        )

    @mcp.tool()
    async def atualizar_marca_viatura(
        id_marca: int,
        nome: str | None = None,
        ativa: bool | None = None,
        componente: bool | None = None,
    ) -> dict[str, Any]:
        """Altera uma marca de viatura: nome, ativa ou marca de componentes
        (`PATCH /workshop/brands/{id}`). Só os campos indicados mudam. A
        marca é partilhada por todas as viaturas e modelos dela: para deixar
        de a usar, desativa-a em vez de a renomear.

        Args:
            id_marca: ID da marca (campo "id" de `listar_marcas_viatura`).
            nome: novo nome; omite para manter.
            ativa: True ativa, False desativa; omite para manter.
            componente: True se a marca é de componentes (não de viaturas);
                omite para manter.

        Returns:
            A marca atualizada.

        Erros:
            `ValueError` se não indicares nenhum campo. 404 se não existir
            marca com esse ID.
        """
        dados = _sem_nulos(name=nome, is_active=ativa, is_component=componente)
        if not dados:
            raise ValueError("Indica pelo menos um campo a alterar: nome, ativa ou componente.")
        try:
            response = await client.patch(f"/workshop/brands/{id_marca}", json=dados)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe nenhuma marca de viatura com o ID {id_marca}."
            ) from exc
        marca = (response or {}).get("data")
        return marca if isinstance(marca, dict) else {"resposta_api": marca}

    @mcp.tool()
    async def criar_marca_viatura(
        nome: str,
        ativa: bool | None = None,
        componente: bool | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria uma marca de viatura (`POST /workshop/brands`). A API não
        tem forma de apagar marcas: por omissão (`confirm=False`) só simula
        e diz se já existe uma marca com esse nome; mostra-o ao utilizador
        e só depois repete com `confirm=True`.

        Em algumas versões da API a criação de marcas falha com erro 500;
        nesse caso a marca tem de ser criada na aplicação Officegest. Para
        alterar uma marca existente, usa `atualizar_marca_viatura`.

        Args:
            nome: nome da marca (ex. "VW").
            ativa: se a marca fica ativa; omissão da API.
            componente: True se é uma marca de componentes (não de viaturas).
            confirm: `False` (omissão) só simula; `True` cria a marca.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "ja_existe" (marca
            com o mesmo nome, ou `None`). Com `confirm=True`: a marca criada,
            com "id".

        Erros:
            422 se faltar o nome. 500 se a versão da API não suportar a
            criação.
        """
        dados = _sem_nulos(name=nome, is_active=ativa, is_component=componente)
        if not confirm:
            marcas = (await client.get("/workshop/brands")).get("data", [])
            ja_existe = next(
                (
                    m for m in marcas
                    if isinstance(m, dict)
                    and str(m.get("name", "")).strip().casefold() == nome.strip().casefold()
                ),
                None,
            )
            return simular_escrita(
                f"criar a marca de viatura '{nome}'", "POST", "/workshop/brands", dados,
                ja_existe=ja_existe,
            )
        try:
            response = await client.post("/workshop/brands", json=dados)
        except OfficegestAPIError as exc:
            if exc.status_code != 500:
                raise
            raise OfficegestAPIError(
                status_code=500,
                message=(
                    "A API devolveu 500 ao criar a marca de viatura: esta versão da API "
                    "não consegue criar marcas. Cria-a na aplicação Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        return (response or {}).get("data", {})

    @mcp.tool()
    async def listar_geracoes_viatura(
        id_modelo: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Gerações de viatura configuradas (ex. o período de produção de um
        modelo), opcionalmente de um só modelo (`GET
        /workshop/vehicle-generations/search`). Vem vazia se a empresa não
        tiver gerações configuradas. Para modelos e versões, usa
        `listar_modelos_viatura` e `listar_versoes_viatura`.

        Args:
            id_modelo: ID do modelo (campo "id" de `listar_modelos_viatura`);
                omite para todas.
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "geracoes": lista de gerações, tal como a API as devolve;
            "pagina", "por_pagina", "tem_mais".
        """
        params = _sem_nulos(limit=limit, page=page)
        if id_modelo is not None:
            params["filter[model_id][eq]"] = id_modelo
        response = await client.get("/workshop/vehicle-generations/search", params=params)
        return {"geracoes": response.get("data", []), **_paginacao(response.get("meta", {}))}

    @mcp.tool()
    async def atualizar_definicoes_agenda_oficina(
        tipo: Literal["default", "user", "department"],
        campos: dict[str, Literal["none", "card", "popover", "both"]],
        id_relacao: int | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Altera um perfil de visualização da agenda de oficina — que campos
        aparecem em cada marcação — e torna-o o perfil ativo do utilizador
        autenticado (`PATCH /workshop/agenda-settings`). O perfil "default"
        vale para todos os utilizadores sem perfil próprio, por isso por
        omissão (`confirm=False`) só simula e mostra o perfil atual e o que
        ficaria; só depois repete com `confirm=True`. Os campos não
        indicados mantêm o valor atual do perfil. Para ler os perfis, usa
        `obter_definicoes_agenda_oficina`.

        Args:
            tipo: perfil a alterar: "default" (o da empresa), "user"
                (pessoal) ou "department" (de um departamento).
            campos: campos a mudar e onde aparecem: "none" (não aparece),
                "card" (no cartão), "popover" (no detalhe) ou "both". Campos:
                "confirmation_status", "subject", "reception_date",
                "delivery_date", "technician", "license_plate",
                "vehicle_details", "service_order", "interventions",
                "entities", "process_code", "awaiting_parts".
            id_relacao: com "user", o ID do colaborador; com "department",
                o ID do departamento (de
                `listar_tabela_apoio(tabela="departamentos")`); omite com
                "default".
            confirm: `False` (omissão) só simula; `True` grava o perfil.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" (com o "config"
            completo a gravar) e "perfil_atual" (ou `None` se ainda não
            existir). Com `confirm=True`: a resposta da API.

        Erros:
            `ValueError` se `campos` vier vazio. 422 se faltar o tipo.
        """
        if not campos:
            raise ValueError("Indica pelo menos um campo em 'campos'.")
        atuais = (await client.get("/workshop/agenda-settings")).get("data", {})
        perfil_atual = next(
            (
                p for p in (atuais.get("settings") or [])
                if isinstance(p, dict)
                and p.get("type") == tipo
                and (tipo == "default" or p.get("relation_id") == id_relacao)
            ),
            None,
        )
        config = {**((perfil_atual or {}).get("config") or {}), **campos}
        dados: dict[str, Any] = {"type": tipo, "config": config}
        if id_relacao is not None:
            dados["relation_id"] = id_relacao
        if not confirm:
            return simular_escrita(
                f"gravar o perfil '{tipo}' da agenda de oficina e torná-lo o ativo do "
                "utilizador autenticado",
                "PATCH", "/workshop/agenda-settings", dados,
                perfil_atual=perfil_atual,
            )
        response = await client.patch("/workshop/agenda-settings", json=dados)
        return {"resultado": (response or {}).get("data"), "pedido": dados}

    @mcp.tool()
    async def atualizar_nota_ordem_servico(
        numero: int | str,
        id_nota: int,
        conteudo: str,
    ) -> dict[str, Any]:
        """Substitui o texto de uma nota interna de uma Ordem de Serviço (OS)
        (`PATCH /workshop/service-orders/{numero}/notes/{id}`). Só o autor da
        nota a pode alterar; o assunto não muda. Para acrescentar uma nota,
        usa `criar_nota_ordem_servico`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            id_nota: ID da nota (campo "id" de `listar_notas_ordem_servico`).
            conteudo: novo texto completo da nota.

        Returns:
            A nota atualizada: {"id", "number", "subject", "content"}.

        Erros:
            404 se a OS ou a nota não existirem. 403 se o utilizador
            autenticado não for o autor. 422 se `conteudo` vier vazio.
        """
        numero = await resolver_numero_os(client, numero)
        try:
            response = await client.patch(
                f"/workshop/service-orders/{numero}/notes/{id_nota}", json={"content": conteudo}
            )
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe nenhuma nota {id_nota} na Ordem de Serviço {numero}."
            ) from exc
        return (response or {}).get("data", {})

    @mcp.tool()
    async def criar_processo(
        matricula: str,
        id_cliente: int | None = None,
        quilometros: int | None = None,
        observacoes: str | None = None,
        data_rececao: str | None = None,
        data_entrega_prevista: str | None = None,
        id_armazem: int | None = None,
        intervencoes: list[int] | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria um processo de oficina para uma viatura, com cliente e
        intervenções opcionais (`POST /workshop/processes`). A API não tem
        forma de apagar processos: por omissão (`confirm=False`) só simula e
        mostra a viatura e o proprietário; mostra-o ao utilizador e só
        depois repete com `confirm=True`. Processos não são Ordens de
        Serviço: para abrir uma OS, usa `criar_ordem_servico`.

        Em algumas versões da API a criação de processos falha com erro
        500; nesse caso o processo tem de ser criado na aplicação.

        Args:
            matricula: matrícula da viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            id_cliente: ID interno do cliente (campo "id" de
                `procurar_clientes`).
            quilometros: quilómetros atuais da viatura.
            observacoes: observações gerais.
            data_rececao: data/hora de receção, "AAAA-MM-DD HH:MM:SS".
            data_entrega_prevista: data/hora de entrega prevista,
                "AAAA-MM-DD HH:MM:SS".
            id_armazem: ID do armazém/oficina (campo "id" de
                `listar_armazens`).
            intervencoes: IDs de tipos de intervenção a associar (campo "id"
                de `listar_intervencoes`).
            extra: outros campos com os nomes da API (ex. "signature" em
                Base64, "signature_holder").
            confirm: `False` (omissão) só simula; `True` cria o processo.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "viatura_existe" e
            "proprietario" ({"id", "name"}, quando existe). Com
            `confirm=True`: o processo criado.

        Erros:
            422 se faltar a matrícula. 500 se a versão da API não suportar a
            criação.
        """
        dados = _sem_nulos(
            plate=matricula,
            customer_id=id_cliente,
            km_counter=quilometros,
            observations=observacoes,
            reception_date=data_rececao,
            expected_delivery_date=data_entrega_prevista,
            warehouse_id=None if id_armazem is None else str(id_armazem),
        )
        if intervencoes:
            dados["interventions"] = [{"id": i} for i in intervencoes]
        mesclar_extra(dados, extra)

        if not confirm:
            try:
                viatura = (await client.get(f"/workshop/vehicles/{matricula}")).get("data", {})
            except OfficegestNotFoundError:
                viatura = None
            return simular_escrita(
                f"criar um processo de oficina para a viatura {matricula}",
                "POST", "/workshop/processes", dados,
                viatura_existe=viatura is not None,
                proprietario=(
                    {"id": viatura.get("owner_customer_id"), "name": viatura.get("owner_name")}
                    if isinstance(viatura, dict) else None
                ),
            )
        try:
            response = await client.post("/workshop/processes", json=dados)
        except OfficegestAPIError as exc:
            if exc.status_code != 500:
                raise
            raise OfficegestAPIError(
                status_code=500,
                message=(
                    "A API devolveu 500 ao criar o processo: esta versão da API não "
                    "consegue criar processos de oficina. Cria-o na aplicação Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        return (response or {}).get("data", {})

    @mcp.tool()
    async def criar_leitura_matricula_camara(
        matricula: str,
        confianca: float,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista uma leitura de matrícula feita por uma câmara na entrada da
        oficina (`POST /workshop/camera-plates`), como faria a integração da
        câmara. Se a matrícula já tiver leitura, só atualiza a confiança
        quando a nova for maior. Por omissão (`confirm=False`) só simula. Para
        ver as leituras, usa `listar_leituras_matricula_camara`.

        Args:
            matricula: matrícula lida (mínimo 4 caracteres); aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            confianca: confiança do reconhecimento, de 40 a 100.
            confirm: `False` (omissão) só simula; `True` regista a leitura.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`: a
            leitura registada.

        Erros:
            `ValueError` se a matrícula tiver menos de 4 caracteres ou a
            confiança for inferior a 40.
        """
        if len(matricula.strip()) < 4:
            raise ValueError("matricula tem de ter pelo menos 4 caracteres.")
        if confianca < 40:
            raise ValueError("confianca tem de ser pelo menos 40.")
        dados = {"plate": matricula, "confidence": confianca}
        if not confirm:
            return simular_escrita(
                f"registar a leitura de câmara da matrícula {matricula}",
                "POST", "/workshop/camera-plates", dados,
            )
        response = await client.post("/workshop/camera-plates", json=dados)
        return (response or {}).get("data", {})

    @mcp.tool()
    async def atualizar_processo_brightmotive(
        id_processo: int,
        id_ordem_trabalho: str,
        pecas: list[dict[str, Any]] | None = None,
        intervencoes: list[dict[str, Any]] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Sincroniza num processo de oficina as peças e intervenções de uma
        ordem de trabalho da integração Brightmotive: insere, atualiza e
        apaga linhas para ficarem iguais às enviadas (`POST
        /workshop/processes/{id}/brightmotive`). Só faz sentido com a
        integração Brightmotive ativa. Uma lista vazia apaga todas as linhas
        desse tipo da ordem de trabalho; por omissão (`confirm=False`) só
        simula e mostra o processo; só depois repete com `confirm=True`.

        Args:
            id_processo: ID do processo (campo "id" de `listar_processos`).
            id_ordem_trabalho: ID da ordem de trabalho na Brightmotive.
            pecas: lista completa das peças, cada uma com campos da API como
                "codartigo", "brightmotive_line_id", "qty", "price",
                "description", "codiva"; omite para não enviar; `[]` apaga
                todas.
            intervencoes: lista completa das intervenções, cada uma com
                "brightmotive_line_id", "description", "qty", "hours",
                "minutes", "price", "id_iva"; omite para não enviar; `[]`
                apaga todas.
            confirm: `False` (omissão) só simula; `True` sincroniza.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "processo". Com
            `confirm=True`: a resposta da API (formato não garantido).

        Erros:
            404 se o processo não existir. 422 se faltar a ordem de trabalho.
        """
        endpoint = f"/workshop/processes/{id_processo}/brightmotive"
        dados: dict[str, Any] = {"workorder_id": id_ordem_trabalho}
        if pecas is not None:
            dados["parts"] = pecas
        if intervencoes is not None:
            dados["interventions"] = intervencoes
        if not confirm:
            processo = await obter_ou_404(
                client,
                f"/workshop/processes/{id_processo}",
                f"Não existe nenhum processo de oficina com o ID {id_processo}.",
            )
            return simular_escrita(
                f"sincronizar a ordem de trabalho Brightmotive '{id_ordem_trabalho}' no "
                f"processo {id_processo}",
                "POST", endpoint, dados, processo=processo,
            )
        response = await client.post(endpoint, json=dados)
        return {"resultado": (response or {}).get("data")}
