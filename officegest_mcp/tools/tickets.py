"""Tools MCP para o módulo Tickets (suporte) da API v2: listar, ler, criar,
responder, reencaminhar e gerir endereços. As escritas simulam por omissão.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from .. import audit
from ..client import OfficegestClient
from ._shared import mesclar_extra, simular_escrita, validar_data_iso

# Até este número de IDs (sem outros filtros), `listar_tickets` usa
# `GET /tickets/bulk-headers`; acima disso, `POST /tickets/list` (evita URLs
# demasiado longos).
_MAX_IDS_EM_QUERY = 100

_ROTAS_DETALHE = {
    "cabecalho": "",
    "conversa": "/page",
    "cronologia": "/timeline",
}


def _mascarar(destinatario: str) -> str:
    """Email para a auditoria sem o expor por inteiro: "jo***@empresa.pt"."""
    if "@" in destinatario:
        nome, dominio = destinatario.split("@", 1)
        return f"{nome[:2]}***@{dominio}"
    return f"***{destinatario[-3:]}"


def _validar_email(email: Any, campo: str) -> str:
    if not isinstance(email, str) or "@" not in email.strip():
        raise ValueError(f"{campo}: endereço de email inválido ({email!r}).")
    return email.strip()


def _normalizar_enderecos(
    enderecos: list[dict[str, Any]], tipo_por_omissao: str | None
) -> list[dict[str, Any]]:
    """Converte [{"email", "nome", "tipo"}] no formato da API
    ([{"email", "name", "type"}]), validando email e tipo."""
    resultado: list[dict[str, Any]] = []
    for i, endereco in enumerate(enderecos):
        if not isinstance(endereco, dict):
            raise ValueError(f"enderecos[{i}] tem de ser um objeto com 'email'.")
        email = _validar_email(endereco.get("email"), f"enderecos[{i}].email")
        tipo = endereco.get("tipo", endereco.get("type", tipo_por_omissao))
        if tipo not in ("to", "cc", "bcc"):
            raise ValueError(
                f"enderecos[{i}].tipo tem de ser 'to', 'cc' ou 'bcc'; recebido: {tipo!r}."
            )
        item: dict[str, Any] = {"email": email, "type": tipo}
        nome = endereco.get("nome", endereco.get("name"))
        if nome:
            item["name"] = nome
        resultado.append(item)
    return resultado


_TODOS_OPERADORES = frozenset(
    {"eq", "neq", "gt", "gte", "lt", "lte", "like", "ct", "nlike", "sw", "ew", "in", "nin"}
)
_OPERADORES_PRAZO = frozenset({"eq", "gte", "lte"})

# Filtros que a API aplica em `GET /tickets` / `POST /tickets/list`, com os
# operadores aceites. Os outros campos (ex. status_id, priority_id,
# topic_id, subject) não filtram: a API recusa-os ou devolve tudo.
_FILTROS_TICKETS: dict[str, frozenset[str]] = {
    "user_id": _TODOS_OPERADORES,
    "user_type": _TODOS_OPERADORES,
    "dept_id": _TODOS_OPERADORES,
    "assignee_id": _TODOS_OPERADORES,
    "subscription_id": _TODOS_OPERADORES,
    "status_type": frozenset({"eq"}),
    "created_at": _TODOS_OPERADORES,
    "sla_first_reply_due_at": _OPERADORES_PRAZO,
    "sla_resolution_due_at": _OPERADORES_PRAZO,
    "sla_next_update_due_at": _OPERADORES_PRAZO,
}


def _validar_extra_tickets(extra: dict[str, Any] | None) -> None:
    """Recusa em `extra` campos ou operadores que a listagem de tickets não
    aplica, em vez de deixar a pesquisa devolver tickets não filtrados."""
    if not extra:
        return
    aceites = ", ".join(sorted(_FILTROS_TICKETS))
    for campo, valor in extra.items():
        if campo not in _FILTROS_TICKETS:
            raise ValueError(
                f"listar_tickets não filtra por {campo!r}: a API só aceita "
                f"{aceites} (para o estado, usa tipo_estado; para IDs, "
                "ids_tickets). Para outros campos (ex. prioridade, assunto), "
                "lista e filtra os resultados."
            )
        if isinstance(valor, dict):
            invalidos = sorted(set(valor) - _FILTROS_TICKETS[campo])
            if invalidos:
                raise ValueError(
                    f"extra[{campo!r}]: operador(es) {invalidos} não aceite(s); "
                    f"usa {sorted(_FILTROS_TICKETS[campo])}."
                )


def _achatar_filtros(filtros: dict[str, Any]) -> dict[str, Any]:
    """{"user_id": {"eq": 5}} → {"filter[user_id][eq]": 5} (formato de query)."""
    params: dict[str, Any] = {}
    for campo, valor in filtros.items():
        if isinstance(valor, dict):
            for operador, v in valor.items():
                params[f"filter[{campo}][{operador}]"] = v
        else:
            params[f"filter[{campo}]"] = valor
    return params


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_tickets(
        tipo_estado: Literal["normal", "resolved", "hold", "closed"] | None = None,
        id_departamento: int | None = None,
        id_responsavel: int | None = None,
        tipo_entidade: str | None = None,
        id_entidade: int | None = None,
        id_subscricao: int | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        prazo_primeira_resposta_ate: str | None = None,
        prazo_resolucao_ate: str | None = None,
        prazo_atualizacao_ate: str | None = None,
        ids_tickets: list[int] | None = None,
        ordenar: str | None = None,
        limit: int | None = None,
        page: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Pesquisa tickets de suporte com filtros, em formato de cabeçalho
        (`GET /tickets`; `GET /tickets/bulk-headers` quando só indicas
        `ids_tickets`; `POST /tickets/list` com mais de 100 IDs). Usa-a para
        encontrar tickets por estado, departamento, responsável, entidade ou
        prazo de SLA, e para obter o ID interno ("id") que as outras tools
        de tickets exigem. Para a conversa completa de um ticket, usa
        `obter_ticket`. Exige o módulo Tickets no tenant (sem ele a API
        responde 403).

        Args:
            tipo_estado: tipo de estado: "normal" (em aberto), "resolved",
                "hold" (em espera) ou "closed".
            id_departamento: só tickets deste departamento (campo "dept_id"
                de um ticket).
            id_responsavel: só tickets atribuídos a este colaborador (ID
                interno, ver `procurar_colaboradores`).
            tipo_entidade: tipo da entidade do ticket: "C" = cliente, "R" =
                comercial; indica com `id_entidade`.
            id_entidade: ID interno da entidade (ex. "id" de
                `procurar_clientes`).
            id_subscricao: só tickets desta subscrição (campo
                "subscription_id").
            data_inicio: data de criação mínima, "AAAA-MM-DD".
            data_fim: data de criação máxima (inclusive), "AAAA-MM-DD".
            prazo_primeira_resposta_ate: só tickets cujo prazo de primeira
                resposta (SLA) termina até este momento, "AAAA-MM-DD
                HH:MM:SS".
            prazo_resolucao_ate: só tickets cujo prazo de resolução (SLA)
                termina até este momento, "AAAA-MM-DD HH:MM:SS".
            prazo_atualizacao_ate: só tickets cujo prazo da próxima
                atualização de estado (SLA) termina até este momento,
                "AAAA-MM-DD HH:MM:SS".
            ids_tickets: só estes tickets (IDs internos). Sozinho, devolve
                todos de uma vez, sem paginação.
            ordenar: campo de ordenação; prefixo "-" para descendente (ex.
                "-created_at", "sla_resolution_due_at").
            limit: resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.
            extra: outros filtros por campo e operador, ex.
                `{"assignee_id": {"neq": 5}}`. Só estes campos filtram:
                user_id, user_type, dept_id, assignee_id, subscription_id,
                created_at, sla_first_reply_due_at, sla_resolution_due_at,
                sla_next_update_due_at (estes 3 só eq/gte/lte). Outros (ex.
                status_id, priority_id, subject) são recusados.

        Returns:
            "tickets": lista com "id" (ID interno), "number" (número
            legível), "subject", "status"/"status_id", "priority"/
            "priority_id", "dept_id", "assignee_id", "user_type", "user_id",
            "created_at", "last_message_at" e campos "sla_*" (prazos,
            cumprimento, tempo restante). "pagina", "por_pagina", "tem_mais"
            (`None` quando a lista não é paginada).

        Erros:
            403 sem o módulo Tickets ou sem o privilégio de tickets.
        """
        filtros: dict[str, Any] = {}
        if tipo_estado is not None:
            filtros["status_type"] = {"eq": tipo_estado}
        if id_departamento is not None:
            filtros["dept_id"] = {"eq": id_departamento}
        if id_responsavel is not None:
            filtros["assignee_id"] = {"eq": id_responsavel}
        if tipo_entidade is not None:
            filtros["user_type"] = {"eq": tipo_entidade}
        if id_entidade is not None:
            filtros["user_id"] = {"eq": id_entidade}
        if id_subscricao is not None:
            filtros["subscription_id"] = {"eq": id_subscricao}
        criacao: dict[str, str] = {}
        if data_inicio is not None:
            validar_data_iso(data_inicio, "data_inicio")
            criacao["gte"] = data_inicio
        if data_fim is not None:
            validar_data_iso(data_fim, "data_fim")
            criacao["lte"] = data_fim
        if criacao:
            filtros["created_at"] = criacao
        if prazo_primeira_resposta_ate is not None:
            filtros["sla_first_reply_due_at"] = {"lte": prazo_primeira_resposta_ate}
        if prazo_resolucao_ate is not None:
            filtros["sla_resolution_due_at"] = {"lte": prazo_resolucao_ate}
        if prazo_atualizacao_ate is not None:
            filtros["sla_next_update_due_at"] = {"lte": prazo_atualizacao_ate}
        _validar_extra_tickets(extra)
        mesclar_extra(filtros, extra)

        ids = list(ids_tickets or [])
        so_ids = bool(ids) and not filtros and ordenar is None and limit is None and page is None
        if so_ids and len(ids) <= _MAX_IDS_EM_QUERY:
            response = await client.get("/tickets/bulk-headers", params={"ids[]": ids})
            return {
                "tickets": response.get("data", []),
                "pagina": None,
                "por_pagina": None,
                "tem_mais": None,
            }

        geral: dict[str, Any] = {}
        if ids:
            geral["ids"] = ",".join(str(i) for i in ids)
        if ordenar is not None:
            geral["sort"] = ordenar
        if limit is not None:
            geral["limit"] = limit
        if page is not None:
            geral["page"] = page

        if len(ids) > _MAX_IDS_EM_QUERY:
            corpo = dict(geral)
            if filtros:
                corpo["filter"] = filtros
            response = await client.post("/tickets/list", json=corpo) or {}
        else:
            response = await client.get("/tickets", params={**geral, **_achatar_filtros(filtros)})
        meta = response.get("meta", {})
        return {
            "tickets": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_ticket(
        id_ticket: int,
        detalhe: Literal["cabecalho", "conversa", "cronologia"] = "cabecalho",
    ) -> dict[str, Any]:
        """Lê um ticket de suporte (`GET /tickets/{id}`, `GET
        /tickets/{id}/page` ou `GET /tickets/{id}/timeline`). "cabecalho"
        devolve o estado, a prioridade e os prazos de SLA; "conversa", todas
        as mensagens com os anexos; "cronologia", mensagens e notas internas
        por ordem cronológica. Para procurar tickets, usa `listar_tickets`.
        Exige o módulo Tickets no tenant (sem ele a API responde 403).

        Args:
            id_ticket: ID interno do ticket (campo "id" de
                `listar_tickets`), não o número legível ("number").
            detalhe: "cabecalho" (omissão), "conversa" ou "cronologia".

        Returns:
            {"ticket": dados do ticket}: sempre "id", "number", "subject",
            "status_id", "priority_id", "assignee_id", "dept_id". Com
            "conversa", também "posts" (mensagens com anexos) e "tasks"; com
            "cronologia", "timeline" (mensagens e notas); com "cabecalho",
            "status", "priority" e os campos "sla_*".

        Erros:
            404 se o ticket não existir; 403 sem o módulo Tickets.
        """
        response = await client.get(f"/tickets/{id_ticket}{_ROTAS_DETALHE[detalhe]}")
        return {"ticket": response.get("data", {})}

    @mcp.tool()
    async def criar_ticket(
        id_departamento: int,
        assunto: str,
        mensagem: str,
        enderecos: list[dict[str, Any]],
        tipo_entidade: str | None = None,
        id_entidade: int | None = None,
        id_prioridade: int | None = None,
        id_estado: int | None = None,
        id_responsavel: int | None = None,
        enviar_email: bool = False,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Abre um ticket de suporte com a mensagem inicial e os endereços de
        email (`POST /tickets`). A API não elimina tickets: por omissão
        (`confirm=False`) só simula; mostra o pedido ao utilizador e só
        depois repete com `confirm=True`. Com `enviar_email=True`, a
        mensagem inicial segue por email para os endereços do ticket (envio
        irreversível); indica-o só quando o utilizador o pedir. Para
        responder num ticket existente, usa `enviar_resposta_ticket`. Exige
        o módulo Tickets no tenant (sem ele a API responde 403).

        Args:
            id_departamento: ID do departamento (campo "dept_id" de um
                ticket); o departamento tem de ter um email configurado.
            assunto: assunto do ticket (até 255 caracteres).
            mensagem: texto da mensagem inicial.
            enderecos: pelo menos um endereço, ex. `[{"email":
                "cliente@example.com", "nome": "Cliente", "tipo": "to"}]`;
                "tipo" é "to" (omissão), "cc" ou "bcc".
            tipo_entidade: "C" = cliente, "R" = comercial; indica com
                `id_entidade`.
            id_entidade: ID interno da entidade (ex. "id" de
                `procurar_clientes`); indica com `tipo_entidade`.
            id_prioridade: ID da prioridade (campo "priority_id" de um
                ticket); omitido = a do tenant.
            id_estado: ID do estado inicial (campo "status_id"); omitido =
                o do tenant.
            id_responsavel: colaborador responsável (ID interno, ver
                `procurar_colaboradores`).
            enviar_email: `False` (omissão) só regista o ticket; `True`
                envia a mensagem inicial por email.
            extra: outros campos da API, ex. `{"topic_id": 3,
                "subscription_id": 10, "campaign_code": "X",
                "business_opportunity_id": 7}`.
            confirm: `False` (omissão) só simula; `True` cria o ticket.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`:
            "ticket_id" (ID interno), "post_id", "number" (número legível),
            "subject".

        Erros:
            422 se faltar um campo ou o departamento não tiver email
            configurado; `ValueError` se `enderecos` vier vazio ou inválido.
        """
        if not enderecos:
            raise ValueError("Indica pelo menos um endereço de email em enderecos.")
        if (tipo_entidade is None) != (id_entidade is None):
            raise ValueError("Indica tipo_entidade e id_entidade juntos (ou nenhum).")
        dados: dict[str, Any] = {
            "dept_id": id_departamento,
            "subject": assunto,
            "body": mensagem,
            "addresses": _normalizar_enderecos(enderecos, "to"),
            "send_email": enviar_email,
        }
        if tipo_entidade is not None:
            dados["user_type"] = tipo_entidade
            dados["user_id"] = id_entidade
        if id_prioridade is not None:
            dados["priority_id"] = id_prioridade
        if id_estado is not None:
            dados["status_id"] = id_estado
        if id_responsavel is not None:
            dados["assignee_id"] = id_responsavel
        mesclar_extra(dados, extra)
        if not confirm:
            descricao = "criar um ticket de suporte"
            if enviar_email:
                descricao += " e enviar a mensagem inicial por email"
            return simular_escrita(descricao, "POST", "/tickets", dados)
        response = await client.post("/tickets", json=dados)
        data = (response or {}).get("data", {})
        audit.registar(
            "criar_ticket",
            utilizador_id=client.user_id,
            detalhe={
                "ticket_id": data.get("ticket_id"),
                "enviar_email": enviar_email,
                "destinatarios": [_mascarar(e["email"]) for e in dados["addresses"]],
            },
        )
        return data

    @mcp.tool()
    async def atualizar_ticket(
        id_ticket: int,
        assunto: str | None = None,
        id_estado: int | None = None,
        id_prioridade: int | None = None,
        id_responsavel: int | None = None,
        id_departamento: int | None = None,
        tipo_entidade: str | None = None,
        id_entidade: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Altera campos de um ticket de suporte — estado, prioridade,
        responsável, departamento, assunto ou entidade (`PATCH
        /tickets/{id}`). Só muda os campos indicados e aplica-se logo, sem
        enviar email. Para acrescentar destinatários, usa
        `adicionar_enderecos_ticket`. Exige o módulo Tickets no tenant (sem
        ele a API responde 403).

        Args:
            id_ticket: ID interno do ticket (campo "id" de
                `listar_tickets`).
            assunto: novo assunto (até 255 caracteres).
            id_estado: ID do novo estado (campo "status_id" de um ticket).
            id_prioridade: ID da nova prioridade (campo "priority_id").
            id_responsavel: colaborador a quem atribuir (ID interno, ver
                `procurar_colaboradores`).
            id_departamento: ID do novo departamento (campo "dept_id").
            tipo_entidade: "C" = cliente, "R" = comercial; indica com
                `id_entidade`.
            id_entidade: ID interno da entidade; indica com `tipo_entidade`.
            extra: outros campos da API, ex. `{"topic_id": 3}`.

        Returns:
            {"ticket": cabeçalho atualizado, mesmo formato de `obter_ticket`
            com "cabecalho"}.

        Erros:
            404 se o ticket não existir; `ValueError` sem nenhum campo a
            alterar ou com só um de `tipo_entidade`/`id_entidade`.
        """
        if (tipo_entidade is None) != (id_entidade is None):
            raise ValueError("Indica tipo_entidade e id_entidade juntos (ou nenhum).")
        dados: dict[str, Any] = {}
        if assunto is not None:
            dados["subject"] = assunto
        if id_estado is not None:
            dados["status_id"] = id_estado
        if id_prioridade is not None:
            dados["priority_id"] = id_prioridade
        if id_responsavel is not None:
            dados["assignee_id"] = id_responsavel
        if id_departamento is not None:
            dados["dept_id"] = id_departamento
        if tipo_entidade is not None:
            dados["user_type"] = tipo_entidade
            dados["user_id"] = id_entidade
        mesclar_extra(dados, extra)
        if not dados:
            raise ValueError("Indica pelo menos um campo a alterar.")
        response = await client.patch(f"/tickets/{id_ticket}", json=dados)
        return {"ticket": (response or {}).get("data", {})}

    @mcp.tool()
    async def adicionar_enderecos_ticket(
        id_ticket: int,
        enderecos: list[dict[str, Any]],
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Acrescenta endereços de email (para, cc, bcc) a um ticket de
        suporte (`PATCH /tickets/{id}/addresses`). Não envia nada, mas as
        respostas seguintes enviadas por email chegam também a estes
        endereços. Só acrescenta: a API não substitui nem remove endereços,
        por isso por omissão (`confirm=False`) só simula. Exige o módulo
        Tickets no tenant (sem ele a API responde 403).

        Args:
            id_ticket: ID interno do ticket (campo "id" de
                `listar_tickets`).
            enderecos: endereços a acrescentar, ex. `[{"email":
                "cliente@example.com", "nome": "Cliente", "tipo": "cc"}]`;
                "tipo" é obrigatório: "to", "cc" ou "bcc".
            confirm: `False` (omissão) só simula; `True` acrescenta.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`:
            {"enderecos": lista de {"ticket_id", "type", "email", "name"}
            acrescentados}.

        Erros:
            404 se o ticket não existir; `ValueError` se `enderecos` vier
            vazio ou com email/tipo inválido.
        """
        if not enderecos:
            raise ValueError("Indica pelo menos um endereço em enderecos.")
        dados = {"addresses": _normalizar_enderecos(enderecos, None)}
        if not confirm:
            return simular_escrita(
                f"acrescentar {len(dados['addresses'])} endereço(s) ao ticket {id_ticket}, "
                "sem forma de os remover depois",
                "PATCH", f"/tickets/{id_ticket}/addresses", dados,
            )
        response = await client.patch(f"/tickets/{id_ticket}/addresses", json=dados)
        return {"enderecos": (response or {}).get("data", [])}

    @mcp.tool()
    async def adicionar_nota_ticket(
        id_ticket: int,
        nota: str,
        id_colaborador: int | None = None,
        autor: str | None = None,
    ) -> dict[str, Any]:
        """Acrescenta uma nota interna a um ticket de suporte (`POST
        /tickets/{id}/notes`): fica só para a equipa, não é enviada ao
        cliente. Para uma resposta na conversa do ticket, usa
        `enviar_resposta_ticket`. Exige o módulo Tickets no tenant (sem ele
        a API responde 403).

        Args:
            id_ticket: ID interno do ticket (campo "id" de
                `listar_tickets`).
            nota: texto da nota interna.
            id_colaborador: colaborador autor da nota (ID interno, ver
                `procurar_colaboradores`).
            autor: nome a mostrar como autor (até 127 caracteres); omitido
                = "SYSTEM".

        Returns:
            "note_id" (ID da nota criada) e "ticket_id".

        Erros:
            404 se o ticket não existir.
        """
        dados: dict[str, Any] = {"body": nota}
        if id_colaborador is not None:
            dados["user_id"] = id_colaborador
        if autor is not None:
            dados["poster"] = autor
        response = await client.post(f"/tickets/{id_ticket}/notes", json=dados)
        return (response or {}).get("data", {})

    @mcp.tool()
    async def enviar_resposta_ticket(
        id_ticket: int,
        mensagem: str,
        enviar_email: bool = False,
        tipo: Literal["staff", "user"] = "staff",
        autor: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Acrescenta uma resposta à conversa de um ticket de suporte (`POST
        /tickets/{id}/replies`) e, com `enviar_email=True`, envia-a por email
        aos endereços do ticket (irreversível). A API não apaga respostas:
        por omissão (`confirm=False`) só simula; mostra o texto e se segue
        por email ao utilizador e só depois repete com `confirm=True`. Para uma
        nota só da equipa, usa `adicionar_nota_ticket`. Exige o módulo
        Tickets no tenant (sem ele a API responde 403).

        Args:
            id_ticket: ID interno do ticket (campo "id" de
                `listar_tickets`).
            mensagem: texto da resposta.
            enviar_email: `False` (omissão) só regista a resposta; `True`
                envia-a também por email aos endereços do ticket.
            tipo: "staff" (omissão) = resposta da empresa; "user" = mensagem
                do cliente (ex. recebida por telefone).
            autor: nome a mostrar como autor (até 127 caracteres).
            confirm: `False` (omissão) só simula; `True` regista a resposta.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`:
            "post_id" (ID da resposta) e "ticket_id".

        Erros:
            404 se o ticket não existir; 422 se faltar a mensagem.
        """
        dados: dict[str, Any] = {"body": mensagem, "type": tipo, "send_email": enviar_email}
        if autor is not None:
            dados["poster"] = autor
        endpoint = f"/tickets/{id_ticket}/replies"
        if not confirm:
            descricao = f"responder no ticket {id_ticket}"
            if enviar_email:
                descricao += " e enviar a resposta por email aos endereços do ticket"
            return simular_escrita(descricao, "POST", endpoint, dados)
        response = await client.post(endpoint, json=dados)
        data = (response or {}).get("data", {})
        audit.registar(
            "enviar_resposta_ticket",
            utilizador_id=client.user_id,
            detalhe={
                "ticket_id": id_ticket,
                "post_id": data.get("post_id"),
                "enviar_email": enviar_email,
                "caracteres": len(mensagem),
            },
        )
        return data

    @mcp.tool()
    async def enviar_reencaminhamento_ticket(
        id_ticket: int,
        emails: list[str],
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Reencaminha um ticket de suporte por email para um ou mais
        endereços (`POST /tickets/{id}/forward`), ex. para um fornecedor ou
        um responsável fora da equipa. Envio irreversível para fora do
        Officegest: por omissão (`confirm=False`) só simula; mostra os
        destinatários ao utilizador e só depois repete com `confirm=True`.
        A API responde com sucesso mesmo quando falha para alguns
        endereços: vê "falhados". Exige o módulo Tickets no tenant (sem ele
        a API responde 403).

        Args:
            id_ticket: ID interno do ticket (campo "id" de
                `listar_tickets`).
            emails: endereços de destino, ex. `["responsavel@example.com"]`.
            confirm: `False` (omissão) só simula; `True` envia.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`:
            "id_ticket", "enviados" e "falhados" (listas de endereços).

        Erros:
            404 se o ticket não existir; 422 ou `ValueError` com um email
            inválido ou sem emails.
        """
        if not emails:
            raise ValueError("Indica pelo menos um endereço de email em emails.")
        destinos = [_validar_email(e, f"emails[{i}]") for i, e in enumerate(emails)]
        dados = {"addresses": destinos}
        endpoint = f"/tickets/{id_ticket}/forward"
        if not confirm:
            return simular_escrita(
                f"reencaminhar o ticket {id_ticket} por email para {', '.join(destinos)}",
                "POST",
                endpoint,
                dados,
            )
        response = await client.post(endpoint, json=dados)
        data = (response or {}).get("data") or {}
        enviados = data.get("success", [])
        falhados = data.get("failed", [])
        audit.registar(
            "enviar_reencaminhamento_ticket",
            utilizador_id=client.user_id,
            detalhe={
                "ticket_id": id_ticket,
                "destinatarios": [_mascarar(e) for e in destinos],
                "falhados": len(falhados),
            },
        )
        return {"id_ticket": id_ticket, "enviados": enviados, "falhados": falhados}

    @mcp.tool()
    async def gerar_link_publico_ticket(
        id_ticket: int,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Gera um link público para ver um ticket de suporte fora do
        Officegest, sem autenticação (`POST /tickets/{id}/public-link`).
        Qualquer pessoa com o link vê o ticket e a API não tem forma de o
        revogar: por omissão (`confirm=False`) só simula; confirma com o
        utilizador e só depois repete com `confirm=True`. Exige o módulo
        Tickets no tenant (sem ele a API responde 403).

        Args:
            id_ticket: ID interno do ticket (campo "id" de
                `listar_tickets`).
            confirm: `False` (omissão) só simula; `True` gera o link.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`:
            "id_ticket" e "link".

        Erros:
            404 se o ticket não existir; 503 se o endereço público dos
            tickets não estiver configurado no tenant.
        """
        endpoint = f"/tickets/{id_ticket}/public-link"
        if not confirm:
            return simular_escrita(
                f"gerar um link público (sem autenticação) para o ticket {id_ticket}",
                "POST",
                endpoint,
                {},
            )
        response = await client.post(endpoint)
        data = (response or {}).get("data") or {}
        audit.registar(
            "gerar_link_publico_ticket",
            utilizador_id=client.user_id,
            detalhe={"ticket_id": id_ticket},
        )
        return {"id_ticket": id_ticket, "link": data.get("link")}

    @mcp.tool()
    async def atualizar_tickets_email(
        id_conta: int | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Importa já os emails novos das contas de email configuradas no
        módulo, criando os tickets correspondentes (`POST /tickets/sync` ou
        `POST /tickets/sync/{id_conta}`). Normalmente o Officegest faz isto
        sozinho: usa-a só quando o utilizador pedir. Pode disparar as
        respostas automáticas configuradas no tenant; por omissão
        (`confirm=False`) só simula e só depois repete com `confirm=True`.
        Exige o módulo Tickets no tenant (sem ele a API responde 403).

        Args:
            id_conta: ID da conta de email a sincronizar (configuração do
                módulo Tickets); omitido = todas as contas.
            confirm: `False` (omissão) só simula; `True` sincroniza.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`:
            "sincronizado" (`True`) e "id_conta". Para ver os tickets
            importados, usa `listar_tickets`.

        Erros:
            503 se não for possível ler as contas de email nesse momento
            (tenta mais tarde).
        """
        endpoint = "/tickets/sync" if id_conta is None else f"/tickets/sync/{id_conta}"
        if not confirm:
            alvo = "todas as contas" if id_conta is None else f"a conta {id_conta}"
            return simular_escrita(
                f"importar os emails novos de {alvo} como tickets", "POST", endpoint, {}
            )
        await client.post(endpoint)
        audit.registar(
            "atualizar_tickets_email",
            utilizador_id=client.user_id,
            detalhe={"id_conta": id_conta},
        )
        return {"sincronizado": True, "id_conta": id_conta}
