"""Tools MCP para o módulo RWM (devoluções e garantias) da API v2
(`rwm/processes`).

Fonte: especificação OpenAPI pública oficial; no ambiente de testes o
módulo RWM não está ativo (`403`), por isso tudo segue o manual.

Notas internas:
- `POST /rwm/processes/{process}` e `PATCH /rwm/processes/{process}` são a
  mesma operação (só altera `reference_nc`); a tool usa o `PATCH`.
- Não há rota para eliminar processos: criar simula por omissão.
- A alteração da referência da nota de crédito aplica-se logo (volta a
  poder ser escrita).
- Os campos obrigatórios condicionais da criação (cliente/fornecedor,
  devolução/garantia) são verificados antes de simular, para a simulação
  mostrar um pedido que a API aceita.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import mesclar_extra, simular_escrita, validar_data_iso


def _dados(response: Any) -> Any:
    if isinstance(response, dict) and "data" in response:
        return response["data"]
    return response


def _sem_nulos(**valores: Any) -> dict[str, Any]:
    return {k: v for k, v in valores.items() if v is not None}


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_processos_rwm(
        tipo_entidade: Literal["C", "F"] | None = None,
        tipo: Literal["R", "W"] | None = None,
        id_estado: int | None = None,
        id_cliente: int | None = None,
        id_fornecedor: int | None = None,
        referencia: str | None = None,
        matricula: str | None = None,
        id_motivo: int | None = None,
        origem: Literal["user", "api"] | None = None,
        data_registo_inicio: str | None = None,
        data_registo_fim: str | None = None,
        ordenar_por: str | None = None,
        sentido: Literal["asc", "desc"] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista processos de devolução e de garantia (RWM) de clientes e de
        fornecedores, com filtros e paginação (`GET /rwm/processes`). Usa para
        "que garantias estão abertas?" ou "que devoluções tem este cliente?";
        para um processo concreto, usa `obter_processo_rwm`. Exige o módulo
        RWM.

        Só aparecem os tipos de entidade que as permissões do utilizador
        deixam ver; sem permissão para todas as séries, os processos de
        clientes com documento de origem noutras séries ficam de fora.

        Args:
            tipo_entidade: "C" processos de clientes, "F" de fornecedores.
            tipo: "R" devolução, "W" garantia.
            id_estado: ID do estado do processo (campo "status_id" de outro
                processo).
            id_cliente: ID interno do cliente (ver `procurar_clientes`).
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            referencia: código do artigo ou parte dele (pesquisa "contém").
            matricula: matrícula da viatura ou parte dela (pesquisa
                "contém").
            id_motivo: ID do motivo de devolução (campo "reason_id").
            origem: canal de criação, "user" (no Officegest) ou "api".
            data_registo_inicio: data de registo mínima, "AAAA-MM-DD".
            data_registo_fim: data de registo máxima, "AAAA-MM-DD".
            ordenar_por: campo de ordenação, ex. "created_at".
            sentido: "asc" ou "desc".
            limit: resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "processos": lista com "id", "entity_type", "type", "status_id",
            "status_description", "customer_id"/"supplier_id",
            "entity_name", "reference", "article_description",
            "reference_nc", "reason_description", "plate", "quantity",
            "quantity_accepted", "quantity_refused", "created_at".
            "pagina", "por_pagina", "tem_mais".

        Erros:
            403 se o módulo RWM não estiver ativo ou faltar a permissão de
            ver processos; 422 com filtros inválidos.
        """
        for valor, nome in (
            (data_registo_inicio, "data_registo_inicio"),
            (data_registo_fim, "data_registo_fim"),
        ):
            if valor is not None:
                validar_data_iso(valor, nome)
        params = _sem_nulos(
            entity_type=tipo_entidade,
            type=tipo,
            status_id=id_estado,
            customer_id=id_cliente,
            supplier_id=id_fornecedor,
            reason_id=id_motivo,
            origin=origem,
            order=ordenar_por,
            sorder=None if sentido is None else sentido.upper(),
            limit=limit,
            page=page,
        )
        if referencia is not None:
            params["filter[reference][like]"] = referencia
        if matricula is not None:
            params["filter[plate][like]"] = matricula
        if data_registo_inicio is not None:
            params["filter[created_at][gte]"] = data_registo_inicio
        if data_registo_fim is not None:
            params["filter[created_at][lte]"] = data_registo_fim
        response = await client.get("/rwm/processes", params=params)
        meta = response.get("meta", {}) if isinstance(response, dict) else {}
        return {
            "processos": _dados(response) or [],
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_processo_rwm(id_processo: int) -> dict[str, Any]:
        """Detalhe de um processo de devolução ou garantia (RWM): entidade,
        artigo, documento de origem, quantidades aceites e recusadas, estado
        e, nas garantias, viatura, datas e quilómetros (`GET
        /rwm/processes/{process}`). Exige o módulo RWM.

        Args:
            id_processo: ID do processo (campo "id" de
                `listar_processos_rwm`).

        Returns:
            {"processo": {"id", "entity_type", "type", "status_id",
            "status_description", "customer_id", "supplier_id",
            "entity_name", "reference", "reference_nc", "reason_id",
            "plate", "damage", "installation_date", "fault_date",
            "document_type", "document_number", "document_line", "quantity",
            "quantity_accepted", "quantity_refused", "selling_price",
            "origin", "created_at", "updated_at"}}.

        Erros:
            404 se o processo não existir ou for de um cliente com documento
            de origem numa série que o utilizador não pode ver.
        """
        response = await client.get(f"/rwm/processes/{id_processo}")
        return {"processo": _dados(response)}

    @mcp.tool()
    async def criar_processo_rwm(
        tipo_entidade: Literal["C", "F"],
        tipo: Literal["R", "W"],
        referencia: str,
        id_cliente: int | None = None,
        id_fornecedor: int | None = None,
        quantidade: float | None = None,
        preco_venda: float | None = None,
        id_motivo: int | None = None,
        data_instalacao: str | None = None,
        data_avaria: str | None = None,
        dano: str | None = None,
        matricula: str | None = None,
        kms_percorridos: int | None = None,
        kms_atuais: int | None = None,
        observacoes: str | None = None,
        tipo_documento: str | None = None,
        numero_documento: int | None = None,
        linha_documento: int | None = None,
        referencia_nota_credito: str | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Abre um processo de devolução (R) ou de garantia (W) de um artigo,
        para um cliente (C) ou para um fornecedor (F) (`POST /rwm/processes`).
        Por omissão SÓ SIMULA: mostra o pedido; repete com confirm=True depois
        de o utilizador confirmar. A API não permite eliminar processos. O
        estado inicial é o definido como inicial para o tipo de entidade.
        Exige o módulo RWM.

        Obrigatórios conforme o caso (verificados antes de enviar): cliente
        → `id_cliente` e `quantidade` (sem `id_fornecedor`); fornecedor →
        `id_fornecedor` e `preco_venda` (sem `id_cliente`; quantidade omitida
        = 1); devolução → `id_motivo`; garantia → `data_instalacao`,
        `data_avaria` e `dano`.

        Args:
            tipo_entidade: "C" processo de cliente, "F" de fornecedor.
            tipo: "R" devolução, "W" garantia.
            referencia: código do artigo (ver `procurar_artigos`), até 30
                caracteres.
            id_cliente: ID interno do cliente (ver `procurar_clientes`); só
                com tipo_entidade "C".
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`); só com tipo_entidade "F".
            quantidade: quantidade devolvida ou em garantia.
            preco_venda: preço unitário; 0 usa o preço da linha do documento
                de origem.
            id_motivo: ID do motivo da devolução (campo "reason_id" de um
                processo existente ou indicado pelo utilizador).
            data_instalacao: data de instalação do artigo, "AAAA-MM-DD".
            data_avaria: data da avaria, "AAAA-MM-DD".
            dano: descrição da avaria ou dano, até 255 caracteres.
            matricula: matrícula da viatura (garantias), até 15 caracteres.
            kms_percorridos: quilómetros desde a instalação (garantias).
            kms_atuais: quilometragem atual da viatura (garantias).
            observacoes: observações da garantia.
            tipo_documento: tipo do documento de origem, ex. "FR" (ver
                `listar_tipos_documento`).
            numero_documento: número do documento de origem.
            linha_documento: número da linha no documento de origem.
            referencia_nota_credito: referência da nota de crédito, até 63
                caracteres.
            extra: outros campos do corpo da API, com os nomes da API.
            confirm: False (omissão) só simula; True cria o processo.

        Returns:
            Simulação: {"simulacao", "aviso", "pedido"}. Com confirm=True:
            {"processo": processo criado, com "id", "status_id" e
            "status_description"}.

        Erros:
            409 se não houver estado inicial configurado para o tipo de
            entidade; 422 com dados inválidos ou documento de origem numa
            série que o utilizador não pode usar.
        """
        if tipo_entidade == "C":
            if id_cliente is None or quantidade is None:
                raise ValueError("Num processo de cliente, id_cliente e quantidade são obrigatórios.")
            if id_fornecedor is not None:
                raise ValueError("Num processo de cliente, não indiques id_fornecedor.")
        else:
            if id_fornecedor is None or preco_venda is None:
                raise ValueError(
                    "Num processo de fornecedor, id_fornecedor e preco_venda são obrigatórios "
                    "(0 usa o preço da linha do documento de origem)."
                )
            if id_cliente is not None:
                raise ValueError("Num processo de fornecedor, não indiques id_cliente.")
        if tipo == "R" and id_motivo is None:
            raise ValueError("Numa devolução, id_motivo é obrigatório.")
        if tipo == "W" and (data_instalacao is None or data_avaria is None or not dano):
            raise ValueError("Numa garantia, data_instalacao, data_avaria e dano são obrigatórios.")
        for valor, nome in ((data_instalacao, "data_instalacao"), (data_avaria, "data_avaria")):
            if valor is not None:
                validar_data_iso(valor, nome)

        dados = _sem_nulos(
            entity_type=tipo_entidade,
            type=tipo,
            reference=referencia,
            customer_id=id_cliente,
            supplier_id=id_fornecedor,
            quantity=quantidade,
            selling_price=preco_venda,
            reason_id=id_motivo,
            installation_date=data_instalacao,
            fault_date=data_avaria,
            damage=dano,
            plate=matricula,
            kms_traveled=kms_percorridos,
            kms_current=kms_atuais,
            observations=observacoes,
            document_type=tipo_documento,
            document_number=numero_documento,
            document_line=linha_documento,
            reference_nc=referencia_nota_credito,
        )
        mesclar_extra(dados, extra)

        if not confirm:
            return simular_escrita(
                f"abrir um processo de {'devolução' if tipo == 'R' else 'garantia'} do artigo "
                f"{referencia} para o {'cliente' if tipo_entidade == 'C' else 'fornecedor'} "
                f"{id_cliente if tipo_entidade == 'C' else id_fornecedor}, sem forma de o "
                "eliminar depois",
                "POST", "/rwm/processes", dados,
            )

        response = await client.post("/rwm/processes", json=dados)
        return {"processo": _dados(response)}

    @mcp.tool()
    async def atualizar_processo_rwm(
        id_processo: int,
        referencia_nota_credito: str,
    ) -> dict[str, Any]:
        """Altera a referência da nota de crédito de um processo de devolução
        ou garantia (RWM), o único campo editável (`PATCH
        /rwm/processes/{process}`; a API aceita o mesmo pedido em `POST
        /rwm/processes/{process}`). Aplica-se logo; pode voltar a ser
        alterada. O estado e os anexos do processo não mudam por aqui. Exige
        o módulo RWM.

        Args:
            id_processo: ID do processo (campo "id" de
                `listar_processos_rwm`).
            referencia_nota_credito: nova referência da nota de crédito, ex.
                "NC 2026/114", até 63 caracteres.

        Returns:
            {"processo": processo com a referência atualizada}.

        Erros:
            404 se o processo não existir; 422 com mais de 63 caracteres.
        """
        response = await client.patch(
            f"/rwm/processes/{id_processo}",
            json={"reference_nc": referencia_nota_credito},
        )
        return {"processo": _dados(response)}
