"""Tools MCP para o CRM (`crm`): marcações, tarefas, oportunidades,
campanhas e as tabelas de categorias e tipos.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ..errors import OfficegestAPIError, OfficegestNotFoundError
from ._shared import (
    executar_eliminacao,
    mesclar_extra,
    nao_encontrado,
    registar_tools_eliminacao,
    validar_data_iso,
    validar_hora_hhmm,
)


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_marcacoes(
        inicio: str | None = None,
        fim: str | None = None,
        pesquisa: str | None = None,
        id_colaborador: int | None = None,
        id_departamento: int | None = None,
        so_com_oportunidade: bool = False,
        reagendada_de: int | None = None,
    ) -> dict[str, Any]:
        """Lista as marcações da agenda CRM (agenda geral) num intervalo de
        datas ou por pesquisa de texto (`GET /crm/appointments`).

        Para as próximas marcações sem indicar intervalo, usa
        `listar_proximas_marcacoes`; para marcações de oficina (viatura/
        OS), `listar_marcacoes_oficina`. Exige `inicio`+`fim` ou
        `pesquisa`. Sem pesquisa, não pagina nem aceita limite: devolve
        tudo o que cair no intervalo (podem ser centenas), por isso usa
        intervalos curtos. Com pesquisa, devolve as mais relevantes até um
        máximo ("pesquisa_truncada" diz se ficaram de fora).

        Args:
            inicio: data de início do intervalo, "AAAA-MM-DD";
                obrigatória com `fim` se não usares `pesquisa`.
            fim: data de fim do intervalo, "AAAA-MM-DD"; obrigatória com
                `inicio` se não usares `pesquisa`.
            pesquisa: texto a procurar no assunto e no nome do cliente
                (mínimo 2 caracteres); dispensa `inicio`/`fim`, ou
                combina-se com eles.
            id_colaborador: só as marcações deste colaborador (ID de
                `procurar_colaboradores`).
            id_departamento: só as dos colaboradores deste departamento
                (ver `listar_tabela_apoio(tabela="departamentos")`).
            so_com_oportunidade: True só as ligadas a uma oportunidade de
                negócio.
            reagendada_de: só as reagendadas a partir da marcação com
                este ID.

        Returns:
            "marcacoes": lista de {"id" (usa em `obter_marcacao`/
            `atualizar_marcacao`), "title", "start", "end", "confirmed",
            "completed", "no_show", "rescheduled_from", "employee_id",
            "entities"}; "pesquisa_truncada" (só com pesquisa).

        Erros:
            422 se não indicares `inicio`+`fim` nem `pesquisa`.
        """
        params: dict[str, Any] = {}
        if inicio is not None:
            params["start"] = inicio
        if fim is not None:
            params["end"] = fim
        if pesquisa is not None:
            params["search"] = pesquisa
        if id_colaborador is not None:
            params["employee_id"] = id_colaborador
        if id_departamento is not None:
            params["department_id"] = id_departamento
        if so_com_oportunidade:
            params["has_business_opportunity"] = 1
        if reagendada_de is not None:
            params["rescheduled_from"] = reagendada_de

        response = await client.get("/crm/appointments", params=params)
        meta = response.get("meta") or {}
        return {
            "marcacoes": response.get("data", []),
            "pesquisa_truncada": meta.get("truncated"),
        }

    @mcp.tool()
    async def obter_marcacao(id_marcacao: int) -> dict[str, Any]:
        """Devolve uma marcação da agenda CRM pelo ID (`GET
        /crm/appointments/{id}`). Para procurar marcações por data ou
        texto, usa `listar_marcacoes`.

        Para um ID inexistente a API responde 200 com lista vazia em vez
        de 404; esta tool converte isso num erro "não existe".

        Args:
            id_marcacao: ID da marcação ("id" de `listar_marcacoes` ou
                `listar_proximas_marcacoes`).

        Returns:
            A marcação: "id", "title", "start", "end", "confirmed",
            "completed", "no_show", "employee_id", "priority",
            "location", "entities".

        Erros:
            Erro "não existe" se não houver marcação com esse ID.
        """
        response = await client.get(f"/crm/appointments/{id_marcacao}")
        data = response.get("data")
        if not data or isinstance(data, list):
            raise ValueError(
                f"Não existe nenhuma marcação com o ID {id_marcacao} no Officegest."
            )
        return data

    @mcp.tool()
    async def criar_marcacao(
        assunto: str,
        data_inicio: str,
        hora_inicio: str,
        data_fim: str,
        hora_fim: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria uma marcação/evento na agenda CRM geral (`POST
        /crm/appointments`). Para marcações de oficina ligadas a uma
        viatura, usa `criar_marcacao_oficina`.

        A eliminação de marcações CRM (`eliminar_marcacao`) pode não estar
        disponível na versão da API da empresa, e `eliminar_marcacao_oficina`
        não funciona sobre elas: confirma os dados antes de criar; depois
        altera-as com `atualizar_marcacao`. Os 5 argumentos posicionais são os únicos
        obrigatórios. Datas e horas são validadas localmente, porque a
        API grava valores inválidos como "0000-00-00 00:00:00" sem erro.
        O assunto volta na resposta como "title" e as datas/horas como
        "start"/"end".

        Args:
            assunto: assunto/título da marcação (volta como "title").
            data_inicio: data de início, "AAAA-MM-DD".
            hora_inicio: hora de início, "HH:MM" (ex. "09:30").
            data_fim: data de fim, "AAAA-MM-DD".
            hora_fim: hora de fim, "HH:MM".
            extra: campos opcionais com nomes da API, ex. "employee_id"
                (ID de `procurar_colaboradores`), "location", "priority".
                "date_reception"/"date_expected_delivery" ("AAAA-MM-DD")
                exigem "hour_reception"/"hour_expected_delivery" (só a hora,
                ex. "09").

        Returns:
            A marcação criada, com "id" e os campos de `obter_marcacao`.

        Erros:
            Erro local, sem chamar a API, se uma data não for real ou uma
            hora não for "HH:MM" válida.
        """
        validar_data_iso(data_inicio, "data_inicio")
        validar_data_iso(data_fim, "data_fim")
        validar_hora_hhmm(hora_inicio, "hora_inicio")
        validar_hora_hhmm(hora_fim, "hora_fim")

        dados: dict[str, Any] = {
            "subject": assunto,
            "start_date": data_inicio,
            "start_time": hora_inicio,
            "end_date": data_fim,
            "end_time": hora_fim,
        }
        mesclar_extra(dados, extra)

        response = await client.post("/crm/appointments", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_marcacao(
        id_marcacao: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera uma marcação existente da agenda CRM (`PUT
        /crm/appointments/{id}`) e devolve o registo completo já
        atualizado (não é preciso ler a seguir).

        As datas e horas em `extra` não são validadas localmente: usa "AAAA-MM-DD" e
        "HH:MM" válidos, porque a API grava valores inválidos como zeros
        sem erro.

        Args:
            id_marcacao: ID da marcação ("id" de `listar_marcacoes` ou
                `listar_proximas_marcacoes`).
            extra: campos a alterar, com os nomes de escrita da API:
                "subject", "start_date", "start_time", "end_date",
                "end_time", "location", ...; "date_reception" exige
                "hour_reception" (só a hora, ex. "09").

        Returns:
            A marcação com o estado atualizado.

        Erros:
            404 se não existir marcação com esse ID.
        """
        response = await client.put(f"/crm/appointments/{id_marcacao}", json=extra)
        return response.get("data", {})

    @mcp.tool()
    async def listar_categorias_marcacao() -> dict[str, Any]:
        """Lista as categorias de marcação da agenda CRM (ex. "Aniversário",
        "Trabalho", "Chamada Telefónica") (`GET
        /crm/support/appointment-categories`).

        Returns:
            Objeto com "categorias": lista de {"id", "name", "color"}.
        """
        response = await client.get("/crm/support/appointment-categories")
        return {"categorias": response.get("data", [])}

    @mcp.tool()
    async def criar_categoria_marcacao(
        id_categoria: str,
        nome: str,
        cor: str | None = None,
    ) -> dict[str, Any]:
        """Cria uma categoria de marcação da agenda CRM (`POST
        /crm/support/appointment-categories`). Para renomear ou mudar a
        cor de uma existente, usa `atualizar_categoria_marcacao`.

        Args:
            id_categoria: código curto da nova categoria, escolhido por
                ti (ex. "MCP"); não é automático. Há um limite de tamanho
                não documentado (100 caracteres é rejeitado com 422
                genérico): usa poucos caracteres.
            nome: nome da categoria.
            cor: cor opcional, "#AARRGGBB" (ex. "#00FF0000") ou um nome
                como "clWhite"/"clAqua"; ambos os formatos existem nas
                categorias atuais.

        Returns:
            A categoria criada, com os campos de
            `listar_categorias_marcacao`.

        Erros:
            422 se faltar um campo, o código for longo demais ou já
            existir uma categoria com esse código.
        """
        dados: dict[str, Any] = {"id": id_categoria, "name": nome}
        if cor is not None:
            dados["color"] = cor

        response = await client.post("/crm/support/appointment-categories", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_categoria_marcacao(
        id_categoria: str,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera parcialmente uma categoria de marcação da agenda CRM
        (`PATCH /crm/support/appointment-categories/{id}`). Só os campos
        indicados mudam.

        Para um código inexistente a API responde 200 com lista vazia em
        vez de 404; esta tool converte isso num erro "não existe".

        Args:
            id_categoria: código da categoria ("id" de
                `listar_categorias_marcacao`).
            extra: campos a alterar, com nomes da API: "name", "color"
                (só "#RRGGBB", ex. "#FF0000"; os formatos "#AARRGGBB" e
                "clWhite" das categorias existentes são recusados aqui).

        Returns:
            A categoria com o estado atualizado.

        Erros:
            Erro "não existe" se não houver categoria com esse código.
        """
        response = await client.patch(
            f"/crm/support/appointment-categories/{id_categoria}", json=extra
        )
        dados = response.get("data")
        if not isinstance(dados, dict):
            raise ValueError(
                f"Não existe nenhuma categoria de marcação com o código "
                f"'{id_categoria}' no Officegest (ver listar_categorias_marcacao)."
            )
        return dados

    @mcp.tool()
    async def listar_tipos_tarefa() -> dict[str, Any]:
        """Lista os tipos de tarefa do CRM (ex. "Reunião", "Email",
        "Chamada Telefónica") com o ícone de cada (`GET
        /crm/support/task-types`). Traduz o `task_type_id` de
        `relatorio_tarefas` e mostra os ícones aceites em
        `criar_tipo_tarefa`.

        Returns:
            Objeto com "tipos": lista de {"id", "name", "icon", "color",
            "active"}.
        """
        response = await client.get("/crm/support/task-types")
        return {"tipos": response.get("data", [])}

    @mcp.tool()
    async def criar_tipo_tarefa(
        id_tipo: str,
        nome: str,
        icone: str,
        ativo: bool = True,
        cor: str | None = None,
    ) -> dict[str, Any]:
        """Cria um tipo de tarefa do CRM (`POST /crm/support/task-types`).
        Para alterar ou desativar um existente, usa
        `atualizar_tipo_tarefa`.

        O ícone tem de ser um dos valores aceites pelo servidor, e não
        há lista oficial: reutiliza um ícone visto em
        `listar_tipos_tarefa`. Valores livres, mesmo Font Awesome
        plausíveis como "fa fa-flag", são rejeitados.

        Args:
            id_tipo: código curto do novo tipo, escolhido por ti; não é
                automático.
            nome: nome do tipo de tarefa.
            icone: classe de ícone já usada em `listar_tipos_tarefa`, ex.
                "fa fa-users", "fa fa-envelope-o", "fa fa-phone", "fa
                fa-tasks".
            ativo: se o tipo fica ativo; omissão True.
            cor: cor opcional: "dark", "red", "green", "pink", "orange",
                "blue", "purple" ou "brown".

        Returns:
            O tipo criado, com os campos de `listar_tipos_tarefa`.

        Erros:
            422 se faltar um campo, o ícone não for aceite ("O icon
            selecionado é inválido") ou a cor não for uma das da lista.
        """
        dados: dict[str, Any] = {
            "id": id_tipo,
            "name": nome,
            "icon": icone,
            "active": ativo,
        }
        if cor is not None:
            dados["color"] = cor

        response = await client.post("/crm/support/task-types", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_tipo_tarefa(
        id_tipo: str,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera parcialmente um tipo de tarefa do CRM, incluindo
        desativá-lo com {"active": false} (`PATCH
        /crm/support/task-types/{id}`). Desativar é a alternativa segura
        a `eliminar_tipo_tarefa`.

        Para um código inexistente a API responde 200 com lista vazia em
        vez de 404; esta tool converte isso num erro "não existe".

        Args:
            id_tipo: código do tipo ("id" de `listar_tipos_tarefa`).
            extra: campos a alterar, com nomes da API: "name", "icon",
                "active", "color" (cores de `criar_tipo_tarefa`). Sem
                "name", a tool repete o nome atual, que a API exige.

        Returns:
            O tipo de tarefa com o estado atualizado.

        Erros:
            Erro "não existe" se não houver tipo com esse código.
        """
        dados = dict(extra)
        if "name" not in dados:
            try:
                atual = (await client.get(f"/crm/support/task-types/{id_tipo}")).get("data")
            except OfficegestNotFoundError:
                atual = None
            if not isinstance(atual, dict):
                raise ValueError(
                    f"Não existe nenhum tipo de tarefa com o código '{id_tipo}' no "
                    "Officegest (ver listar_tipos_tarefa)."
                )
            dados["name"] = atual.get("name")
        response = await client.patch(f"/crm/support/task-types/{id_tipo}", json=dados)
        dados = response.get("data")
        if not isinstance(dados, dict):
            raise ValueError(
                f"Não existe nenhum tipo de tarefa com o código '{id_tipo}' no "
                "Officegest (ver listar_tipos_tarefa)."
            )
        return dados

    @mcp.tool()
    async def obter_parametros_crm() -> dict[str, Any]:
        """Devolve a configuração da agenda/CRM do tenant: horário
        comercial, notificações, regras de marcação (`GET
        /crm/parameters`). Só leitura.

        Para os parâmetros de outros módulos (ou de todos, agrupados por
        tópico), usa `obter_parametros`.

        Returns:
            Objeto de configuração tal como devolvido pela API (secções
            "agenda", "notifications", "appointments", entre outras).
        """
        response = await client.get("/crm/parameters")
        return response.get("data", {})

    @mcp.tool()
    async def listar_proximas_marcacoes(
        inicio: str | None = None,
        fim: str | None = None,
        id_colaborador: int | None = None,
        concluidas: bool | None = None,
        por_data: bool = False,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Lista as próximas marcações CRM ainda não concluídas a partir de
        uma data (omissão: hoje), por ID descendente ou por data de início
        (`GET /crm/appointments/upcoming`).

        Ao contrário de `listar_marcacoes`, não exige intervalo de datas.
        Para marcações de oficina (viatura/OS), usa
        `listar_proximas_marcacoes_oficina`. Só devolve as do colaborador
        autenticado, salvo com o privilégio `crm:marcacoes:view:all`.

        Args:
            inicio: data a partir da qual listar, "AAAA-MM-DD";
                omissão: hoje.
            fim: último dia de início a incluir, "AAAA-MM-DD"; omissão:
                sem limite.
            id_colaborador: marcações deste colaborador (ID de
                `procurar_colaboradores`); exige o privilégio
                `crm:marcacoes:view:all`.
            concluidas: filtra pelo estado de conclusão (True
                concluídas, False por concluir).
            por_data: True ordena por data de início ascendente (as mais
                próximas primeiro) antes de aplicar `limit`; omissão: por
                ID descendente (as criadas mais recentemente).
            limit: máximo de resultados (omissão 15, máximo 200).

        Returns:
            "total" (marcações que cumprem os filtros, antes do limite) e
            "marcacoes": lista de {"id", "title", "start",
            "end", "confirmed", "completed", "no_show",
            "rescheduled_from", "employee_id", "priority", "location",
            "event_type", "vehicle_ref", "category", "entities"}.
        """
        params: dict[str, Any] = {}
        if inicio is not None:
            params["start"] = inicio
        if fim is not None:
            params["end"] = fim
        if id_colaborador is not None:
            params["employee_id"] = id_colaborador
        if concluidas is not None:
            params["is_done"] = int(concluidas)
        if por_data:
            params["sort"] = "start"
        if limit is not None:
            params["limit"] = limit
        response = await client.get("/crm/appointments/upcoming", params=params)
        return {
            "total": (response.get("meta") or {}).get("total"),
            "marcacoes": response.get("data", []),
        }

    @mcp.tool()
    async def relatorio_oportunidades_negocio(
        dimensao: Literal["business_area", "seller", "phase", "origin", "customer", "prospect"],
        colaboradores: list[int] | None = None,
    ) -> dict[str, Any]:
        """Devolve todas as oportunidades de negócio abertas, agrupadas por
        uma dimensão, com contagem, valor estimado e a lista de cada
        grupo (`GET /crm/reports/business-opportunities`). Sem janela de
        datas.

        Para só as oportunidades com prazo de fase ultrapassado, usa
        `relatorio_oportunidades_expiradas`. Os grupos são chaveados pelo
        rótulo: registos com a mesma designação juntam-se, e um rótulo em
        falta vem como `label: null`. Sem o privilégio
        `crm:oportunidadesnegocios:view:all`, a API ignora
        `colaboradores` sem erro e devolve só as do próprio utilizador.

        Args:
            dimensao: critério de agrupamento: "business_area", "seller",
                "phase", "origin", "customer" ou "prospect".
            colaboradores: IDs de colaborador (de
                `procurar_colaboradores`) a incluir; só tem efeito com o
                privilégio `crm:oportunidadesnegocios:view:all`.

        Returns:
            {"dimension", "groups": [{"label", "count",
            "total_estimated_value", "opportunities": [{"code",
            "designation", "estimated_value", "phase_deadline",
            "entity_name", "employee_name", ...}]}]}.
        """
        params: dict[str, Any] = {"dimension": dimensao}
        if colaboradores is not None:
            params["employees[]"] = colaboradores
        response = await client.get("/crm/reports/business-opportunities", params=params)
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_oportunidades_expiradas() -> dict[str, Any]:
        """Lista as oportunidades de negócio abertas do utilizador
        autenticado cuja fase atual já ultrapassou o prazo (`GET
        /crm/reports/expiring-opportunities`). Sempre restrito ao próprio
        utilizador; para outro colaborador usa
        `relatorio_plano_atividades`.

        Returns:
            Objeto com "oportunidades": lista simples, sem agrupamento.
        """
        response = await client.get("/crm/reports/expiring-opportunities")
        return {"oportunidades": response.get("data", [])}

    @mcp.tool()
    async def relatorio_plano_atividades(
        id_colaborador: int | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Devolve o plano de atividades pendentes numa só lista por data
        (`GET /crm/reports/activity-plan`): assistências em aberto (só
        com o módulo CONTRATOS), oportunidades com prazo de fase
        ultrapassado e marcações por concluir cuja data de fim já passou.

        Ao contrário de `relatorio_oportunidades_expiradas`, não é
        restrito ao utilizador autenticado: filtra com `id_colaborador`.

        Args:
            id_colaborador: só as atividades deste colaborador (ID de
                `procurar_colaboradores`); omissão: todos.
            limit: máximo de resultados.

        Returns:
            Objeto com "atividades": lista de {"type" (ex.
            "appointment"), "code", "designation", "due_date",
            "entity_code", "entity_name", "entity_type",
            "employee_code", "employee_name", "status", "can_view"}.
        """
        params: dict[str, Any] = {}
        if id_colaborador is not None:
            params["employee_id"] = id_colaborador
        if limit is not None:
            params["limit"] = limit
        response = await client.get("/crm/reports/activity-plan", params=params)
        return {"atividades": response.get("data", [])}

    @mcp.tool()
    async def relatorio_tarefas(limit: int | None = None) -> dict[str, Any]:
        """Lista as tarefas CRM do utilizador autenticado, separadas em
        pendentes e concluídas (`GET /crm/reports/tasks`).

        Não há forma de ver as tarefas de outro colaborador. Só vem o
        código do tipo de tarefa: traduz com `listar_tipos_tarefa`.

        Args:
            limit: máximo de tarefas em cada grupo (pendentes e
                concluídas, separadamente); omissão: 10.

        Returns:
            {"pending": [...], "done": [...]} — cada tarefa com
            `expected_at` (prazo), `ended_at`, `task_type_id`,
            `has_report` (só indica se existe relatório, o texto não é
            devolvido).
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        response = await client.get("/crm/reports/tasks", params=params)
        return response.get("data", {})

    def _paginacao(response: dict[str, Any]) -> dict[str, Any]:
        meta = response.get("meta", {})
        return {
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_oportunidades_negocio(
        pesquisa: str | None = None,
        codigo: str | None = None,
        tipo_entidade: Literal["C", "F", "P", "R", "E", "T", "Z"] | None = None,
        id_entidade: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as oportunidades de negócio abertas (não concluídas), por
        designação, com fase, campanha e entidade (`GET
        /crm/business-opportunities`). Serve para encontrar o código de
        uma oportunidade ou as de um cliente. Para totais agrupados por
        fase, vendedor ou origem, usa `relatorio_oportunidades_negocio`;
        para as com prazo de fase ultrapassado,
        `relatorio_oportunidades_expiradas`. Sem o privilégio
        `crm:oportunidadesnegocios:view:all` só vêm as atribuídas ao
        utilizador autenticado.

        Args:
            pesquisa: texto a procurar (parcial) no código ou na designação.
            codigo: código exato da oportunidade (ex. "2601-0001").
            tipo_entidade: tipo da entidade associada: "C" cliente, "F"
                fornecedor, "P" prospect, ou outro tipo de entidade do
                Officegest ("R", "E", "T", "Z").
            id_entidade: ID da entidade associada (ex. "id" de
                `procurar_clientes`); combina com `tipo_entidade`.
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "oportunidades": lista de {"id" (código), "name", "phase",
            "campaign_id" (ver `listar_campanhas_marketing`),
            "entity_type", "entity_id"}; "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if pesquisa is not None:
            params["search"] = pesquisa
        if codigo is not None:
            params["filter[id][eq]"] = codigo
        if tipo_entidade is not None:
            params["filter[entity_type][eq]"] = tipo_entidade
        if id_entidade is not None:
            params["filter[entity_id][eq]"] = id_entidade
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        response = await client.get("/crm/business-opportunities", params=params)
        return {"oportunidades": response.get("data", []), **_paginacao(response)}

    @mcp.tool()
    async def listar_campanhas_marketing(
        pesquisa: str | None = None,
        codigo: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as campanhas de marketing do CRM, por designação (`GET
        /crm/campaigns`). Traduz o "campaign_id" das oportunidades e o
        código de campanha dos clientes. Não são campanhas de preço: para
        essas, usa `listar_campanhas_preco_artigo`. Se a empresa esconder
        as campanhas terminadas, estas só aparecem pedindo o `codigo`.

        Args:
            pesquisa: texto a procurar (parcial) no código ou na designação.
            codigo: código exato da campanha; devolve-a mesmo que já tenha
                terminado.
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "campanhas": lista de {"id" (código), "name"}; "pagina",
            "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if pesquisa is not None:
            params["search"] = pesquisa
        if codigo is not None:
            params["id"] = codigo
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        response = await client.get("/crm/campaigns", params=params)
        return {"campanhas": response.get("data", []), **_paginacao(response)}

    @mcp.tool()
    async def obter_nota_tarefa(id_tarefa: int) -> dict[str, Any]:
        """Devolve a descrição adicional (nota) de uma tarefa CRM do
        utilizador autenticado (`GET /crm/tasks/{id}/note`): o texto que
        `relatorio_tarefas` só assinala com "has_report". Não inclui a
        nota de fecho escrita por `atualizar_tarefa`.

        Args:
            id_tarefa: ID da tarefa ("id" de `relatorio_tarefas`).

        Returns:
            {"id", "note" (texto; vazio se não houver)}.

        Erros:
            404 se a tarefa não existir ou for de outro colaborador.
        """
        try:
            response = await client.get(f"/crm/tasks/{id_tarefa}/note")
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc,
                f"Não existe nenhuma tarefa {id_tarefa} do utilizador autenticado "
                "(ver relatorio_tarefas).",
            ) from exc
        dados = response.get("data", {})
        return {"id": dados.get("id", id_tarefa), "note": dados.get("note")}

    @mcp.tool()
    async def atualizar_tarefa(
        id_tarefa: int,
        concluida: bool | None = None,
        nota: str | None = None,
    ) -> dict[str, Any]:
        """Conclui ou reabre uma tarefa CRM do utilizador autenticado e/ou
        escreve a nota de fecho (`PATCH /crm/tasks/{id}`). Concluir regista
        também a hora de fim ("ended_at" em `relatorio_tarefas`). Aplica-se
        logo. Só funciona com as tarefas do próprio utilizador.

        Args:
            id_tarefa: ID da tarefa ("id" de `relatorio_tarefas`).
            concluida: True conclui; False reabre; omite para não mudar.
            nota: nota de fecho; não altera a descrição devolvida por
                `obter_nota_tarefa`. Omite para não mudar.

        Returns:
            "tarefa": resposta da API (formato não garantido); "pedido":
            o que foi enviado.

        Erros:
            `ValueError` se não indicares `concluida` nem `nota`. 404 se a
            tarefa não existir ou for de outro colaborador.
        """
        dados: dict[str, Any] = {}
        if concluida is not None:
            dados["completed"] = concluida
        if nota is not None:
            dados["note"] = nota
        if not dados:
            raise ValueError("Indica pelo menos um dos campos: concluida ou nota.")
        try:
            response = await client.patch(f"/crm/tasks/{id_tarefa}", json=dados)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc,
                f"Não existe nenhuma tarefa {id_tarefa} do utilizador autenticado "
                "(ver relatorio_tarefas).",
            ) from exc
        return {"tarefa": (response or {}).get("data"), "pedido": dados}

    @mcp.tool()
    async def obter_categoria_marcacao(id_categoria: str) -> dict[str, Any]:
        """Devolve uma categoria de marcação da agenda CRM pelo código (`GET
        /crm/support/appointment-categories/{id}`). Para todas, usa
        `listar_categorias_marcacao`.

        Args:
            id_categoria: código da categoria ("id" de
                `listar_categorias_marcacao`, ex. "BUS").

        Returns:
            {"id", "name", "color"}.

        Erros:
            404 se não existir categoria com esse código.
        """
        try:
            response = await client.get(f"/crm/support/appointment-categories/{id_categoria}")
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc,
                f"Não existe nenhuma categoria de marcação com o código '{id_categoria}' "
                "(ver listar_categorias_marcacao).",
            ) from exc
        return response.get("data", {})

    @mcp.tool()
    async def obter_tipo_tarefa(id_tipo: str) -> dict[str, Any]:
        """Devolve um tipo de tarefa do CRM pelo código (`GET
        /crm/support/task-types/{id}`). Para todos, usa
        `listar_tipos_tarefa`.

        Args:
            id_tipo: código do tipo ("id" de `listar_tipos_tarefa` ou
                "task_type_id" de `relatorio_tarefas`, ex. "Phone").

        Returns:
            {"id", "name", "icon", "color", "active"}.

        Erros:
            404 se não existir tipo com esse código.
        """
        try:
            response = await client.get(f"/crm/support/task-types/{id_tipo}")
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc,
                f"Não existe nenhum tipo de tarefa com o código '{id_tipo}' "
                "(ver listar_tipos_tarefa).",
            ) from exc
        return response.get("data", {})

    async def _eliminar_tabela_crm(
        *, acao: str, rota: str, codigo: str, rotulo: str, confirm: bool
    ) -> dict[str, Any]:
        # A API devolve 200 com a lista restante mesmo para um código
        # inexistente (testado: segundo DELETE ao mesmo código também deu
        # 200) — sem esta verificação, o agente receberia "eliminado"
        # para algo que nunca existiu.
        lista = (await client.get(rota)).get("data", [])
        atual = next((x for x in lista if str(x.get("id")) == codigo), None)
        if atual is None:
            raise ValueError(
                f"Não existe nenhum(a) {rotulo} com o código '{codigo}' no Officegest."
            )
        resultado = await executar_eliminacao(
            client,
            acao=acao,
            endpoint=f"{rota}/{codigo}",
            descricao=f"eliminar {rotulo} '{codigo}'",
            confirm=confirm,
            registo_atual=atual,
        )
        if "resposta_api" in resultado:
            resultado["restantes"] = resultado.pop("resposta_api")
        return resultado

    async def eliminar_categoria_marcacao(
        id_categoria: str, confirm: bool = False
    ) -> dict[str, Any]:
        """**ELIMINA PERMANENTEMENTE** uma categoria de marcação da agenda
        CRM (`DELETE /crm/support/appointment-categories/{id}`). Sem
        `confirm=True` só simula. Exige o privilégio
        `crm:marcacoes:delete`.

        Irreversível, e o efeito nas marcações que já usam a categoria é
        desconhecido. Para só a renomear, usa
        `atualizar_categoria_marcacao`.

        Args:
            id_categoria: código da categoria ("id" de
                `listar_categorias_marcacao`).
            confirm: False (omissão) só simula e mostra a categoria; True
                elimina definitivamente.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido",
            "registo_atual"}. Execução: {"eliminado": True, "restantes":
            lista de categorias que ficaram}.

        Erros:
            `ValueError` se a categoria não existir (a API não devolve
            404 aqui — responde 200 na mesma).
        """
        return await _eliminar_tabela_crm(
            acao="eliminar_categoria_marcacao",
            rota="/crm/support/appointment-categories",
            codigo=id_categoria,
            rotulo="categoria de marcação",
            confirm=confirm,
        )

    async def eliminar_tipo_tarefa(id_tipo: str, confirm: bool = False) -> dict[str, Any]:
        """**ELIMINA PERMANENTEMENTE** um tipo de tarefa do CRM (`DELETE
        /crm/support/task-types/{id}`). Sem `confirm=True` só simula.
        Exige o privilégio `crm:marcacoes:delete`.

        Irreversível. Para deixar de usar um tipo sem o apagar, usa
        `atualizar_tipo_tarefa` com {"active": false}.

        Args:
            id_tipo: código do tipo ("id" de `listar_tipos_tarefa`).
            confirm: False (omissão) só simula e mostra o tipo; True
                elimina definitivamente.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido",
            "registo_atual"}. Execução: {"eliminado": True, "restantes":
            lista de tipos que ficaram}.

        Erros:
            `ValueError` se o tipo não existir (a API não devolve 404
            aqui — responde 200 na mesma).
        """
        return await _eliminar_tabela_crm(
            acao="eliminar_tipo_tarefa",
            rota="/crm/support/task-types",
            codigo=id_tipo,
            rotulo="tipo de tarefa",
            confirm=confirm,
        )

    async def eliminar_marcacao(id_marcacao: int, confirm: bool = False) -> dict[str, Any]:
        """**ELIMINA PERMANENTEMENTE** uma marcação da agenda CRM, com as
        entidades notificadas e os lembretes por ler; cancela os convites
        de calendário e repõe o estado de agendamento da Ordem de Serviço
        associada (`DELETE /crm/appointments/{id}`). Sem `confirm=True` só
        simula e mostra a marcação. Exige o privilégio
        `crm:marcacoes:delete`.

        Algumas versões da API ainda não implementam esta eliminação
        (respondem 501) e a marcação fica intacta; nesse caso a alternativa
        é alterá-la com `atualizar_marcacao` (ex. marcá-la como concluída).

        Args:
            id_marcacao: ID da marcação ("id" de `listar_marcacoes` ou
                `listar_proximas_marcacoes`).
            confirm: False (omissão) só simula; True elimina definitivamente.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido",
            "registo_atual"}. Execução: {"eliminado": True}.

        Erros:
            Erro "não existe" se não houver marcação com esse ID. 409 se
            uma tarefa de armazém ou de ticket ainda a referir. 501 se a
            versão da API não implementar a eliminação.
        """
        endpoint = f"/crm/appointments/{id_marcacao}"
        atual = (await client.get(endpoint)).get("data")
        if not atual or isinstance(atual, list):
            raise ValueError(
                f"Não existe nenhuma marcação com o ID {id_marcacao} no Officegest."
            )
        try:
            return await executar_eliminacao(
                client,
                acao="eliminar_marcacao",
                endpoint=endpoint,
                descricao=f"eliminar a marcação CRM {id_marcacao}",
                confirm=confirm,
                registo_atual=atual,
            )
        except OfficegestAPIError as exc:
            if exc.status_code != 501:
                raise
            raise OfficegestAPIError(
                status_code=501,
                message=(
                    "A versão da API desta empresa ainda não implementa a eliminação "
                    f"de marcações CRM: a marcação {id_marcacao} não foi apagada. Em "
                    "alternativa, altera-a com atualizar_marcacao."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

    registar_tools_eliminacao(
        mcp, client, eliminar_categoria_marcacao, eliminar_tipo_tarefa, eliminar_marcacao
    )
