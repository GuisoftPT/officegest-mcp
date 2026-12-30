"""Tools MCP para Recursos Humanos (`hr/absences`, `hr/vacations`,
`hr/schedules`): ausências, férias e horários dos colaboradores.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ..errors import OfficegestNotFoundError
from ._shared import (
    executar_eliminacao,
    obter_ou_404,
    registar_tools_eliminacao,
    simular_escrita,
    validar_data_iso,
)


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    async def _registos_do_dia(endpoint: str, id_colaborador: int, data: str) -> list[Any]:
        """Férias ou ausências do colaborador nesse dia (a API filtra pelo
        colaborador; o filtro local só protege de uma resposta mais larga)."""
        response = await client.get(
            endpoint,
            params={"start_date": data, "end_date": data, "employees_ids[]": [id_colaborador]},
        )
        registos = (response or {}).get("data") or []
        return [
            r for r in registos
            if not isinstance(r, dict)
            or str(r.get("employee_id", id_colaborador)) == str(id_colaborador)
        ]

    @mcp.tool()
    async def criar_dia_ferias(
        id_colaborador: int,
        data: str,
        meio_dia: bool = False,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Marca um dia de férias (inteiro ou meio dia) a um colaborador (`POST
        /hr/vacations`). Um dia já marcado é atualizado. Para vários dias, chama
        uma vez por dia. Conta para os salários: por omissão (`confirm=False`)
        só simula e diz se o dia já tem férias; mostra-o ao utilizador e só
        depois repete com `confirm=True`. Desmarca-se com `eliminar_dia_ferias`,
        que só existe com as eliminações ativas (sem ela, desmarca na aplicação
        Officegest), e nunca depois de fechado o mês de salários.

        Args:
            id_colaborador: ID interno de um colaborador ativo (ver
                `procurar_colaboradores`).
            data: dia de férias, "AAAA-MM-DD".
            meio_dia: `True` marca só meio dia.
            confirm: `False` (omissão) só simula; `True` marca o dia.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "ja_tem_ferias" e
            "ferias_atuais" (as férias já marcadas nesse dia). Com
            `confirm=True`: {"id", "date", "employee_id", "half_day"}.

        Erros:
            409 se o dia for num mês de salários já fechado, feriado ou (quando
            a empresa só admite dias úteis) fim de semana. 422 se o colaborador
            não existir ou não estiver ativo.
        """
        validar_data_iso(data, "data")
        dados = {"date": data, "employee_id": id_colaborador, "half_day": 1 if meio_dia else 0}
        if not confirm:
            atuais = await _registos_do_dia("/hr/vacations", id_colaborador, data)
            return simular_escrita(
                f"marcar {'meio dia' if meio_dia else 'um dia'} de férias ao colaborador "
                f"{id_colaborador} em {data}",
                "POST",
                "/hr/vacations",
                dados,
                ja_tem_ferias=bool(atuais),
                ferias_atuais=atuais,
            )
        response = await client.post("/hr/vacations", json=dados)
        return (response or {}).get("data", {})

    async def eliminar_dia_ferias(
        id_colaborador: int,
        data: str,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Desmarca um dia de férias de um colaborador (`DELETE /hr/vacations`).
        Por omissão (`confirm=False`) só simula. Dias num mês de salários já
        fechado não se podem desmarcar.

        Args:
            id_colaborador: ID interno do colaborador.
            data: dia de férias a desmarcar, "AAAA-MM-DD".
            confirm: `False` (omissão) só simula; `True` desmarca.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "registo_atual" (as férias
            desse dia). Com `confirm=True`: {"eliminado": True}.

        Erros:
            404 se não houver férias nesse dia. 409 se o mês de salários já
            estiver fechado.
        """
        validar_data_iso(data, "data")
        registo_atual = None
        if not confirm:
            registo_atual = await _registos_do_dia("/hr/vacations", id_colaborador, data)
            if not registo_atual:
                raise OfficegestNotFoundError(
                    status_code=404,
                    message=f"O colaborador {id_colaborador} não tem férias marcadas em {data}.",
                    endpoint="/hr/vacations",
                )
        return await executar_eliminacao(
            client,
            acao="eliminar_dia_ferias",
            endpoint="/hr/vacations",
            descricao=f"desmarcar as férias do colaborador {id_colaborador} em {data}",
            confirm=confirm,
            registo_atual=registo_atual,
            corpo={"date": data, "employee_id": id_colaborador},
        )

    @mcp.tool()
    async def criar_ausencia(
        id_colaborador: int,
        data: str,
        id_tipo: int,
        dias: float | None = None,
        horas: float | None = None,
        mes_aplicacao: Literal["mesmo", "seguinte"] | None = None,
        descontar_subsidio_alimentacao: bool | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista uma ausência (falta, baixa, ...) de um colaborador num dia (`POST
        /hr/absences`). Para vários dias, chama uma vez por dia. Para férias, usa
        `criar_dia_ferias`. Conta para os salários: por omissão (`confirm=False`)
        só simula e mostra as ausências já registadas nesse dia; mostra-a ao
        utilizador e só depois repete com `confirm=True`. Apaga-se com
        `eliminar_ausencia`, que só existe com as eliminações ativas (sem ela,
        apaga na aplicação Officegest), e nunca depois de fechado o mês de
        salários.

        O tipo de ausência é uma remuneração de falta configurada na empresa, com
        um ID diferente de empresa para empresa, e a API não tem lista de tipos:
        usa o "type"."id" de uma ausência já registada (`listar_ausencias` num
        período largo) ou pergunta o ID ao utilizador. Nunca adivinhes o ID.

        Args:
            id_colaborador: ID interno de um colaborador ativo (ver
                `procurar_colaboradores`).
            data: dia da ausência, "AAAA-MM-DD".
            id_tipo: ID do tipo de ausência desta empresa (ver acima).
            dias: para tipos por dias, entre 0 e 1 (ex. 0.5 = meio dia); omissão 1.
            horas: obrigatório nos tipos por horas ("is_hours" em
                `listar_ausencias`), entre 0 e 24.
            mes_aplicacao: mês de salários em que a ausência conta: "mesmo"
                (omissão) ou "seguinte".
            descontar_subsidio_alimentacao: `True` desconta um dia de subsídio de
                alimentação, se o tipo e o colaborador o permitirem.
            confirm: `False` (omissão) só simula; `True` regista a ausência.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "ausencias_no_dia" (as já
            registadas nesse dia; com alguma, a API recusa com 409). Com
            `confirm=True`: {"id", "date", "apply_date" (mês de salários),
            "employee_id", "type_id", "value", "processed" (já processada nos
            salários)}.

        Erros:
            409 se o colaborador já tiver algo registado nesse dia. 422 se o tipo
            não for um tipo de ausência desta empresa, se faltarem as horas num
            tipo por horas ou se o colaborador não estiver ativo. `ValueError`
            se `dias` ou `horas` estiverem fora dos limites.
        """
        validar_data_iso(data, "data")
        if dias is not None and not 0 < dias <= 1:
            raise ValueError("`dias` tem de estar entre 0 (exclusive) e 1.")
        if horas is not None and not 0 < horas <= 24:
            raise ValueError("`horas` tem de estar entre 0 (exclusive) e 24.")
        dados: dict[str, Any] = {"date": data, "employee_id": id_colaborador, "type_id": id_tipo}
        if dias is not None:
            dados["days"] = dias
        if horas is not None:
            dados["hours"] = horas
        if mes_aplicacao is not None:
            dados["apply"] = "same" if mes_aplicacao == "mesmo" else "next"
        if descontar_subsidio_alimentacao is not None:
            dados["days_food_aid"] = 1 if descontar_subsidio_alimentacao else 0
        if not confirm:
            return simular_escrita(
                f"registar uma ausência (tipo {id_tipo}) do colaborador {id_colaborador} "
                f"em {data}",
                "POST",
                "/hr/absences",
                dados,
                ausencias_no_dia=await _registos_do_dia("/hr/absences", id_colaborador, data),
            )
        response = await client.post("/hr/absences", json=dados)
        return (response or {}).get("data", {})

    async def eliminar_ausencia(
        id_colaborador: int | None = None,
        data: str | None = None,
        id_tipo: int | None = None,
        confirm: bool = False,
        id_ausencia: int | None = None,
    ) -> dict[str, Any]:
        """Apaga uma ausência de um colaborador (`DELETE /hr/absences`), indicada
        pelo colaborador, dia e tipo, ou pelo ID devolvido por `criar_ausencia`.
        Por omissão (`confirm=False`) só simula e mostra a ausência desse dia e
        desse tipo.

        Args:
            id_colaborador: ID interno do colaborador; obrigatório sem
                `id_ausencia`.
            data: dia da ausência, "AAAA-MM-DD"; obrigatório sem `id_ausencia`.
            id_tipo: ID do tipo da ausência (o "type"."id" em
                `listar_ausencias`); obrigatório sem `id_ausencia`.
            confirm: `False` (omissão) só simula; `True` apaga.
            id_ausencia: ID da ausência ("id" devolvido por `criar_ausencia`),
                em vez de colaborador, dia e tipo.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "registo_atual" (as
            ausências desse dia com esse tipo; sem ele com `id_ausencia`). Com
            `confirm=True`: {"eliminado": True}.

        Erros:
            404 se não houver essa ausência. 409 se já não se puder apagar (ex.
            mês de salários fechado). `ValueError` sem `id_ausencia` nem os três
            campos colaborador, dia e tipo.
        """
        if id_ausencia is not None:
            return await executar_eliminacao(
                client,
                acao="eliminar_ausencia",
                endpoint="/hr/absences",
                descricao=f"apagar a ausência {id_ausencia}",
                confirm=confirm,
                corpo={"id": id_ausencia},
            )
        if id_colaborador is None or data is None or id_tipo is None:
            raise ValueError(
                "Indica `id_ausencia` ou então `id_colaborador`, `data` e `id_tipo`."
            )
        validar_data_iso(data, "data")
        registo_atual = None
        if not confirm:
            registo_atual = [
                a for a in await _registos_do_dia("/hr/absences", id_colaborador, data)
                if isinstance(a, dict) and str((a.get("type") or {}).get("id")) == str(id_tipo)
            ]
            if not registo_atual:
                raise OfficegestNotFoundError(
                    status_code=404,
                    message=(
                        f"O colaborador {id_colaborador} não tem nenhuma ausência do tipo "
                        f"{id_tipo} em {data} (ver listar_ausencias)."
                    ),
                    endpoint="/hr/absences",
                )
        return await executar_eliminacao(
            client,
            acao="eliminar_ausencia",
            endpoint="/hr/absences",
            descricao=f"apagar a ausência (tipo {id_tipo}) do colaborador {id_colaborador} em {data}",
            confirm=confirm,
            registo_atual=registo_atual,
            corpo={"date": data, "employee_id": id_colaborador, "type_id": id_tipo},
        )

    _DIAS_HORARIO = (
        'lista com os 7 dias da semana, cada um {"weekday" (0 domingo a 6 sábado), '
        '"intervals": [{"start_time": "HH:MM", "end_time": "HH:MM"}] (vazia = fechado), '
        '"breaks" (opcional)}'
    )

    def _corpo_horario(
        nome: str | None, dias: list[dict[str, Any]] | None,
        atribuicoes: dict[str, Any] | None,
    ) -> dict[str, Any]:
        corpo: dict[str, Any] = {}
        if nome is not None:
            corpo["name"] = nome
        if dias is not None:
            semana = sorted(
                str(d.get("weekday")) for d in dias
                if isinstance(d, dict) and d.get("weekday") is not None
            )
            if semana != [str(n) for n in range(7)]:
                raise ValueError(f"'dias' tem de ser a semana inteira: {_DIAS_HORARIO}.")
            corpo["days"] = dias
        if atribuicoes is not None:
            aceites = {"company", "warehouses_ids", "departments_ids", "employees_ids"}
            desconhecidas = sorted(set(atribuicoes) - aceites)
            if desconhecidas:
                raise ValueError(f"'atribuicoes' só aceita {sorted(aceites)}; recebi {desconhecidas}.")
            corpo["assignments"] = atribuicoes
        return corpo

    @mcp.tool()
    async def listar_horarios() -> dict[str, Any]:
        """Horários de trabalho de RH, por nome, com a semana, os minutos
        semanais e a quem estão atribuídos (`GET /hr/schedules`). Para o
        horário que vale num dia para um colaborador, usa
        `listar_horarios_efetivos`.

        Returns:
            {"horarios": [{"id", "name", "weekly_minutes", "days" ([{"weekday"
            (0 domingo a 6 sábado), "intervals", "breaks"}]), "assignments"
            ({"company", "warehouses", "departments", "employees"})}]}.
        """
        response = await client.get("/hr/schedules")
        return {"horarios": response.get("data", [])}

    @mcp.tool()
    async def obter_horario(id_horario: int) -> dict[str, Any]:
        """Um horário de RH com a semana e as atribuições (`GET
        /hr/schedules/{id}`).

        Args:
            id_horario: "id" de `listar_horarios`.

        Returns:
            {"id", "name", "weekly_minutes", "days", "assignments"}.

        Erros:
            404 se não existir.
        """
        return await obter_ou_404(
            client, f"/hr/schedules/{id_horario}", f"Não existe o horário {id_horario}."
        )

    @mcp.tool()
    async def listar_horarios_efetivos(
        data_inicio: str,
        data_fim: str,
        ids_colaboradores: list[int] | None = None,
        ids_departamentos: list[int] | None = None,
    ) -> dict[str, Any]:
        """Horário que vale em cada dia para colaboradores ou departamentos
        (`GET /hr/schedules/effective`): os intervalos de trabalho e pausas do
        horário mais específico atribuído, e a origem. Um colaborador procura
        colaborador, departamento, armazém da ficha e empresa; um departamento,
        departamento e empresa. Um dia sem intervalos está fechado. Sem
        horários (ou sem o módulo de RH) a origem é "agenda_parameters" e vale
        o horário da agenda. Para "a que horas trabalha o mecânico X na
        próxima semana?".

        Args:
            data_inicio: primeiro dia, "AAAA-MM-DD".
            data_fim: último dia, "AAAA-MM-DD" (não antes do início).
            ids_colaboradores: colaboradores ("id" de `listar_mecanicos` ou
                `procurar_colaboradores`).
            ids_departamentos: departamentos (para marcações sem colaborador).

        Returns:
            {"colaboradores": [{"employee_id", "days": [{"date", "source",
            "intervals", "breaks"}]}], "departamentos": [...] (mesma forma, com
            "department_id")}.

        Erros:
            422 se `data_fim` for antes de `data_inicio`.
        """
        validar_data_iso(data_inicio, "data_inicio")
        validar_data_iso(data_fim, "data_fim")
        params: dict[str, Any] = {"start_date": data_inicio, "end_date": data_fim}
        if ids_colaboradores:
            params["employees_ids[]"] = ids_colaboradores
        if ids_departamentos:
            params["departments_ids[]"] = ids_departamentos
        response = await client.get("/hr/schedules/effective", params=params)
        data = response.get("data", {}) if isinstance(response, dict) else {}
        return {
            "colaboradores": data.get("employees", []),
            "departamentos": data.get("departments", []),
        }

    @mcp.tool()
    async def listar_niveis_horario_colaborador(id_colaborador: int) -> dict[str, Any]:
        """De onde vem o horário de um colaborador (`GET /hr/schedules/levels`):
        o horário atribuído em cada nível (colaborador, departamento, armazém
        da ficha, empresa) e qual está em vigor (o primeiro com horário).

        Args:
            id_colaborador: ID do colaborador.

        Returns:
            {"employee_id", "source" (nível em vigor, ou "agenda_parameters"),
            "levels": [{"level", "entity", "schedule", "is_effective"}]}.
        """
        response = await client.get("/hr/schedules/levels", params={"employee_id": id_colaborador})
        return response.get("data", {}) if isinstance(response, dict) else {}

    @mcp.tool()
    async def criar_horario(
        nome: str,
        dias: list[dict[str, Any]],
        atribuicoes: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria um horário de RH com a semana inteira e, opcionalmente, a quem
        se aplica (`POST /hr/schedules`). Um colaborador, departamento ou
        armazém atribuído a outro horário passa para este (vem em "replaced"),
        o que muda as horas em que a agenda aceita marcações. Por isso, com
        `atribuicoes` e sem `confirm=True`, só simula. Sem atribuições cria
        logo (não afeta ninguém).

        Args:
            nome: nome do horário (até 100 caracteres).
            dias: lista com os 7 dias da semana, cada um {"weekday" (0 domingo
                a 6 sábado), "intervals": [{"start_time": "HH:MM",
                "end_time": "HH:MM"}] (vazia = fechado), "breaks" (opcional:
                [{"name", "type" "fixed" ou "floating", "start_time",
                "end_time", "duration_minutes" (nas flutuantes),
                "is_blocking"}])}.
            atribuicoes: {"company": true/false, "warehouses_ids": [...],
                "departments_ids": [...], "employees_ids": [...]}.
            confirm: só conta com `atribuicoes`; `False` (omissão) simula.

        Returns:
            O horário criado ({"id", "name", "weekly_minutes", "days",
            "assignments", "replaced"}), ou a simulação.

        Erros:
            422 com o código do problema por intervalo (ex. "overlapping",
            "end_before_start") ou "invalid_weekdays". ValueError se faltar um
            dia da semana.
        """
        corpo = _corpo_horario(nome, dias, atribuicoes)
        if atribuicoes and not confirm:
            return simular_escrita(
                f"criar o horário '{nome}' e atribuí-lo (quem tiver outro horário passa a este)",
                "POST", "/hr/schedules", corpo,
            )
        response = await client.post("/hr/schedules", json=corpo)
        return response.get("data", {}) if isinstance(response, dict) else {}

    @mcp.tool()
    async def atualizar_horario(
        id_horario: int,
        nome: str | None = None,
        dias: list[dict[str, Any]] | None = None,
        atribuicoes: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Altera um horário de RH (`PATCH /hr/schedules/{id}`): o nome, a
        semana e as atribuições só são substituídos quando enviados; a semana
        substitui todas as linhas do horário. Mudar a semana ou as atribuições
        muda as horas em que a agenda aceita marcações, por isso nesses casos,
        sem `confirm=True`, só simula (mostra o horário atual). Mudar só o
        nome grava logo.

        Args:
            id_horario: "id" de `listar_horarios`.
            nome: novo nome.
            dias: a semana inteira nova (mesmo formato de `criar_horario`).
            atribuicoes: substitui as atribuições (mesmo formato de
                `criar_horario`).
            confirm: só conta com `dias` ou `atribuicoes`; `False` (omissão)
                simula.

        Returns:
            O horário atualizado (com "replaced"), ou a simulação.

        Erros:
            404 se não existir; 422 como em `criar_horario`. ValueError se não
            houver nada para alterar.
        """
        corpo = _corpo_horario(nome, dias, atribuicoes)
        if not corpo:
            raise ValueError("Indica pelo menos um de 'nome', 'dias' ou 'atribuicoes'.")
        endpoint = f"/hr/schedules/{id_horario}"
        if (dias is not None or atribuicoes is not None) and not confirm:
            atual = await obter_ou_404(client, endpoint, f"Não existe o horário {id_horario}.")
            return simular_escrita(
                f"alterar o horário {id_horario}", "PATCH", endpoint, corpo, horario_atual=atual,
            )
        response = await client.patch(endpoint, json=corpo)
        return response.get("data", {}) if isinstance(response, dict) else {}

    async def eliminar_horario(id_horario: int, confirm: bool = False) -> dict[str, Any]:
        """Apaga um horário de RH com as suas linhas e atribuições (`DELETE
        /hr/schedules/{id}`). Um horário usado pela Assiduidade não se apaga.

        Por omissão (`confirm=False`) só simula e mostra o impacto: os
        colaboradores ativos que o têm em vigor e o horário que cada um passa a
        ter, e quantas atribuições e turnos da Assiduidade o usam. Passa
        `confirm=True` para apagar.

        Args:
            id_horario: "id" de `listar_horarios`.
            confirm: `False` (omissão) só simula; `True` apaga a sério.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "registo_atual"
            ({"affected_employees", "attendance_assignments",
            "attendance_shifts"}). Com `confirm=True`: {"eliminado": true}.

        Erros:
            404 se não existir; 409 se a Assiduidade o usar.
        """
        endpoint = f"/hr/schedules/{id_horario}"
        impacto = None
        if not confirm:
            impacto = await obter_ou_404(
                client, f"{endpoint}/deletion-impact", f"Não existe o horário {id_horario}."
            )
        return await executar_eliminacao(
            client, acao="eliminar_horario", endpoint=endpoint,
            descricao=f"apagar o horário {id_horario}", confirm=confirm, registo_atual=impacto,
        )

    registar_tools_eliminacao(mcp, client, eliminar_dia_ferias, eliminar_ausencia, eliminar_horario)

    @mcp.tool()
    async def listar_ausencias(
        data_inicio: str,
        data_fim: str,
        id_colaborador: int | None = None,
    ) -> dict[str, Any]:
        """Lista ausências de colaboradores num intervalo de datas,
        opcionalmente de um só colaborador (`GET /hr/absences`). Para
        férias marcadas, usa `listar_ferias`. Sem paginação.

        Args:
            data_inicio: início do intervalo, "AAAA-MM-DD"; obrigatória.
            data_fim: fim do intervalo, "AAAA-MM-DD"; obrigatória.
            id_colaborador: ID interno do colaborador (ver
                `procurar_colaboradores`); omite para todos.

        Returns:
            Objeto com "ausencias": lista de {"employee_id", "type" ({"id"
            (usa como `id_tipo` em `criar_ausencia`), "name", "is_hours",
            "is_days"}), "start_date", "end_date", "value" (dias ou horas)}.

        Erros:
            422 se faltar uma das datas ou o colaborador não existir.
        """
        params: dict[str, Any] = {"start_date": data_inicio, "end_date": data_fim}
        if id_colaborador is not None:
            params["employees_ids[]"] = [id_colaborador]

        response = await client.get("/hr/absences", params=params)
        return {"ausencias": response.get("data", [])}

    @mcp.tool()
    async def listar_ferias(
        data_inicio: str,
        data_fim: str,
        id_colaborador: int | None = None,
    ) -> dict[str, Any]:
        """Lista férias marcadas de colaboradores num intervalo de datas,
        opcionalmente de um só colaborador (`GET /hr/vacations`). Para
        outras ausências, usa `listar_ausencias`. Sem paginação.

        Args:
            data_inicio: início do intervalo, "AAAA-MM-DD"; obrigatória.
            data_fim: fim do intervalo, "AAAA-MM-DD"; obrigatória.
            id_colaborador: ID interno do colaborador (ver
                `procurar_colaboradores`); omite para todos.

        Returns:
            Objeto com "ferias": lista de {"employee_id", "start_date",
            "end_date", "duration_days"}.

        Erros:
            422 se faltar uma das datas ou o colaborador não existir.
        """
        params: dict[str, Any] = {"start_date": data_inicio, "end_date": data_fim}
        if id_colaborador is not None:
            params["employees_ids[]"] = [id_colaborador]

        response = await client.get("/hr/vacations", params=params)
        return {"ferias": response.get("data", [])}
