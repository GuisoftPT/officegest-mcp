"""Tools MCP para o módulo EcoAuto da API v2 (centros de abate e
desmantelamento de viaturas): processos, desmantelamento, checklists,
fotos e tabelas de apoio. As escritas simulam por omissão.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ..errors import OfficegestNotFoundError
from ._shared import (
    executar_eliminacao,
    mesclar_extra,
    obter_ou_404,
    registar_tools_eliminacao,
    simular_escrita,
    validar_data_iso,
)

# tabela -> (rota, paginada, filtros aceites {nome do argumento: parâmetro da API})
_TABELAS_APOIO: dict[str, tuple[str, bool, dict[str, str]]] = {
    "tipos_caixa": ("/ecoauto/lookups/gearbox-types", False, {}),
    "estados_inspecao": ("/ecoauto/lookups/inspection-statuses", False, {}),
    "tipos_peca": ("/ecoauto/parts/types", False, {}),
    "estados_peca": ("/ecoauto/parts/statuses", False, {}),
    "valores_checklist": ("/ecoauto/checklists/values", False, {}),
    "categorias_peca": (
        "/ecoauto/parts/categories",
        True,
        {"texto": "filter[description][ct]"},
    ),
    "componentes_peca": (
        "/ecoauto/parts/components",
        True,
        {
            "texto": "filter[description][ct]",
            "id_categoria": "filter[category_id][eq]",
            "codigo_artigo": "filter[article_code][eq]",
        },
    ),
    "setores": ("/ecoauto/parts/sectors", True, {}),
}


def _paginacao(response: Any) -> tuple[Any, Any, Any]:
    meta = response.get("meta", {}) if isinstance(response, dict) else {}
    return meta.get("current_page"), meta.get("per_page"), meta.get("has_more")


def _dados(response: Any, omissao: Any) -> Any:
    if isinstance(response, dict):
        return response.get("data", omissao)
    return response if response is not None else omissao


def _filtros_processos(
    matricula: str | None,
    codigo_processo: str | None,
    estado: str | None,
    id_setor: int | None,
    tipo_processo: int | None,
    checklist_teste: bool | None,
    eliminados: bool | None,
    criado_desde: str | None,
    criado_ate: str | None,
    atualizado_desde: str | None,
    atualizado_ate: str | None,
) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if matricula is not None:
        params["filter[plate][like]"] = matricula
    if codigo_processo is not None:
        params["filter[process_code][eq]"] = codigo_processo
    if estado is not None:
        params["filter[status][eq]"] = estado
    if id_setor is not None:
        params["filter[sector_id][eq]"] = id_setor
    if tipo_processo is not None:
        params["filter[type][eq]"] = tipo_processo
    if checklist_teste is not None:
        params["filter[test_checklist][eq]"] = "1" if checklist_teste else "0"
    if eliminados is not None:
        params["filter[is_deleted][eq]"] = "1" if eliminados else "0"
    for nome, valor, chave in (
        ("criado_desde", criado_desde, "filter[created_at][gte]"),
        ("criado_ate", criado_ate, "filter[created_at][lte]"),
        ("atualizado_desde", atualizado_desde, "filter[updated_at][gte]"),
        ("atualizado_ate", atualizado_ate, "filter[updated_at][lte]"),
    ):
        if valor is not None:
            validar_data_iso(valor, nome)
            params[chave] = valor
    return params


def _descodificar_base64(conteudo: str, url_safe: bool) -> bytes:
    try:
        if url_safe:
            return base64.urlsafe_b64decode(conteudo + "=" * (-len(conteudo) % 4))
        return base64.b64decode(conteudo, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"conteudo_base64 não é base64 válido: {exc}") from exc


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    async def _obter_processo(id_processo: int) -> Any:
        return await obter_ou_404(
            client,
            f"/ecoauto/processes/{id_processo}",
            f"Não existe nenhum processo EcoAuto com o ID {id_processo}.",
        )

    @mcp.tool()
    async def listar_processos_ecoauto(
        matricula: str | None = None,
        codigo_processo: str | None = None,
        estado: Literal["ABR", "PDISM", "PREN", "DISM", "F"] | None = None,
        id_setor: int | None = None,
        tipo_processo: int | None = None,
        checklist_teste: bool | None = None,
        eliminados: bool | None = None,
        criado_desde: str | None = None,
        criado_ate: str | None = None,
        atualizado_desde: str | None = None,
        atualizado_ate: str | None = None,
        ordenar: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista processos de abate/desmantelamento de viaturas do EcoAuto, com
        filtros (`GET /ecoauto/processes`). Para só o número de processos, usa
        `obter_total_processos_ecoauto`; para um processo pelo código de barras
        impresso, `obter_processo_ecoauto`. Exige o módulo EcoAuto (sem ele a
        API dá 403).

        Estados: ABR (aberto), PDISM (em parque), PREN (prensado), DISM
        (desmantelado), F (fechado).

        Args:
            matricula: matrícula ou parte dela (pesquisa "contém"), ex. "00-AA-00".
            codigo_processo: código interno do processo ("process_code"), exato.
            estado: código do estado do processo (ver acima).
            id_setor: ID do setor de armazém (ver `listar_tabela_apoio_ecoauto`
                com tabela="setores").
            tipo_processo: código numérico do tipo de processo ("type").
            checklist_teste: True só processos com a checklist de teste aprovada;
                False só os restantes.
            eliminados: True só processos eliminados; False só os não eliminados.
            criado_desde: data de criação mínima, "AAAA-MM-DD".
            criado_ate: data de criação máxima, "AAAA-MM-DD".
            atualizado_desde: última alteração a partir de, "AAAA-MM-DD"; serve
                para ir buscar só o que mudou desde a última consulta.
            atualizado_ate: última alteração até, "AAAA-MM-DD".
            ordenar: campo de ordenação; prefixo "-" para descendente (ex.
                "-created_at").
            limit: resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "processos": lista de {"id", "process_code", "plate", "status",
            "type", "barcode", "sector_id", "test_checklist", "is_deleted",
            "created_at", "updated_at", "vehicle", "sector"}; "pagina",
            "por_pagina", "tem_mais".

        Erros:
            `ValueError` se uma data não for "AAAA-MM-DD". 403 sem o módulo
            EcoAuto.
        """
        params = _filtros_processos(
            matricula, codigo_processo, estado, id_setor, tipo_processo,
            checklist_teste, eliminados, criado_desde, criado_ate,
            atualizado_desde, atualizado_ate,
        )
        if ordenar is not None:
            params["sort"] = ordenar
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        response = await client.get("/ecoauto/processes", params=params)
        pagina, por_pagina, tem_mais = _paginacao(response)
        return {
            "processos": _dados(response, []),
            "pagina": pagina,
            "por_pagina": por_pagina,
            "tem_mais": tem_mais,
        }

    @mcp.tool()
    async def obter_total_processos_ecoauto(
        matricula: str | None = None,
        codigo_processo: str | None = None,
        estado: Literal["ABR", "PDISM", "PREN", "DISM", "F"] | None = None,
        id_setor: int | None = None,
        tipo_processo: int | None = None,
        checklist_teste: bool | None = None,
        criado_desde: str | None = None,
        criado_ate: str | None = None,
        atualizado_desde: str | None = None,
        atualizado_ate: str | None = None,
    ) -> dict[str, Any]:
        """Conta os processos EcoAuto ativos (não eliminados) que cumprem os
        filtros (`GET /ecoauto/processes/count`), sem os listar. Para os
        processos em si, usa `listar_processos_ecoauto`. Exige o módulo EcoAuto
        (sem ele a API dá 403).

        Args:
            matricula: matrícula ou parte dela (pesquisa "contém").
            codigo_processo: código interno do processo, exato.
            estado: ABR (aberto), PDISM (em parque), PREN (prensado), DISM
                (desmantelado) ou F (fechado).
            id_setor: ID do setor de armazém.
            tipo_processo: código numérico do tipo de processo.
            checklist_teste: True só com a checklist de teste aprovada.
            criado_desde: data de criação mínima, "AAAA-MM-DD".
            criado_ate: data de criação máxima, "AAAA-MM-DD".
            atualizado_desde: última alteração a partir de, "AAAA-MM-DD".
            atualizado_ate: última alteração até, "AAAA-MM-DD".

        Returns:
            {"total": número de processos}.
        """
        params = _filtros_processos(
            matricula, codigo_processo, estado, id_setor, tipo_processo,
            checklist_teste, None, criado_desde, criado_ate,
            atualizado_desde, atualizado_ate,
        )
        response = await client.get("/ecoauto/processes/count", params=params)
        dados = _dados(response, {})
        return {"total": dados.get("count") if isinstance(dados, dict) else dados}

    @mcp.tool()
    async def obter_processo_ecoauto(
        id_processo: int | None = None,
        codigo_barras: str | None = None,
    ) -> dict[str, Any]:
        """Devolve o detalhe de um processo de abate EcoAuto, pelo ID ou pelo
        código de barras impresso no processo (`GET /ecoauto/processes/{process}`
        ou `GET /ecoauto/processes/barcode/{barcode}`). Indica um dos dois. O
        código de barras é o do processo (viatura), não o de uma peça. Para os
        componentes a desmantelar, usa `obter_desmantelamento_processo_ecoauto`.
        Exige o módulo EcoAuto (sem ele a API dá 403).

        Args:
            id_processo: ID do processo ("id" de `listar_processos_ecoauto`).
            codigo_barras: código de barras do processo ("barcode"), tal como
                impresso.

        Returns:
            "processo": {"id", "process_code", "plate", "status", "type",
            "barcode", "document_type", "document_number", "notes", "date",
            "destruction_certificate_number", "egar_number", "tare",
            "test_checklist", "billing_customer_id", "owner_customer_id",
            "sector_id", "operator_code", "vehicle", "sector", ...}.

        Erros:
            `ValueError` se não indicares exatamente um dos dois. 404 se não
            existir processo com esse ID ou código de barras.
        """
        if (id_processo is None) == (codigo_barras is None):
            raise ValueError("Indica exatamente um de id_processo ou codigo_barras.")
        if id_processo is not None:
            processo = await _obter_processo(id_processo)
        else:
            try:
                response = await client.get(f"/ecoauto/processes/barcode/{codigo_barras}")
            except OfficegestNotFoundError as exc:
                raise OfficegestNotFoundError(
                    status_code=exc.status_code,
                    message=f"Não existe nenhum processo EcoAuto com o código de barras '{codigo_barras}'.",
                    endpoint=exc.endpoint,
                    body=exc.body,
                ) from exc
            processo = _dados(response, {})
        return {"processo": processo}

    @mcp.tool()
    async def obter_desmantelamento_processo_ecoauto(id_processo: int) -> dict[str, Any]:
        """Devolve a árvore de desmantelamento de um processo EcoAuto: o
        processo, a viatura e os componentes agrupados por categoria
        (`GET /ecoauto/processes/{process}/dismantlement`). Usa antes de
        `atualizar_desmantelamento_ecoauto` ou de enviar fotos de componentes.
        Exige o módulo EcoAuto (sem ele a API dá 403).

        Args:
            id_processo: ID do processo ("id" de `listar_processos_ecoauto`).

        Returns:
            "processo", "viatura" e "categorias": lista de {"id",
            "description", "checked_status" (1 = todos marcados, 2 = parcial),
            "components_count", "components": [{"id" (ID do componente no
            processo, usado nas fotos e no desmantelamento), "component_id"
            (catálogo), "description", "article_code", "checked", "dismantled",
            "selling_price"}]}.

        Erros:
            404 se o processo não existir.
        """
        try:
            response = await client.get(f"/ecoauto/processes/{id_processo}/dismantlement")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum processo EcoAuto com o ID {id_processo}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        dados = _dados(response, {})
        dados = dados if isinstance(dados, dict) else {}
        return {
            "processo": dados.get("process"),
            "viatura": dados.get("vehicle"),
            "categorias": dados.get("categories", []),
        }

    @mcp.tool()
    async def obter_viatura_ecoauto(matricula: str) -> dict[str, Any]:
        """Procura uma viatura pela matrícula no EcoAuto e diz se já tem um
        processo de abate ativo (`GET /ecoauto/vehicles/{plate}`). Usa antes de
        `criar_processo_ecoauto` para não duplicar processos. Para a ficha de
        oficina da viatura, usa `obter_viatura`. Exige o módulo EcoAuto (sem ele
        a API dá 403).

        Args:
            matricula: matrícula da viatura, ex. "00-AA-00".

        Returns:
            "viatura": {"plate", "description", "brand", "model", "version",
            "fuel", "brand_id", "model_id", "version_id", "fuel_id", "year",
            "month", "chassis", "kms", "engine_code", "has_active_process",
            "active_process_id"}.

        Erros:
            404 se a matrícula não existir (para criar o processo sem viatura
            registada, usa `descricao_viatura` em `criar_processo_ecoauto`).
        """
        try:
            response = await client.get(f"/ecoauto/vehicles/{matricula}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma viatura com a matrícula '{matricula}'.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        return {"viatura": _dados(response, {})}

    @mcp.tool()
    async def criar_processo_ecoauto(
        matricula: str | None = None,
        descricao_viatura: str | None = None,
        detalhes_viatura: dict[str, Any] | None = None,
        id_setor: int | None = None,
        codigo_operador: str | None = None,
        observacoes: str | None = None,
        tipo_processo: int | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Abre um processo de abate/desmantelamento EcoAuto para uma viatura
        (`POST /ecoauto/processes`), a partir da matrícula de uma viatura já
        registada ou dos dados da viatura. A API não permite apagar o processo:
        por omissão (`confirm=False`) só simula e, com matrícula, diz se a
        viatura existe e se já tem processo ativo ("viatura"); mostra-o ao
        utilizador e só depois repete com `confirm=True`. Exige o módulo
        EcoAuto (sem ele a API dá 403).

        Args:
            matricula: matrícula de uma viatura já registada, ex. "00-AA-00".
                Obrigatória se não indicares `descricao_viatura`.
            descricao_viatura: descrição da viatura (ex. "Viatura Exemplo 1.4"),
                para quando a matrícula ainda não existe. Máximo 255 caracteres.
            detalhes_viatura: outros dados da viatura, com os nomes da API:
                "brand_id", "model_id", "version_id", "fuel_id",
                "generation_id", "year", "month", "doors", "chassis", "kms",
                "power", "engine_code", "notes".
            id_setor: ID do setor de armazém (ver `listar_tabela_apoio_ecoauto`
                com tabela="setores").
            codigo_operador: identificador do operador (ex. "OP01").
            observacoes: notas do processo.
            tipo_processo: código numérico do tipo de processo.
            extra: outros campos do corpo, com os nomes da API.
            confirm: `False` (omissão) só simula; `True` cria o processo.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "viatura" (resultado
            de `obter_viatura_ecoauto`, ou null se a matrícula não existir).
            Com `confirm=True`: "processo" criado (campos de
            `obter_processo_ecoauto`).

        Erros:
            `ValueError` sem matrícula nem descrição. 409 se a viatura já tiver
            um processo ativo. 422 se um campo for inválido.
        """
        if matricula is None and descricao_viatura is None:
            raise ValueError("Indica a matricula de uma viatura registada ou descricao_viatura.")
        corpo: dict[str, Any] = {}
        if matricula is not None:
            corpo["plate"] = matricula
        detalhes: dict[str, Any] = {}
        if descricao_viatura is not None:
            detalhes["description"] = descricao_viatura
        mesclar_extra(detalhes, detalhes_viatura)
        if detalhes:
            corpo["details"] = detalhes
        opcionais = {
            "sector_id": id_setor,
            "operator_code": codigo_operador,
            "notes": observacoes,
            "type": tipo_processo,
        }
        corpo.update({chave: valor for chave, valor in opcionais.items() if valor is not None})
        mesclar_extra(corpo, extra)

        if not confirm:
            viatura: Any = None
            if matricula is not None:
                try:
                    viatura = _dados(await client.get(f"/ecoauto/vehicles/{matricula}"), None)
                except OfficegestNotFoundError:
                    viatura = None
            alvo = f"a viatura {matricula}" if matricula else f"a viatura '{descricao_viatura}'"
            return simular_escrita(
                f"abrir um processo de abate EcoAuto para {alvo}, sem forma de o apagar depois",
                "POST", "/ecoauto/processes", corpo,
                viatura=viatura,
            )

        response = await client.post("/ecoauto/processes", json=corpo)
        return {"processo": _dados(response, {})}

    @mcp.tool()
    async def atualizar_desmantelamento_ecoauto(
        id_processo: int,
        estado: Literal["PDISM", "PREN"],
        categorias: dict[str, dict[str, int]] | None = None,
        componentes: list[dict[str, int]] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Passa um processo EcoAuto a "em parque" (PDISM) ou "prensado" (PREN)
        e regista que componentes foram retirados, por categoria ou um a um
        (`POST /ecoauto/processes/{process}/dismantle`). Conforme a configuração
        da empresa, pode gerar a entrada em stock das peças retiradas. Não se
        desfaz pela API: por omissão (`confirm=False`) só simula e mostra o
        processo atual; mostra-o ao utilizador e só depois repete com
        `confirm=True`. Lê primeiro os componentes com
        `obter_desmantelamento_processo_ecoauto`. Exige o módulo EcoAuto (sem
        ele a API dá 403).

        Args:
            id_processo: ID do processo ("id" de `listar_processos_ecoauto`).
            estado: "PDISM" (em parque) ou "PREN" (prensado).
            categorias: estado por categoria, com o ID da categoria como chave:
                {"12": {"checked": 1, "modified": 1}}; "checked" 1 = todos os
                componentes da categoria retirados, 0 = nenhum; "modified" 1 se
                a categoria mudou nesta operação.
            componentes: alterações a componentes individuais:
                [{"id": ID do componente no processo, "cat": ID da categoria,
                "checked": 1 ou 0, "modified": 1 ou 0}].
            confirm: `False` (omissão) só simula; `True` aplica.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "processo" (estado
            atual). Com `confirm=True`: "processo" atualizado.

        Erros:
            404 se o processo não existir. 422 se faltar "checked"/"modified"
            numa categoria ou componente.
        """
        endpoint = f"/ecoauto/processes/{id_processo}/dismantle"
        corpo: dict[str, Any] = {"status": estado}
        if categorias is not None:
            corpo["category"] = categorias
        if componentes is not None:
            corpo["components"] = componentes
        if not confirm:
            processo = await _obter_processo(id_processo)
            return simular_escrita(
                f"passar o processo EcoAuto {id_processo} para o estado {estado} e "
                "atualizar os componentes retirados",
                "POST", endpoint, corpo,
                processo=processo,
            )
        response = await client.post(endpoint, json=corpo)
        return {"processo": _dados(response, {})}

    @mcp.tool()
    async def listar_checklist_ecoauto(
        id_processo: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os itens da checklist de receção EcoAuto e, com um processo,
        o valor de conformidade de cada item nesse processo
        (`GET /ecoauto/checklists`). Os valores possíveis estão em
        `listar_tabela_apoio_ecoauto` com tabela="valores_checklist". Exige o
        módulo EcoAuto (sem ele a API dá 403).

        Args:
            id_processo: ID do processo; sem ele, só a lista de itens.
            limit: resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "itens": lista de {"id" (ID do item), "description",
            "default_value", "sort_order", "value" e "value_description" (com
            processo)}; "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if id_processo is not None:
            params["process_id"] = id_processo
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        response = await client.get("/ecoauto/checklists", params=params)
        pagina, por_pagina, tem_mais = _paginacao(response)
        return {
            "itens": _dados(response, []),
            "pagina": pagina,
            "por_pagina": por_pagina,
            "tem_mais": tem_mais,
        }

    @mcp.tool()
    async def atualizar_checklist_processo_ecoauto(
        id_processo: int,
        id_item_checklist: int,
        id_valor: int,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista o valor de conformidade de um item da checklist num processo
        EcoAuto (`PATCH /ecoauto/processes/{process}/checklists/{checklist}`).
        A API não guarda o valor anterior: por omissão (`confirm=False`) só
        simula e mostra o valor atual do item ("item_atual"); mostra-o ao
        utilizador e só depois repete com `confirm=True`. Para a checklist de
        teste da viatura, usa `atualizar_checklist_teste_ecoauto`. Exige o
        módulo EcoAuto (sem ele a API dá 403).

        Args:
            id_processo: ID do processo ("id" de `listar_processos_ecoauto`).
            id_item_checklist: ID do item ("id" de `listar_checklist_ecoauto`).
            id_valor: ID do valor de conformidade, ativo (ver
                `listar_tabela_apoio_ecoauto` com tabela="valores_checklist").
            confirm: `False` (omissão) só simula; `True` grava.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "item_atual". Com
            `confirm=True`: "item": {"process_id", "checklist_id", "value",
            "checklist", "checklist_value"}.

        Erros:
            404 se o item não existir nesse processo. 422 se o valor não for
            um valor de conformidade ativo.
        """
        endpoint = f"/ecoauto/processes/{id_processo}/checklists/{id_item_checklist}"
        corpo: dict[str, Any] = {"value": id_valor}
        if not confirm:
            response = await client.get(
                "/ecoauto/checklists", params={"process_id": id_processo, "limit": 250}
            )
            itens = _dados(response, [])
            item_atual = next(
                (
                    i for i in itens if isinstance(i, dict)
                    and str(i.get("id")) == str(id_item_checklist)
                ),
                None,
            ) if isinstance(itens, list) else None
            return simular_escrita(
                f"gravar o valor {id_valor} no item {id_item_checklist} da checklist do "
                f"processo EcoAuto {id_processo}",
                "PATCH", endpoint, corpo,
                item_atual=item_atual,
            )
        response = await client.patch(endpoint, json=corpo)
        return {"item": _dados(response, {})}

    @mcp.tool()
    async def atualizar_checklist_teste_ecoauto(
        id_processo: int,
        aprovada: bool,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Marca se a viatura de um processo EcoAuto passou a checklist de teste
        (`PATCH /ecoauto/processes/{process}/test-checklist`). Por omissão
        (`confirm=False`) só simula e mostra o processo atual (campo
        "test_checklist"); mostra-o ao utilizador e só depois repete com
        `confirm=True`. Exige o módulo EcoAuto (sem ele a API dá 403).

        Args:
            id_processo: ID do processo ("id" de `listar_processos_ecoauto`).
            aprovada: True se a viatura passou a checklist de teste; False se não.
            confirm: `False` (omissão) só simula; `True` grava.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "processo". Com
            `confirm=True`: "processo" atualizado.

        Erros:
            404 se o processo não existir.
        """
        endpoint = f"/ecoauto/processes/{id_processo}/test-checklist"
        corpo: dict[str, Any] = {"test_checklist": "1" if aprovada else "0"}
        if not confirm:
            processo = await _obter_processo(id_processo)
            return simular_escrita(
                f"marcar a checklist de teste do processo EcoAuto {id_processo} como "
                + ("aprovada" if aprovada else "não aprovada"),
                "PATCH", endpoint, corpo,
                processo=processo,
            )
        response = await client.patch(endpoint, json=corpo)
        return {"processo": _dados(response, {})}

    @mcp.tool()
    async def listar_tabela_apoio_ecoauto(
        tabela: Literal[
            "tipos_caixa",
            "estados_inspecao",
            "tipos_peca",
            "estados_peca",
            "valores_checklist",
            "categorias_peca",
            "componentes_peca",
            "setores",
        ],
        texto: str | None = None,
        id_categoria: int | None = None,
        codigo_artigo: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista uma tabela de apoio do EcoAuto, para obter os IDs a usar
        noutras tools (`GET /ecoauto/lookups/...`, `GET /ecoauto/parts/...`,
        `GET /ecoauto/checklists/values`). Exige o módulo EcoAuto (sem ele a
        API dá 403). Tabelas:
        - tipos_caixa: tipos mecânicos de caixa de velocidades.
        - estados_inspecao: estados de avaliação do motor, caixa e bateria.
        - tipos_peca: tipos de peça para venda e stock.
        - estados_peca: estados de tratamento das peças, com cor indicativa.
        - valores_checklist: valores de conformidade dos itens da checklist.
        - categorias_peca: categorias de peças ativas.
        - componentes_peca: catálogo de componentes ativos, com a categoria e o
          artigo associado.
        - setores: setores de armazém ativos (exige também o módulo Setores).

        Args:
            tabela: a tabela a listar (ver lista acima).
            texto: pesquisa "contém" na descrição; só categorias_peca e
                componentes_peca.
            id_categoria: só componentes_peca (ID de categorias_peca).
            codigo_artigo: só componentes_peca (código exato do artigo).
            limit: resultados por página (omissão 50, máximo 250); só
                categorias_peca, componentes_peca e setores.
            page: número da página, a partir de 1; só nas mesmas tabelas.

        Returns:
            "tabela", "itens" (lista de {"id", "description", ...}) e, nas
            tabelas paginadas, "pagina", "por_pagina", "tem_mais".

        Erros:
            `ValueError` se usares um filtro que a tabela não aceita.
        """
        rota, paginada, filtros = _TABELAS_APOIO[tabela]
        params: dict[str, Any] = {}
        for nome, valor in (
            ("texto", texto),
            ("id_categoria", id_categoria),
            ("codigo_artigo", codigo_artigo),
        ):
            if valor is None:
                continue
            if nome not in filtros:
                raise ValueError(f"A tabela '{tabela}' não aceita o filtro '{nome}'.")
            params[filtros[nome]] = valor
        for nome, valor in (("limit", limit), ("page", page)):
            if valor is None:
                continue
            if not paginada:
                raise ValueError(f"A tabela '{tabela}' não é paginada: não aceita '{nome}'.")
            params[nome] = valor
        response = await client.get(rota, params=params)
        if not paginada:
            return {"tabela": tabela, "itens": _dados(response, [])}
        pagina, por_pagina, tem_mais = _paginacao(response)
        return {
            "tabela": tabela,
            "itens": _dados(response, []),
            "pagina": pagina,
            "por_pagina": por_pagina,
            "tem_mais": tem_mais,
        }

    @mcp.tool()
    async def listar_fotos_ecoauto(
        tipo: Literal["process", "component"],
        id_registo: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as fotos de um processo ou de um componente EcoAuto, a foto
        principal primeiro (`GET /ecoauto/gallery/{type}/{id}`). Uma lista
        vazia quer dizer que não tem fotos. Exige o módulo EcoAuto (sem ele a
        API dá 403).

        Args:
            tipo: "process" (fotos do processo) ou "component" (fotos de um
                componente do processo).
            id_registo: ID do processo ("id" de `listar_processos_ecoauto`) ou
                do componente no processo ("components"[]."id" de
                `obter_desmantelamento_processo_ecoauto`).
            limit: resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "fotos": lista de {"id" (ID do anexo), "is_main", "watermark_id",
            "attachment" (nome, tipo, tamanho e localização do ficheiro),
            "created_at"}; "pagina", "por_pagina", "tem_mais".

        Erros:
            422 se o tipo não for "process" nem "component".
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        response = await client.get(f"/ecoauto/gallery/{tipo}/{id_registo}", params=params)
        pagina, por_pagina, tem_mais = _paginacao(response)
        return {
            "fotos": _dados(response, []),
            "pagina": pagina,
            "por_pagina": por_pagina,
            "tem_mais": tem_mais,
        }

    @mcp.tool()
    async def criar_foto_ecoauto(
        nome: str,
        conteudo_base64: str,
        ids_componentes: list[int],
        url_safe: bool = False,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Envia uma foto JPEG e associa-a a um ou mais componentes de processos
        EcoAuto (`POST /ecoauto/gallery/photos`). Para associar uma foto que já
        existe, usa `associar_fotos_ecoauto`. Por omissão (`confirm=False`) só
        simula e mostra o nome, o tamanho e os componentes; mostra-o ao
        utilizador e só depois repete com `confirm=True`. Remove-se com
        `eliminar_foto_ecoauto`, que só existe com as eliminações ativas. Exige
        o módulo EcoAuto (sem ele a API dá 403).

        Args:
            nome: nome da foto (ex. "para-choques-frente").
            conteudo_base64: imagem JPEG em base64, sem prefixo
                "data:...;base64,".
            ids_componentes: IDs dos componentes no processo que recebem a foto
                ("components"[]."id" de `obter_desmantelamento_processo_ecoauto`).
            url_safe: True se o base64 usar o alfabeto seguro para URL ("-" e "_").
            extra: campos opcionais com os nomes da API: "entity_type" ("C"
                cliente, "F" fornecedor, "R" outro, "T" todos), "entity_id",
                "category_id" (categoria de anexo).
            confirm: `False` (omissão) só simula; `True` envia a foto.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido" (com o tamanho em bytes,
            sem o conteúdo). Com `confirm=True`: "fotos" dos componentes
            indicados (formato de `listar_fotos_ecoauto`).

        Erros:
            `ValueError` se `conteudo_base64` não for base64 válido ou sem
            componentes. 422 se faltar um campo ou um componente não existir.
        """
        if not ids_componentes:
            raise ValueError("Indica pelo menos um ID em ids_componentes.")
        conteudo = _descodificar_base64(conteudo_base64, url_safe)
        corpo: dict[str, Any] = {
            "name": nome,
            "photo": conteudo_base64,
            "component_ids": ids_componentes,
        }
        if url_safe:
            corpo["url_safe"] = True
        mesclar_extra(corpo, extra)
        if not confirm:
            corpo_simulado = {k: v for k, v in corpo.items() if k != "photo"}
            corpo_simulado["photo"] = {"tamanho_bytes": len(conteudo)}
            return simular_escrita(
                f"enviar a foto '{nome}' ({len(conteudo)} bytes) para os componentes "
                f"EcoAuto {ids_componentes}",
                "POST", "/ecoauto/gallery/photos", corpo_simulado,
            )
        response = await client.post("/ecoauto/gallery/photos", json=corpo)
        return {"fotos": _dados(response, [])}

    @mcp.tool()
    async def associar_fotos_ecoauto(
        ids_anexos: list[int],
        ids_componentes: list[int],
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Associa fotos que já existem a um ou mais componentes de processos
        EcoAuto (`POST /ecoauto/gallery/photos/attach`), sem voltar a enviar o
        ficheiro. Para uma foto nova, usa `criar_foto_ecoauto`. Por omissão
        (`confirm=False`) só simula; mostra-o ao utilizador e só depois repete
        com `confirm=True`. Exige o módulo EcoAuto (sem ele a API dá 403).

        Args:
            ids_anexos: IDs das fotos ("id" de `listar_fotos_ecoauto`).
            ids_componentes: IDs dos componentes no processo que recebem as
                fotos ("components"[]."id" de
                `obter_desmantelamento_processo_ecoauto`).
            confirm: `False` (omissão) só simula; `True` associa.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`:
            "fotos" dos componentes indicados.

        Erros:
            `ValueError` se uma das listas vier vazia. 422 se um anexo ou
            componente não existir.
        """
        if not ids_anexos or not ids_componentes:
            raise ValueError("Indica pelo menos um ID em ids_anexos e em ids_componentes.")
        corpo: dict[str, Any] = {"attachment_ids": ids_anexos, "component_ids": ids_componentes}
        if not confirm:
            return simular_escrita(
                f"associar as fotos {ids_anexos} aos componentes EcoAuto {ids_componentes}",
                "POST", "/ecoauto/gallery/photos/attach", corpo,
            )
        response = await client.post("/ecoauto/gallery/photos/attach", json=corpo)
        return {"fotos": _dados(response, [])}

    async def eliminar_foto_ecoauto(
        tipo: Literal["process", "component"],
        id_anexo: int,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Remove uma foto da galeria EcoAuto de todos os processos ou
        componentes a que está associada e apaga o ficheiro quando deixa de
        estar em uso (`DELETE /ecoauto/gallery/{type}/photos/{attachment}`).
        Irreversível: por omissão (`confirm=False`) só simula; mostra-o ao
        utilizador e só depois repete com `confirm=True`. Exige o módulo
        EcoAuto (sem ele a API dá 403).

        Args:
            tipo: "process" (foto de processos) ou "component" (foto de
                componentes).
            id_anexo: ID da foto ("id" de `listar_fotos_ecoauto`).
            confirm: `False` (omissão) só simula; `True` elimina.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`:
            {"eliminado": true}.

        Erros:
            404 se a foto não existir.
        """
        rotulo = "processos" if tipo == "process" else "componentes"
        return await executar_eliminacao(
            client,
            acao="eliminar_foto_ecoauto",
            endpoint=f"/ecoauto/gallery/{tipo}/photos/{id_anexo}",
            descricao=f"remover a foto {id_anexo} de todos os {rotulo} EcoAuto a que está associada",
            confirm=confirm,
        )

    registar_tools_eliminacao(mcp, client, eliminar_foto_ecoauto)
