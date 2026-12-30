"""Tools MCP para a Oficina (`workshop`): viaturas, marcações, ordens de
serviço e os seus tempos, materiais, checklists, anexos e imagens.
"""

from __future__ import annotations

import base64
import re
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import (
    executar_eliminacao,
    mesclar_extra,
    nao_encontrado,
    obter_ou_404,
    registar_tools_eliminacao,
    resolver_numero_os,
    simular_escrita,
    validar_data_iso,
    validar_hora_hhmm,
)
from ..errors import OfficegestAPIError, OfficegestError, OfficegestNotFoundError

# `listar_artigos_aplicados_viatura`: códigos de OS fechadas assumidos por
# omissão (os do ambiente de testes; não há na API um campo que diga que
# estado é "faturada"/"anulada", e os códigos variam por empresa) e o máximo
# de OS detalhadas, uma por pedido.
_ESTADOS_OS_FECHADAS = ("FAC", "ANU", "ENT", "RAS")
_MAXIMO_OS_ABERTAS_DETALHADAS = 20


def _validar_data_hora_marcacao(valor: str, nome_campo: str) -> None:
    """Valida "AAAA-MM-DD HH:MM" (sem segundos), o formato que
    `POST /workshop/appointments` aceita, antes de qualquer pedido."""
    data, _, hora = valor.partition(" ")
    try:
        validar_data_iso(data, nome_campo)
        validar_hora_hhmm(hora, nome_campo)
    except ValueError:
        raise ValueError(
            f"{nome_campo} deve estar no formato 'AAAA-MM-DD HH:MM' (data real, "
            f"hora 00:00-23:59, sem segundos); recebido: {valor!r}."
        ) from None


def _filtros_monitor(
    numero_os: int | None,
    data_inicio: str | None,
    data_fim: str | None,
    entrega_prevista_inicio: str | None = None,
    entrega_prevista_fim: str | None = None,
    nome_cliente: str | None = None,
) -> dict[str, Any]:
    """Filtros comuns aos dois monitores: número interno da OS, intervalo
    de datas da OS, intervalo da data de entrega prevista e parte do nome
    de faturação."""
    params: dict[str, Any] = {}
    if numero_os is not None:
        params["num"] = numero_os
    for valor, nome, chave in (
        (data_inicio, "data_inicio", "filter[date][gte]"),
        (data_fim, "data_fim", "filter[date][lte]"),
        (entrega_prevista_inicio, "entrega_prevista_inicio",
         "filter[expected_delivery_date][gte]"),
        (entrega_prevista_fim, "entrega_prevista_fim", "filter[expected_delivery_date][lte]"),
    ):
        if valor is not None:
            validar_data_iso(valor, nome)
            params[chave] = valor
    if nome_cliente is not None:
        params["filter[invoice_name][ct]"] = nome_cliente
    return params


def _recusar_campos_ignorados(extra: dict[str, Any] | None, ignorados: dict[str, str]) -> None:
    """`ValueError` se `extra` trouxer campos que a API descarta em silêncio
    nesta rota (a resposta seria de sucesso sem o campo gravado)."""
    if not extra:
        return
    mensagens = [mensagem for campo, mensagem in ignorados.items() if campo in extra]
    if mensagens:
        raise ValueError(" ".join(mensagens))


_IGNORADOS_CRIAR_VIATURA = {
    "description": (
        "A API ignora 'description' ao registar uma viatura: a descrição é gerada "
        "a partir da marca, modelo e versão (indica brand_id, model_id e version_id)."
    ),
    "km_counter": (
        "A API ignora 'km_counter' ao registar uma viatura (fica a 0): os km ficam "
        "registados ao abrir uma Ordem de Serviço (quilometros em criar_ordem_servico)."
    ),
}

# Campos do cabeçalho da OS que só a alteração aceita.
_IGNORADOS_CRIAR_OS = {
    campo: (
        f"A API ignora '{campo}' ao criar a Ordem de Serviço: define-o a seguir com "
        "atualizar_ordem_servico."
    )
    for campo in ("mechanic_id", "seller_id", "employee_id", "mechanic_observations")
}

_IGNORADOS_INTERVENCAO = {
    "department_id": (
        "A API não guarda 'department_id' nas intervenções do catálogo (nem ao "
        "criar nem ao alterar): o campo seria ignorado."
    ),
}

# Campos que `PATCH /workshop/service-orders/{numero}` grava; os outros são
# descartados sem erro.
_CAMPOS_ATUALIZAR_OS = frozenset({
    "department_id", "warehouse_id", "location_id", "classification_id", "mechanic_id",
    "show_in_mechanic_panel", "seller_id", "employee_id", "expected_delivery_date",
    "collection_date", "effective_delivery_date", "effective_delivery_km",
    "vehicle_delivery", "observations", "mechanic_observations",
    "print_observations_on_invoice", "print_mechanic_observations_on_invoice",
    "invoice_observations", "mechanic_invoice_observations",
})
_ALTERNATIVAS_ATUALIZAR_OS = {
    "status": "atualizar_estado_ordem_servico",
    "awaiting_parts": "atualizar_aguarda_pecas_ordem_servico",
    "awaiting_authorization": "atualizar_aguarda_autorizacao_ordem_servico",
}


def _paginacao(response: Any) -> dict[str, Any]:
    meta = response.get("meta", {}) if isinstance(response, dict) else {}
    return {
        "pagina": meta.get("current_page"),
        "por_pagina": meta.get("per_page"),
        "tem_mais": meta.get("has_more"),
    }


def _sem_nulos(**valores: Any) -> dict[str, Any]:
    return {k: v for k, v in valores.items() if v is not None}


def _lista(response: Any) -> Any:
    """`data` de uma listagem; `[]` numa resposta sem corpo (204)."""
    return response.get("data", []) if isinstance(response, dict) else []


# Listas de um só registo (OS, processo) e catálogos curtos: a API pagina a
# 50 por omissão, por isso pede-se o máximo de uma vez.
_TUDO = {"limit": 250}


# Campos que fazem a API notificar o cliente ao criar uma marcação.
_CHAVES_NOTIFICACAO_MARCACAO = ("notify_send_email", "notify_email", "notify_send_sms", "notify_sms")


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_monitor_oficina(
        estado: str | None = None,
        matricula: str | None = None,
        id_cliente: int | None = None,
        aguarda_pecas: bool | None = None,
        id_departamento: int | None = None,
        prioridade: int | None = None,
        numero_os: int | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        ordenar: str | None = None,
        limit: int | None = None,
        page: int | None = None,
        entrega_prevista_inicio: str | None = None,
        entrega_prevista_fim: str | None = None,
        nome_cliente: str | None = None,
    ) -> dict[str, Any]:
        """Monitor operacional da oficina (para "que viaturas estão na oficina?"
        usa antes `relatorio_viaturas_em_parque`): Ordens de Serviço em curso/recentes,
        uma por viatura, com intervenções, mecânicos e % de conclusão
        (`GET /workshop/monitor`). Para a mesma vista com marca/modelo por nome,
        `document_number` e orçamentos, usa `listar_monitor_ordens_servico`;
        para só as OS abertas no parque, `relatorio_viaturas_em_parque`
        (contagens: `relatorio_viaturas_em_parque_por_estado`); para pesquisar
        qualquer OS, `listar_ordens_servico`.

        "completed" de cada intervenção e "completion_percentage" não
        acompanham a conclusão das intervenções (ficam `false`/0 com
        intervenções executadas): para saber o que está feito, usa
        `relatorio_estados_ordens_servico`.

        Args:
            estado: código de estado da OS (campo "status"). Os códigos variam
                por tenant: obtém-nos em `listar_estados_configurados_ordem_servico`
                (campo "code") antes de filtrar.
            matricula: só a viatura com esta matrícula; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            id_cliente: só as OS deste cliente (ID interno, ver `procurar_clientes`).
            aguarda_pecas: `True` só OS a aguardar peças; `False` só as outras.
            id_departamento: só OS deste departamento (ver
                `listar_tabela_apoio(tabela="departamentos")`).
            prioridade: só OS com esta prioridade (número).
            numero_os: só a OS com este número interno (ex. 100007).
            data_inicio: data mínima da OS, "AAAA-MM-DD".
            data_fim: data máxima da OS, "AAAA-MM-DD".
            ordenar: campo de ordenação; prefixo "-" para descendente (ex.
                "-date" = mais recente primeiro).
            limit: máximo de resultados por página (omissão da API: 50; máximo
                250 — valores maiores são reduzidos a 250, ver "por_pagina").
            page: número da página, a partir de 1.
            entrega_prevista_inicio: só OS com entrega prevista nesta data ou
                depois, "AAAA-MM-DD" (com `entrega_prevista_fim` igual: as
                entregas previstas desse dia).
            entrega_prevista_fim: só OS com entrega prevista até esta data,
                "AAAA-MM-DD".
            nome_cliente: parte do nome de faturação da OS.

        Returns:
            "viaturas": lista com "number" (número interno da OS), "status",
            "date", "customer_id", "vehicle_plate", "vehicle", "awaiting_parts",
            "awaiting_parts_date" ("AAAA-MM-DD"; null sem data ou se não aguarda
            peças), "completion_percentage", "estimated_completion_date",
            "interventions", "mechanics". "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if estado is not None:
            params["status"] = estado
        if matricula is not None:
            params["vehicle_plate"] = matricula
        if id_cliente is not None:
            params["customer_id"] = id_cliente
        if aguarda_pecas is not None:
            params["awaiting_parts"] = 1 if aguarda_pecas else 0
        if id_departamento is not None:
            params["department"] = id_departamento
        if prioridade is not None:
            params["priority"] = prioridade
        params.update(_filtros_monitor(
            numero_os, data_inicio, data_fim,
            entrega_prevista_inicio, entrega_prevista_fim, nome_cliente,
        ))
        if ordenar is not None:
            params["sort"] = ordenar
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/workshop/monitor", params=params)
        meta = response.get("meta", {})
        return {
            "viaturas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_disponibilidade_mecanicos_oficina() -> dict[str, Any]:
        """Mecânicos livres e ocupados NESTE momento
        (`GET /workshop/mechanic-availability`). Não aceita data: devolve sempre
        o estado atual. Para a ocupação por dia num intervalo, usa
        `obter_ocupacao_mecanicos`; para a lista de mecânicos e respetivos IDs,
        `listar_mecanicos`.

        "Ocupado" quer dizer que o mecânico tem uma picagem aberta (sem hora de
        fim) em qualquer OS — pode ser uma picagem antiga que ficou por fechar;
        `listar_tempos_ordem_servico` mostra-a.

        Returns:
            "disponiveis" e "ocupados": listas de {"employee_id", "name",
            "short_name", "department_id", "show_in_monitor"}. Algumas entradas
            são linhas de produção/secções, com "name" no formato "N - Secção"
            (ex. "1 - Chapa e Pintura"), não pessoas.
        """
        response = await client.get("/workshop/mechanic-availability")
        data = response.get("data", {})
        return {
            "disponiveis": data.get("available", []),
            "ocupados": data.get("busy", []),
        }

    @mcp.tool()
    async def listar_ordens_servico(
        estado: str | None = None,
        ordenar: str | None = None,
        numero_documento: str | None = None,
        aguarda_pecas: bool | None = None,
        aguarda_autorizacao: bool | None = None,
        matricula: str | None = None,
        id_cliente: int | None = None,
        estados: list[str] | None = None,
        excluir_estados: list[str] | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        pesquisa: str | None = None,
        id_vendedor: int | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Pesquisa Ordens de Serviço (OS) de qualquer estado, em formato resumido
        (`GET /workshop/service-orders`). Usa-a para encontrar uma OS por filtro
        (viatura, cliente, estados, datas) ou para converter o número legível
        ("OSV 1/7", `numero_documento`) no número interno ("number") que as
        outras tools de OS exigem. Para o que está agora na oficina, usa
        `listar_monitor_oficina` ou `relatorio_viaturas_em_parque`; para OS com
        um orçamento recusado ou por aprovar, `relatorio_estados_ordens_servico`
        (`estados_orcamento`). Inclui rascunhos (estado "RAS", sem
        "document_number"): exclui-os com `excluir_estados=["RAS"]`. Pagina por
        cursor.

        Args:
            estado: código de estado da OS (campo "status"). Os códigos variam
                por tenant: obtém-nos em `listar_estados_configurados_ordem_servico`.
            ordenar: campo de ordenação; prefixo "-" para descendente (ex. "-date").
            numero_documento: número legível tal como aparece na aplicação (campo
                "document_number", ex. "OSV 1/7"); correspondência exata. Não
                combina com `pesquisa`.
            aguarda_pecas: `True` só OS a aguardar peças; `False` só as que não
                aguardam.
            aguarda_autorizacao: `True` só OS a aguardar autorização do cliente;
                `False` só as que não aguardam.
            matricula: só as OS desta viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            id_cliente: só as OS deste cliente (ID interno, ver `procurar_clientes`).
            estados: só as OS com um destes códigos de estado, ex. ["ESP", "EXE"].
            excluir_estados: deixa de fora as OS com estes códigos, ex. ["FAC",
                "ANU"] para ficar só com as que não estão faturadas nem anuladas.
            data_inicio: data mínima da OS, "AAAA-MM-DD".
            data_fim: data máxima da OS, "AAAA-MM-DD".
            pesquisa: texto procurado no número, matrícula, nome do cliente e
                nome de entrega.
            id_vendedor: só as OS deste vendedor/comercial ("id" de
                `procurar_comerciais`).
            limit: máximo de resultados por página.
            cursor: valor de "cursor_seguinte" (ou "cursor_anterior") de uma
                chamada anterior; omite na primeira página.

        Returns:
            "ordens_servico": lista com "number" (número interno, ex. 100007),
            "document_number", "status", "date", "customer_id", "plate", "total",
            "is_cancelled", "awaiting_parts", "awaiting_parts_date"
            ("AAAA-MM-DD"; null sem data ou se não aguarda peças), "mechanic_id",
            "expected_delivery_date". "cursor_seguinte", "cursor_anterior",
            "tem_mais".
        """
        params: dict[str, Any] = {}
        if estado is not None:
            params["status"] = estado
        if ordenar is not None:
            params["sort"] = ordenar
        if numero_documento is not None:
            params["document_number"] = numero_documento
        if aguarda_pecas is not None:
            params["awaiting_parts"] = 1 if aguarda_pecas else 0
        if aguarda_autorizacao is not None:
            params["awaiting_authorization"] = 1 if aguarda_autorizacao else 0
        if matricula is not None:
            params["plate"] = matricula
        if id_cliente is not None:
            params["customer_id"] = id_cliente
        if estados:
            params["status_in"] = ",".join(estados)
        if excluir_estados:
            params["status_not_in"] = ",".join(excluir_estados)
        if data_inicio is not None:
            params["date_from"] = data_inicio
        if data_fim is not None:
            params["date_to"] = data_fim
        if pesquisa is not None:
            params["search"] = pesquisa
        if id_vendedor is not None:
            params["seller_id"] = id_vendedor
        if limit is not None:
            params["limit"] = limit
        if cursor is not None:
            params["cursor"] = cursor
        if numero_documento is not None:
            # A API ignora "document_number" nesta rota: procura-se o texto e
            # fica só a correspondência exata. Por número, a OS pedida vem
            # antes de "OSV 1/70", "OSV 1/700", ...
            if pesquisa is not None:
                raise ValueError("Usa numero_documento ou pesquisa, não os dois.")
            del params["document_number"]
            params["search"] = numero_documento
            params.setdefault("sort", "number")
            params.setdefault("limit", 250)

        response = await client.get("/workshop/service-orders", params=params)
        meta = response.get("meta", {})
        ordens = response.get("data", [])
        if numero_documento is not None:
            alvo = " ".join(numero_documento.split()).upper()
            ordens = [
                o for o in ordens
                if isinstance(o, dict)
                and " ".join(str(o.get("document_number") or "").split()).upper() == alvo
            ]
        return {
            "ordens_servico": ordens,
            "cursor_seguinte": meta.get("next"),
            "cursor_anterior": meta.get("previous"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_ordem_servico(numero: int | str) -> dict[str, Any]:
        """Detalhe completo de uma Ordem de Serviço (OS), com intervenções e linhas
        de faturação (`GET /workshop/service-orders/{numero}`).

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.

        Returns:
            Os campos de `listar_ordens_servico` mais "observations",
            "mechanic_observations", "print_observations_on_invoice" e
            "print_mechanic_observations_on_invoice" (se as observações saem
            na fatura), "interventions"
            (com "line_number", "estimated_time"), "lines" e "extra_lines"
            (preços/IVA). "status_name" é um código curto (ex. "n218"), não um
            nome legível: traduz "status" com
            `listar_estados_configurados_ordem_servico`.

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        response = await client.get(f"/workshop/service-orders/{numero}")
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_ordem_servico(
        numero: int | str,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera campos do cabeçalho de uma Ordem de Serviço (OS)
        (`PATCH /workshop/service-orders/{numero}`). Campos aceites:
        "observations", "mechanic_observations" (observações técnicas),
        "mechanic_id" (`listar_mecanicos`), "seller_id" (vendedor),
        "employee_id" (colaborador), "department_id"
        (`listar_tabela_apoio(tabela="departamentos")`), "warehouse_id",
        "location_id" (do mesmo armazém), "classification_id",
        "expected_delivery_date" ("AAAA-MM-DD"), "collection_date" e
        "effective_delivery_date" ("AAAA-MM-DD HH:MM:SS"),
        "effective_delivery_km", "vehicle_delivery" (0, 1 ou 2),
        "show_in_mechanic_panel" (0/1), "print_observations_on_invoice" e
        "print_mechanic_observations_on_invoice" (true/false). A API
        descarta os outros sem erro, por isso a tool recusa-os: para o
        estado usa `atualizar_estado_ordem_servico`; para as flags,
        `atualizar_aguarda_pecas_ordem_servico` /
        `atualizar_aguarda_autorizacao_ordem_servico`. A prioridade não se
        altera pela API.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            extra: campos a alterar, com os nomes da API (ex.
                {"observations": "...", "mechanic_id": 12}).

        Returns:
            A OS completa já atualizada (mesmo formato de `obter_ordem_servico`).

        Erros:
            404 se não existir OS com esse número. 422 se um mecânico,
            vendedor ou colaborador não estiver ativo, ou se a localização
            não for do armazém. `ValueError` se `extra` trouxer campos que a
            API não grava.
        """
        ignorados = sorted(set(extra) - _CAMPOS_ATUALIZAR_OS)
        if ignorados:
            dicas = [
                f"para '{c}' usa {_ALTERNATIVAS_ATUALIZAR_OS[c]}"
                for c in ignorados if c in _ALTERNATIVAS_ATUALIZAR_OS
            ]
            raise ValueError(
                f"A API ignora {ignorados} nesta rota (o pedido teria sucesso sem os "
                "gravar). Campos aceites: " + ", ".join(sorted(_CAMPOS_ATUALIZAR_OS)) + "."
                + (" " + "; ".join(dicas).capitalize() + "." if dicas else "")
            )
        numero = await resolver_numero_os(client, numero)
        try:
            response = await client.patch(f"/workshop/service-orders/{numero}", json=extra)
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma Ordem de Serviço com o número {numero}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def atualizar_estado_ordem_servico(
        numero: int | str,
        estado_atual: str,
        novo_estado: str,
        motivo: str | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Muda o estado de uma Ordem de Serviço (OS) por transição explícita
        (`PATCH /workshop/service-orders/{numero}/status`). É a única forma de
        mudar o estado: `atualizar_ordem_servico` ignora "status".

        Por omissão (`confirm=False`) só simula: devolve o estado real da OS e
        se a transição pedida consta das permitidas, sem alterar nada. Passa
        `confirm=True` para mudar o estado.

        Antes de chamar: lê o estado atual com `obter_ordem_servico` (campo
        "status") e as transições permitidas com
        `listar_proximos_estados_ordem_servico`. A API recusa a mudança se
        `estado_atual` não for o estado real nesse momento (proteção contra
        alterações concorrentes). Os saltos diretos ("exige_motivo" em
        `listar_proximos_estados_ordem_servico`, ex. "ESP" → "FAC") exigem
        `motivo`; os passos do fluxo normal não. Uma transição fora das
        permitidas é recusada antes de chamar a API.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            estado_atual: código do estado atual da OS (campo "status" de
                `obter_ordem_servico`).
            novo_estado: código do estado pretendido (campo "code" de
                `listar_proximos_estados_ordem_servico`). Os códigos variam por
                tenant.
            motivo: texto livre a justificar a mudança (enviado como
                "reason_code"); obrigatório nos saltos diretos. A API não valida
                o conteúdo, por isso escreve um motivo real.
            extra: campos adicionais raros da API (ex. {"process_id": 1}).
            confirm: `False` (omissão) só simula; `True` muda o estado.

        Returns:
            Simulação: "simulacao", "aviso", "estado_real", "transicao_permitida"
            (true/false), "exige_motivo" e "transicoes_permitidas". Com `confirm=True`: a OS
            atualizada (mesmo formato de `obter_ordem_servico`).

        Erros:
            409 "service_order_status_outdated" se `estado_atual` não for o
            estado real: relê a OS. `ValueError` se a transição não for
            permitida ou faltar `motivo` num salto direto. 404 se a OS não
            existir.
        """
        numero = await resolver_numero_os(client, numero)
        dados: dict[str, Any] = {"current_status": estado_atual, "next_status": novo_estado}
        if motivo is not None:
            dados["reason_code"] = motivo
        mesclar_extra(dados, extra)

        proximos = (await _proximos_estados(numero))["estados"]
        alvo = next((x for x in proximos if x.get("code") == novo_estado), None)
        exige_motivo = bool(alvo and alvo["exige_motivo"])

        if not confirm:
            ordem = await obter_ou_404(
                client,
                f"/workshop/service-orders/{numero}",
                f"Não existe nenhuma Ordem de Serviço com o número {numero}.",
            )
            codigos = [x.get("code") for x in proximos]
            estado_real = ordem.get("status") if isinstance(ordem, dict) else None
            return {
                "simulacao": True,
                "aviso": (
                    f"Nenhuma alteração foi feita. Isto é uma simulação de: mudar a OS "
                    f"{numero} de '{estado_atual}' para '{novo_estado}'. Passa confirm=True "
                    "para executar."
                    + ("" if estado_real == estado_atual else
                       f" ATENÇÃO: o estado real é '{estado_real}', não '{estado_atual}' — "
                       "a API vai recusar com 409.")
                ),
                "estado_real": estado_real,
                "transicao_permitida": novo_estado in codigos,
                "exige_motivo": exige_motivo,
                "transicoes_permitidas": proximos,
            }

        if alvo is None:
            raise ValueError(
                f"A OS {numero} não pode passar para '{novo_estado}'. Estados permitidos: "
                f"{[x.get('code') for x in proximos]} (ver listar_proximos_estados_ordem_servico)."
            )
        if exige_motivo and not dados.get("reason_code"):
            raise ValueError(
                f"Passar a OS {numero} para '{novo_estado}' é um salto direto e exige "
                "`motivo` (texto a explicar a mudança)."
            )

        try:
            response = await client.patch(
                f"/workshop/service-orders/{numero}/status", json=dados
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma Ordem de Serviço com o número {numero}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    descricoes_estado: dict[str, str] = {}

    async def _proximos_estados(numero: int) -> dict[str, Any]:
        """Estados seguintes de uma OS, já classificados: transições do fluxo
        normal primeiro (por ordem), depois os saltos diretos (que exigem
        motivo), com a descrição legível do catálogo de estados."""
        try:
            response = await client.get(f"/workshop/service-orders/{numero}/next-statuses")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma Ordem de Serviço com o número {numero}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        estados = [e for e in response.get("data", []) if isinstance(e, dict)]
        if not descricoes_estado and any(
            str(e.get("description", "")).startswith("n") for e in estados
        ):
            catalogo = (await client.get("/workshop/service-order-statuses")).get("data", [])
            descricoes_estado.update(
                {
                    str(c.get("code")): str(c.get("description"))
                    for c in catalogo
                    if isinstance(c, dict)
                }
            )
        for e in estados:
            direto = e.get("source") == "direct"
            e["tipo"] = "salto_direto" if direto else "fluxo_normal"
            e["exige_motivo"] = direto
            e["descricao"] = e.get("operation_label") or descricoes_estado.get(
                str(e.get("code")), e.get("description")
            )
            # A API devolve chaves por traduzir (ex. "n15443") em "description".
            if re.fullmatch(r"n\d+", str(e.get("description", ""))):
                e["description"] = descricoes_estado.get(str(e.get("code")), e["description"])
        estados.sort(key=lambda e: (e["exige_motivo"], e.get("order") or 0))
        normais = [e["code"] for e in estados if not e["exige_motivo"]]
        return {
            "estados": estados,
            "passo_seguinte": normais[0] if len(normais) == 1 else None,
        }

    @mcp.tool()
    async def listar_proximos_estados_ordem_servico(numero: int | str) -> dict[str, Any]:
        """Estados para onde uma Ordem de Serviço (OS) pode transitar a partir do
        seu estado atual (`GET /workshop/service-orders/{numero}/next-statuses`).
        Usa antes de `atualizar_estado_ordem_servico`. Para o catálogo completo
        de estados do tenant (independente de qualquer OS), usa
        `listar_estados_configurados_ordem_servico`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.

        Returns:
            "estado_atual": código do estado atual da OS (passa-o como
            `estado_atual` em `atualizar_estado_ordem_servico`);
            "descricao_estado_atual": a descrição legível, quando conhecida.
            "estados": lista ordenada — primeiro o fluxo normal, depois os
            saltos diretos — de {"code" (usa como `novo_estado` em
            `atualizar_estado_ordem_servico`), "descricao" (legível), "tipo"
            ("fluxo_normal" | "salto_direto"), "exige_motivo" (os saltos
            diretos exigem `motivo`), "order", "source"}. "passo_seguinte": o
            código do próximo passo quando o fluxo normal tem uma só opção;
            `None` quando há várias (pergunta ao utilizador qual) ou nenhuma.

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        resultado = await _proximos_estados(numero)
        ordem = (await client.get(f"/workshop/service-orders/{numero}")).get("data", {})
        estado = ordem.get("status") if isinstance(ordem, dict) else None
        if estado and str(estado) not in descricoes_estado:
            catalogo = (await client.get("/workshop/service-order-statuses")).get("data", [])
            descricoes_estado.update(
                {
                    str(c.get("code")): str(c.get("description"))
                    for c in catalogo
                    if isinstance(c, dict)
                }
            )
        return {
            "estado_atual": estado,
            "descricao_estado_atual": descricoes_estado.get(str(estado)) if estado else None,
            "estados": resultado["estados"],
            "passo_seguinte": resultado["passo_seguinte"],
        }

    @mcp.tool()
    async def listar_estados_configurados_ordem_servico(
        incluir_permissoes: bool = False,
    ) -> dict[str, Any]:
        """Catálogo completo dos estados de Ordem de Serviço configurados neste
        tenant, com descrição e cor por estado
        (`GET /workshop/service-order-statuses`). Os códigos variam por tenant:
        usa esta tool para traduzir o campo "status" das OS e para saber que
        valores passar em `estado`. Não confundir com:
        `listar_proximos_estados_ordem_servico` (transições permitidas a partir
        de uma OS concreta), `listar_estados_processo` (estados de processos),
        `listar_tabela_apoio(tabela="classificacoes_ordem_servico")` (classificações, não estados) e
        `listar_estados_documento` (documentos de venda/compra).

        Args:
            incluir_permissoes: `True` acrescenta as ~35 flags "perm_*" (0/1)
                de cada estado (botões da interface, ex. "perm_button_deliver"
                = permite entregar a viatura). Configuração da interface: um 0
                não garante que a ação falhe via API.

        Returns:
            "estados": lista de {"code" (valor de `estado`/`novo_estado` nas
            tools de OS), "description", "color", "order", "initial_status",
            "default_status", "require_current_km"} e, com
            `incluir_permissoes`, as flags "perm_*".
        """
        response = await client.get("/workshop/service-order-statuses")
        estados = [e for e in response.get("data", []) if isinstance(e, dict)]
        if not incluir_permissoes:
            estados = [
                {k: v for k, v in e.items() if not k.startswith("perm_")} for e in estados
            ]
        return {"estados": estados}

    @mcp.tool()
    async def atualizar_aguarda_pecas_ordem_servico(
        numero: int | str,
        aguarda: bool,
    ) -> dict[str, Any]:
        """Liga ou desliga a flag "aguarda peças" de uma Ordem de Serviço (OS)
        (`PATCH /workshop/service-orders/{numero}/awaiting-parts`). É a única
        forma de a mudar: `atualizar_ordem_servico` ignora "awaiting_parts".
        Para a flag de autorização do cliente, usa
        `atualizar_aguarda_autorizacao_ordem_servico`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            aguarda: `True` marca como a aguardar peças; `False` desmarca (a tool
                envia "1"/"0", o formato que a API exige).

        Returns:
            A OS atualizada (mesmo formato de `obter_ordem_servico`), já com o
            novo "awaiting_parts".

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        try:
            response = await client.patch(
                f"/workshop/service-orders/{numero}/awaiting-parts",
                json={"awaiting_parts": "1" if aguarda else "0"},
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma Ordem de Serviço com o número {numero}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def atualizar_aguarda_autorizacao_ordem_servico(
        numero: int | str,
        aguarda: bool,
    ) -> dict[str, Any]:
        """Liga ou desliga a flag "aguarda autorização do cliente" de uma Ordem de
        Serviço (OS) (`PATCH
        /workshop/service-orders/{numero}/awaiting-authorization`). Para a flag
        de peças, usa `atualizar_aguarda_pecas_ordem_servico`. Este campo não
        aparece em `obter_ordem_servico`: confirma o resultado pela resposta
        desta tool. Para listar OS com a flag ativa, usa
        `listar_ordens_servico(aguarda_autorizacao=True)`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            aguarda: `True` marca como a aguardar autorização; `False` desmarca
                (a tool envia "1"/"0", o formato que a API exige).

        Returns:
            A resposta da API à alteração; não a uses como fonte de outros
            campos da OS.

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        try:
            response = await client.patch(
                f"/workshop/service-orders/{numero}/awaiting-authorization",
                json={"awaiting_authorization": "1" if aguarda else "0"},
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma Ordem de Serviço com o número {numero}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def concluir_intervencao_ordem_servico(
        numero: int | str,
        sequencia: int,
        id_mecanico: int | None = None,
    ) -> dict[str, Any]:
        """Marca uma intervenção de uma Ordem de Serviço (OS) como concluída
        (`PATCH /workshop/service-orders/{numero}/interventions/{sequencia}/complete`).
        Para reverter, usa `reabrir_intervencao_ordem_servico`. Confirma o
        efeito em `relatorio_estados_ordens_servico` (campo "is_executed" da
        intervenção); a resposta desta tool não o mostra.

        Indica `id_mecanico` sempre que souberes quem fez o trabalho: sem ele,
        a intervenção fica atribuída ao utilizador da API, o que distorce os
        relatórios por mecânico.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            sequencia: posição da intervenção na OS ("line_number" de
                `listar_intervencoes_ordem_servico` ou "sequence_number" de
                `relatorio_estados_ordens_servico`).
            id_mecanico: mecânico que executou a intervenção ("id" de
                `listar_mecanicos`; tem de estar ativo).

        Returns:
            "intervencoes": a lista de intervenções da OS ({"line_number", "id",
            "estimated_time"}).

        Erros:
            404 se não existir a OS ou a intervenção com essa sequência. 422
            se o mecânico não estiver ativo. 403 "Intervention is owned by
            another mechanic" se a intervenção já estiver atribuída a outro
            mecânico que não o utilizador da API.
        """
        numero = await resolver_numero_os(client, numero)
        try:
            response = await client.patch(
                f"/workshop/service-orders/{numero}/interventions/{sequencia}/complete",
                json={} if id_mecanico is None else {"mechanic_id": id_mecanico},
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe a intervenção {sequencia} na Ordem de Serviço "
                    f"{numero} no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return {"intervencoes": response.get("data", [])}

    @mcp.tool()
    async def reabrir_intervencao_ordem_servico(
        numero: int | str,
        sequencia: int,
    ) -> dict[str, Any]:
        """Volta a pôr como não concluída uma intervenção de uma Ordem de Serviço
        (OS) (`PATCH
        /workshop/service-orders/{numero}/interventions/{sequencia}/uncomplete`).
        Inverso de `concluir_intervencao_ordem_servico`. Confirma o efeito em
        `relatorio_estados_ordens_servico` (campo "is_executed").

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            sequencia: posição da intervenção na OS ("line_number" de
                `listar_intervencoes_ordem_servico` ou "sequence_number" de
                `relatorio_estados_ordens_servico`).

        Returns:
            "intervencoes": a lista de intervenções da OS.

        Erros:
            404 se não existir a OS ou a intervenção com essa sequência.
        """
        numero = await resolver_numero_os(client, numero)
        try:
            response = await client.patch(
                f"/workshop/service-orders/{numero}/interventions/{sequencia}/uncomplete",
                json={},
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe a intervenção {sequencia} na Ordem de Serviço "
                    f"{numero} no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return {"intervencoes": response.get("data", [])}

    @mcp.tool()
    async def atribuir_checklist_ordem_servico(
        numero: int | str,
        ids_checklist: list[int],
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Atribui um ou mais checklists do catálogo a uma Ordem de Serviço (OS),
        com todos os itens por marcar
        (`POST /workshop/service-orders/{numero}/checklists`). A API não permite
        retirar um checklist de uma OS, por isso por omissão (`confirm=False`)
        só simula: mostra os checklists que a OS já tem; mostra-o ao
        utilizador e só depois repete com `confirm=True`. Para marcar itens
        depois, usa `atualizar_item_checklist_ordem_servico`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            ids_checklist: IDs de checklist do catálogo (campo "id" de
                `listar_checklists_oficina`); lista não vazia.
            confirm: `False` (omissão) só simula; `True` atribui os checklists.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "checklists_atuais"
            ({"checklist_id", "description"} dos que a OS já tem) e
            "ja_atribuidos" (IDs pedidos que a OS já tem). Com `confirm=True`:
            "checklists", os checklists atribuídos (mesmo formato de
            `listar_checklists_ordem_servico`).

        Erros:
            `ValueError` se a lista estiver vazia. 422 se tiver um ID
            inexistente no catálogo. 404 se não existir OS com esse número.
        """
        if not ids_checklist:
            raise ValueError(
                "ids_checklist não pode ser vazia — indica pelo menos um \"id\" "
                "de listar_checklists_oficina."
            )
        numero = await resolver_numero_os(client, numero)
        endpoint = f"/workshop/service-orders/{numero}/checklists"
        corpo = {"checklist_ids": ids_checklist}
        if not confirm:
            atuais = await obter_ou_404(
                client, endpoint, f"Não existe nenhuma Ordem de Serviço com o número {numero}."
            )
            atuais = [c for c in atuais if isinstance(c, dict)] if isinstance(atuais, list) else []
            ids_atuais = {c.get("checklist_id") for c in atuais}
            return simular_escrita(
                f"atribuir {len(ids_checklist)} checklist(s) à OS {numero}, sem forma "
                "de os retirar depois",
                "POST", endpoint, corpo,
                checklists_atuais=[
                    {"checklist_id": c.get("checklist_id"), "description": c.get("description")}
                    for c in atuais
                ],
                ja_atribuidos=[i for i in ids_checklist if i in ids_atuais],
            )
        try:
            response = await client.post(endpoint, json=corpo)
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma Ordem de Serviço com o número {numero}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return {"checklists": response.get("data", [])}

    @mcp.tool()
    async def atualizar_item_checklist_ordem_servico(
        numero: int | str,
        id_checklist: int,
        id_item: int,
        verificado: bool | None = None,
        observacoes: str | None = None,
    ) -> dict[str, Any]:
        """Marca ou desmarca um item de checklist de uma Ordem de Serviço (OS)
        e/ou define as suas observações (`PATCH
        /workshop/service-orders/{numero}/checklists/{checklist}/items/{item}`).
        Indica pelo menos um de `verificado`/`observacoes`. Para desmarcar
        (`verificado=False`) a API exige também `observacoes` não vazio — sem
        ele a tool recusa o pedido antes de chamar a API. Marcar
        (`verificado=True`) funciona sem observações.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            id_checklist: ID do checklist na OS (campo "checklist_id" de
                `listar_checklists_ordem_servico`).
            id_item: ID do item (campo "id" em "items" de
                `listar_checklists_ordem_servico`).
            verificado: `True` marca como feito; `False` desmarca (exige
                `observacoes`); omite para só mudar as observações.
            observacoes: texto livre; obrigatório quando `verificado=False`.
                Omite para só marcar.

        Returns:
            {"service_order_number", "checklist_id", "checklist_item_id",
            "observations", "check"} com o estado atual do item.

        Erros:
            `ValueError` se `verificado=False` sem `observacoes`. 422 se ambos
            forem omitidos. 404 se a OS, o checklist ou o item não existirem.
        """
        numero = await resolver_numero_os(client, numero)
        if verificado is False and not observacoes:
            raise ValueError(
                "Para desmarcar um item (verificado=False), a API exige "
                "também 'observacoes' não-vazio ('check=False' sozinho é "
                "rejeitado com 422). Passa um texto em observacoes, mesmo que "
                "seja só o motivo."
            )

        dados: dict[str, Any] = {}
        if verificado is not None:
            dados["check"] = verificado
        if observacoes is not None:
            dados["observations"] = observacoes

        try:
            response = await client.patch(
                f"/workshop/service-orders/{numero}/checklists/{id_checklist}/items/{id_item}",
                json=dados,
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe o item {id_item} do checklist {id_checklist} na "
                    f"Ordem de Serviço {numero} no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_checklists_ordem_servico(numero: int | str) -> dict[str, Any]:
        """Checklists atribuídos a uma Ordem de Serviço (OS), com o estado de cada
        item (`GET /workshop/service-orders/{numero}/checklists`). Para o
        catálogo de modelos de checklist, usa `listar_checklists_oficina` (o
        "checklist_id" daqui é o "id" de lá).

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.

        Returns:
            "checklists": lista de {"checklist_id", "description",
            "checked_count", "total_count", "items": [{"id", "description",
            "checked", "observations"}]}; vazia se a OS não tiver checklists.

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        response = await client.get(f"/workshop/service-orders/{numero}/checklists", params=_TUDO)
        return {"checklists": response.get("data", [])}

    @mcp.tool()
    async def listar_tempos_ordem_servico(numero: int | str) -> dict[str, Any]:
        """Registos de tempo (picagens) dos mecânicos numa Ordem de Serviço (OS)
        (`GET /workshop/service-orders/{numero}/times`). Para registar ou
        corrigir tempos, usa `criar_tempo_ordem_servico` /
        `atualizar_tempo_ordem_servico`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.

        Returns:
            "tempos": lista de {"id" (usa como `id_tempo`), "employee_id",
            "employee_name" (pode faltar), "start_time"/"end_time" (data e hora
            combinadas, "AAAA-MM-DD HH:MM:SS"), "difference_minutes",
            "difference_hours", "billable_minutes", "billable_hours" (estes três
            como texto), "end_intervention"}.

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        response = await client.get(f"/workshop/service-orders/{numero}/times", params=_TUDO)
        return {"tempos": response.get("data", [])}

    @mcp.tool()
    async def listar_marcacoes_oficina(
        inicio: str | None = None,
        fim: str | None = None,
        pesquisa: str | None = None,
        id_mecanico: int | None = None,
        numero_os: int | str | None = None,
        matricula: str | None = None,
        id_departamento: int | None = None,
        id_armazem: int | None = None,
    ) -> dict[str, Any]:
        """Recomendada para "que marcações de oficina temos entre estas datas?":
        todas as marcações da agenda da oficina (de todos os colaboradores) num
        intervalo de datas, por pesquisa, por Ordem de Serviço ou por viatura
        (`GET /workshop/appointments`); filtra também por mecânico,
        departamento e armazém. Para só as do utilizador autenticado
        a partir de hoje, `listar_proximas_marcacoes_oficina`. Outras vistas:
        `listar_rececoes_entregas_oficina` (entradas/saídas de viaturas ligadas
        a OS), `listar_agenda_oficina` (`/workshop/schedules`) e
        `listar_marcacoes` (agenda CRM). Exige `inicio`+`fim`, `pesquisa` ou
        `matricula` (os outros filtros juntam-se a estes). Sem paginação: usa
        intervalos curtos.

        Args:
            inicio: data inicial, "AAAA-MM-DD"; sempre com `fim`. Conta as
                marcações que se sobrepõem ao intervalo.
            fim: data final, "AAAA-MM-DD".
            pesquisa: termo livre (ex. nome do cliente); devolve no máximo as
                50 mais relevantes ("tem_mais" indica que há mais).
            id_mecanico: só as marcações deste mecânico ("id" de
                `listar_mecanicos`).
            numero_os: só as marcações ligadas a esta Ordem de Serviço:
                número interno (ex. 100007) ou legível (ex. "OSV 1/7").
            matricula: só as marcações desta viatura; aceita "34-FR-71",
                "34FR71" ou "34 fr 71" (convertido automaticamente).
            id_departamento: só as marcações deste departamento (ver
                `listar_tabela_apoio(tabela="departamentos")`).
            id_armazem: só as marcações deste armazém/oficina (ver
                `listar_armazens`).

        Returns:
            "marcacoes": lista de {"id" (usa em `obter_marcacao_oficina`),
            "title", "start", "end", "confirmed", "completed", "employee_id",
            "customer_id", "service_order_id", "vehicle"}. "tem_mais": `True`
            quando a pesquisa foi cortada aos 50 resultados.

        Erros:
            `ValueError` sem `inicio`+`fim`, `pesquisa` nem `matricula`, ou
            com só uma das datas.
        """
        if (inicio is None) != (fim is None):
            raise ValueError("Indica inicio e fim juntos (ou nenhum dos dois).")
        if inicio is None and not pesquisa and not matricula:
            raise ValueError(
                "Indica inicio+fim, pesquisa ou matricula: a API exige um destes "
                "(numero_os e os restantes filtros só se juntam a eles)."
            )
        params: dict[str, Any] = _sem_nulos(
            start=inicio,
            end=fim,
            search=pesquisa,
            employee_id=id_mecanico,
            vehicle_plate=matricula or None,
            department_id=id_departamento,
            warehouse_id=id_armazem,
        )
        if numero_os is not None:
            params["service_order"] = await resolver_numero_os(client, numero_os)

        response = await client.get("/workshop/appointments", params=params)
        meta = response.get("meta") if isinstance(response, dict) else None
        return {
            "marcacoes": _lista(response),
            "tem_mais": meta.get("truncated") if isinstance(meta, dict) else None,
        }

    @mcp.tool()
    async def obter_marcacao_oficina(id_marcacao: int) -> dict[str, Any]:
        """Detalhe de uma marcação de oficina, incluindo datas previstas de
        receção/entrega e dados da viatura (`GET /workshop/appointments/{id}`).
        Para marcações da agenda CRM, usa `obter_marcacao`.

        Args:
            id_marcacao: ID da marcação (campo "id" de
                `listar_proximas_marcacoes_oficina`, `listar_marcacoes_oficina` ou
                da resposta de `criar_marcacao_oficina`).

        Returns:
            Os campos de `listar_marcacoes_oficina` mais "reception_date",
            "delivery_date", "warehouse_id" e "vehicle" detalhado ("vin",
            "brand_id", "model_id", "version_id", "fuel_id",
            "billing_customer_id").

        Erros:
            404 se não existir marcação com esse ID.
        """
        response = await client.get(f"/workshop/appointments/{id_marcacao}")
        return response.get("data", {})

    @mcp.tool()
    async def criar_marcacao_oficina(
        assunto: str,
        inicio: str,
        fim: str,
        matricula: str | None = None,
        id_mecanico: int | None = None,
        data_rececao: str | None = None,
        data_entrega_prevista: str | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria uma marcação na agenda da oficina, com ou sem viatura associada
        (`POST /workshop/appointments`). Se a viatura pode ainda não estar
        registada, usa `agendar_reparacao_oficina`, que a regista quando falta.
        Para a agenda CRM (sem viatura/oficina), usa `criar_marcacao`.

        `inicio`/`fim` são o horário reservado na agenda; `data_rececao`/
        `data_entrega_prevista` são quando a viatura entra e sai fisicamente da
        oficina — conceitos distintos, normalmente com valores diferentes.
        Quando indicas `matricula`, a tool verifica primeiro que a viatura
        existe: com uma matrícula inexistente a API devolveria 500.

        Args:
            assunto: título da marcação (enviado como "subject", devolvido como
                "title").
            inicio: início da marcação, "AAAA-MM-DD HH:MM" sem segundos (com
                segundos dá 422).
            fim: fim da marcação, mesmo formato de `inicio`.
            matricula: matrícula de uma viatura já registada; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
                Omite para marcação sem viatura; string vazia é recusada. Verifica com `obter_viatura` ou `procurar_viaturas`.
            id_mecanico: mecânico a associar (campo "employee_id"; "id" de
                `listar_mecanicos`).
            data_rececao: data/hora prevista de entrada da viatura na oficina
                (campo "reception_date"); diferente de `inicio`.
            data_entrega_prevista: data/hora prevista de entrega ao cliente
                (campo "delivery_date"); diferente de `fim`.
            extra: outros campos da marcação com os nomes da API, ex.
                "interventions": lista de {"id" de `listar_intervencoes`, e
                opcionais "time" (minutos), "sequence", "extra_description"}.
                Não uses "plate" (é ignorado): a viatura associa-se só por
                `matricula`.
                Com "notify_send_email"/"notify_send_sms" o cliente recebe um
                email/SMS: aí a tool só simula sem `confirm=True`.
            confirm: só conta quando a marcação notifica o cliente; `False`
                (omissão) simula, `True` cria e envia.

        Returns:
            A marcação criada (mesmo formato de `obter_marcacao_oficina`).
            Com notificação e sem `confirm`: "simulacao", "aviso", "pedido".

        Erros:
            `ValueError` se `matricula` for vazia ou não existir, ou se
            `inicio`/`fim` não estiverem no formato exigido.
        """
        _validar_data_hora_marcacao(inicio, "inicio")
        _validar_data_hora_marcacao(fim, "fim")
        if matricula is not None:
            if not matricula.strip():
                raise ValueError(
                    "matricula não pode ser uma string vazia — omite o "
                    "argumento (None) se não quiseres associar nenhuma "
                    "viatura."
                )
            try:
                await client.get(f"/workshop/vehicles/{matricula}")
            except OfficegestNotFoundError as exc:
                raise ValueError(
                    f"Não existe nenhuma viatura com a matrícula "
                    f"'{matricula}' no Officegest — confirma a matrícula "
                    "antes de agendar (uma matrícula inexistente causaria "
                    "um erro interno do servidor em vez de uma mensagem "
                    "clara se se tentasse criar a marcação na mesma)."
                ) from exc

        dados: dict[str, Any] = {"subject": assunto, "start": inicio, "end": fim}
        if matricula is not None:
            dados["vehicle_plate"] = matricula
        if id_mecanico is not None:
            dados["employee_id"] = id_mecanico
        if data_rececao is not None:
            dados["reception_date"] = data_rececao
        if data_entrega_prevista is not None:
            dados["delivery_date"] = data_entrega_prevista
        mesclar_extra(dados, extra)
        if not confirm and any(dados.get(chave) for chave in _CHAVES_NOTIFICACAO_MARCACAO):
            return simular_escrita(
                f"criar a marcação '{assunto}' e notificar o cliente por email/SMS",
                "POST", "/workshop/appointments", dados,
            )

        response = await client.post("/workshop/appointments", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def obter_plano_marcacao_oficina(
        grupos: list[dict[str, Any]],
        dividir: bool = True,
    ) -> dict[str, Any]:
        """Propõe os horários de uma ou mais marcações de oficina sem gravar
        nada (`POST /workshop/appointments/plan`, só consulta). Com mecânico,
        usa o horário de funcionamento menos as marcações que ele já tem; só
        com departamento, o horário de funcionamento; sem nenhum, não divide.
        Feriados, dias não úteis, férias e ausências cortam o plano. Usa antes
        de `criar_marcacoes_oficina_lote` para saber onde o trabalho cabe. O
        trabalho fica pronto no "end" do último segmento devolvido, não no
        "end" pedido; o horário de funcionamento é o do tenant.

        Args:
            grupos: uma entrada por marcação, cada uma {"start" e "end"
                ("AAAA-MM-DD HH:MM"; a diferença é o tempo de trabalho),
                "employee_id" (opcional, "id" de `listar_mecanicos`),
                "department_id" (opcional), "interventions" (opcional, lista de
                {"id" de `listar_intervencoes`, "time" em minutos})}. A partir
                da segunda, cada marcação começa onde a anterior acaba.
            dividir: `True` (omissão) reparte o trabalho pelas janelas livres
                seguintes; `False` empurra-o inteiro para a primeira janela onde
                cabe.

        Returns:
            "marcacoes": lista de {"start", "end", "allow_split", "segments":
            [{"start", "end", "interventions": [{"intervention_id",
            "minutes"}]}]}, pela ordem dos grupos.

        Erros:
            422 se faltar início ou fim, ou se nenhuma janela servir.
        """
        if not grupos:
            raise ValueError("Indica pelo menos um grupo (uma marcação).")
        response = await client.post(
            "/workshop/appointments/plan", json={"allow_split": dividir, "groups": grupos}
        )
        return {"marcacoes": response.get("data", {}).get("appointments", [])}

    @mcp.tool()
    async def criar_marcacoes_oficina_lote(
        assunto: str,
        grupos: list[dict[str, Any]],
        id_cliente: int | None = None,
        matricula: str | None = None,
        numero_os: int | str | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria várias marcações de oficina de uma vez, uma por grupo de
        intervenções (ex. uma para a mecânica e outra para a pintura), todas
        ligadas à mesma Ordem de Serviço (`POST /workshop/appointments/batch`).
        Para uma só marcação sem intervenções, usa `criar_marcacao_oficina`.

        Com `numero_os`, as marcações ficam nessa OS. Sem ele, e com
        `id_cliente` e `matricula`, a API pode abrir uma OS nova (por omissão
        um rascunho "RAS", conforme o parâmetro de agenda do tenant), que não
        se apaga pela API. Por isso, por omissão (`confirm=False`) só simula;
        mostra a simulação ao utilizador e só depois repete com `confirm=True`.
        As marcações apagam-se com `eliminar_marcacao_oficina`. Antes, vê com
        `listar_ordens_servico(matricula=...)` se a viatura já tem uma OS
        aberta e pergunta ao utilizador se liga as marcações a essa.

        Args:
            assunto: título das marcações.
            grupos: uma entrada por marcação, cada uma {"start" e "end"
                ("AAAA-MM-DD HH:MM"), "employee_id" (opcional, "id" de
                `listar_mecanicos`), "department_id" (opcional),
                "interventions" (obrigatório: lista de {"id" de
                `listar_intervencoes`, "time" em minutos}), "allow_split"
                (opcional, como `dividir` em `obter_plano_marcacao_oficina`)}.
            id_cliente: ID interno do cliente ("id" de `procurar_clientes`).
            matricula: matrícula de uma viatura registada; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            numero_os: OS existente a que ligar as marcações: o número interno (ex.
                100007) ou o legível tal como aparece na aplicação (ex. "OSV 1/7").
            extra: outros campos do cabeçalho com os nomes da API (ex.
                "observations", "reception_date", "delivery_date",
                "priority").
            confirm: `False` (omissão) só simula; `True` cria as marcações.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "pode_abrir_os" (`True`
            se a API pode abrir uma OS nova). Com `confirm=True`: "numero_os"
            (a OS ligada, ou `None`) e "marcacoes" (as criadas, formato de
            `obter_marcacao_oficina`, cada uma com "id").

        Erros:
            `ValueError` se um grupo não tiver intervenções ou se a viatura não
            existir. 422 se faltar início ou fim de um grupo.
        """
        if not grupos:
            raise ValueError("Indica pelo menos um grupo (uma marcação).")
        if any(not isinstance(g, dict) or not g.get("interventions") for g in grupos):
            raise ValueError(
                "Cada grupo precisa de pelo menos uma intervenção em \"interventions\" "
                "(a API recusa grupos sem intervenções)."
            )
        if matricula is not None:
            await obter_ou_404(
                client,
                f"/workshop/vehicles/{matricula}",
                f"Não existe nenhuma viatura com a matrícula '{matricula}'.",
            )
        dados: dict[str, Any] = {"subject": assunto, "groups": grupos}
        if id_cliente is not None:
            dados["customer_id"] = id_cliente
        if matricula is not None:
            dados["vehicle_plate"] = matricula
        if numero_os is not None:
            dados["service_order"] = str(await resolver_numero_os(client, numero_os))
        mesclar_extra(dados, extra)

        if not confirm:
            return simular_escrita(
                f"criar {len(grupos)} marcação(ões) de oficina '{assunto}'",
                "POST", "/workshop/appointments/batch", dados,
                pode_abrir_os=numero_os is None and id_cliente is not None and matricula is not None,
            )

        response = await client.post("/workshop/appointments/batch", json=dados)
        data = response.get("data", {})
        return {
            "numero_os": data.get("service_order_number"),
            "marcacoes": data.get("appointments", []),
        }

    @mcp.tool()
    async def atualizar_marcacao_oficina(
        id_marcacao: int,
        assunto: str | None = None,
        inicio: str | None = None,
        fim: str | None = None,
        id_mecanico: int | None = None,
        cliente_confirmou: bool | None = None,
        concluida: bool | None = None,
        faltou: bool | None = None,
        data_rececao: str | None = None,
        data_entrega_prevista: str | None = None,
        observacoes: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Altera uma marcação da agenda da oficina (`PATCH
        /workshop/appointments/{id}`): reagendar, mudar o mecânico, registar que
        o cliente confirmou, que a marcação foi concluída ou que o cliente
        faltou, datas de receção/entrega. Só muda o que enviares. Alterar `data_rececao`/`data_entrega_prevista` atualiza também
        a Ordem de Serviço ligada. Para ligar marcações a uma OS, usa
        `associar_marcacoes_ordem_servico`.

        Args:
            id_marcacao: ID da marcação ("id" de `listar_marcacoes_oficina`).
            assunto: novo título.
            inicio: novo início, "AAAA-MM-DD HH:MM" sem segundos.
            fim: novo fim, mesmo formato.
            id_mecanico: mecânico ("id" de `listar_mecanicos`).
            cliente_confirmou: o cliente confirmou que vem.
            concluida: marcação concluída.
            faltou: o cliente faltou. Não se pode desmarcar depois de a
                marcação ter sido reagendada (409).
            data_rececao: data/hora prevista de entrada da viatura.
            data_entrega_prevista: data/hora prevista de entrega ao cliente.
            observacoes: observações da marcação.
            extra: outros campos com os nomes da API (ex. "location",
                "priority", "contact_name", "contact_phone", "department_id").

        Returns:
            A marcação atualizada (mesmo formato de `obter_marcacao_oficina`).

        Erros:
            404 se a marcação não existir. 409 ao desmarcar uma falta já
            reagendada. `ValueError` se nada for indicado para alterar.
        """
        dados: dict[str, Any] = {
            campo: valor
            for campo, valor in (
                ("subject", assunto),
                ("start", inicio),
                ("end", fim),
                ("employee_id", id_mecanico),
                ("confirmed", cliente_confirmou),
                ("completed", concluida),
                ("no_show", faltou),
                ("reception_date", data_rececao),
                ("delivery_date", data_entrega_prevista),
                ("observations", observacoes),
            )
            if valor is not None
        }
        mesclar_extra(dados, extra)
        if not dados:
            raise ValueError("Indica pelo menos um campo a alterar.")
        try:
            response = await client.patch(f"/workshop/appointments/{id_marcacao}", json=dados)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe nenhuma marcação de oficina com o ID {id_marcacao}."
            ) from exc
        return (response or {}).get("data", {})

    @mcp.tool()
    async def associar_marcacoes_ordem_servico(
        numero: int | str,
        ids_marcacao: list[int],
    ) -> dict[str, Any]:
        """Liga uma ou mais marcações da agenda a uma Ordem de Serviço (OS)
        (`POST /workshop/appointments/associate-service-order`): ou ficam todas
        ligadas ou nenhuma. A OS fica com a receção mais cedo e a entrega mais
        tarde das marcações. Se a OS estiver em espera passa a "marcada". Uma
        marcação já ligada a outra OS é recusada.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            ids_marcacao: IDs das marcações ("id" de `listar_marcacoes_oficina`).
                Têm de ser da mesma viatura da OS.

        Returns:
            {"service_order", "service_order_document", "appointment_ids"}.

        Erros:
            422 se a OS não existir, estiver anulada, for de outra viatura ou o
            estado não permitir marcações, ou se um ID não existir. 409 se uma
            marcação já estiver ligada a outra OS.
        """
        numero = await resolver_numero_os(client, numero)
        response = await client.post(
            "/workshop/appointments/associate-service-order",
            json={"service_order": str(numero), "appointment_ids": ids_marcacao},
        )
        return (response or {}).get("data", {})

    @mcp.tool()
    async def agendar_reparacao_oficina(
        matricula: str,
        assunto: str,
        inicio: str,
        fim: str,
        id_mecanico: int | None = None,
        data_rececao: str | None = None,
        data_entrega_prevista: str | None = None,
        criar_viatura_se_nao_existir: bool = False,
        id_cliente_proprietario: int | None = None,
        extra_viatura: dict[str, Any] | None = None,
        extra_marcacao: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Agenda uma reparação de ponta a ponta: verifica a viatura, regista-a se
        faltar (só com `criar_viatura_se_nao_existir=True`) e cria a marcação de
        oficina (`GET /workshop/vehicles/{matricula}`, `POST /workshop/vehicles`,
        `POST /workshop/appointments`). Substitui a sequência `obter_viatura` →
        `criar_viatura` → `criar_marcacao_oficina`. Para marcações sem viatura,
        ou quando já sabes que a viatura existe, usa `criar_marcacao_oficina`.

        Por omissão (`confirm=False`) só simula: mostra a marcação e se a
        viatura seria registada; mostra-o ao utilizador e depois repete com
        `confirm=True`.

        Para criar uma Ordem de Serviço, a viatura precisa de
        "billing_customer_id": ao registar uma viatura nova com
        `id_cliente_proprietario`, a tool define proprietário e cliente de
        faturação. Numa viatura que já existe não os altera; se diferirem do
        pedido, o resultado traz "aviso" (corrige com `atualizar_viatura`).

        Args:
            matricula: matrícula da viatura, obrigatória; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            assunto: título da marcação.
            inicio: início da marcação, "AAAA-MM-DD HH:MM" sem segundos.
            fim: fim da marcação, mesmo formato de `inicio`.
            id_mecanico: mecânico a associar ("id" de `listar_mecanicos`).
            data_rececao: data/hora prevista de entrada física da viatura;
                diferente de `inicio`.
            data_entrega_prevista: data/hora prevista de entrega ao cliente;
                diferente de `fim`.
            criar_viatura_se_nao_existir: `True` regista a viatura se a matrícula
                não existir. Omissão `False`: falha com mensagem clara, para não
                criar viaturas a partir de matrículas mal escritas (não há tool
                para as apagar).
            id_cliente_proprietario: ID interno do cliente (ver
                `procurar_clientes`), gravado como "owner_customer_id" e
                "billing_customer_id". Só tem efeito se a viatura for criada
                nesta chamada.
            extra_viatura: campos adicionais para o registo da viatura (nomes da
                API, ex. "brand_id", "model_id"); só usado se a viatura for
                criada. Inclui os campos que a oficina define como
                obrigatórios para viaturas novas (ver `criar_viatura`). Sem
                "description" nem "km_counter": a API ignora-os (a tool
                recusa-os); os km registam-se ao abrir a OS.
            extra_marcacao: campos adicionais para a marcação (como o `extra` de
                `criar_marcacao_oficina`).
            confirm: `False` (omissão) só simula; `True` regista a viatura (se
                for o caso) e cria a marcação.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" (a marcação),
            "viatura_existe", "viatura" (a existente ou os dados a registar) e
            "aviso_viatura" (só quando o cliente pedido não pode ser aplicado).
            Com `confirm=True`: {"marcacao" (formato de
            `obter_marcacao_oficina`), "viatura", "viatura_criada" (bool),
            "aviso" (só quando o cliente pedido não pôde ser aplicado)}.

        Erros:
            `ValueError` se `matricula` for vazia, datas fora do formato ou
            matrícula inexistente sem `criar_viatura_se_nao_existir`.
            Marcação falhada após registar a viatura: o erro di-lo.
        """
        _recusar_campos_ignorados(extra_viatura, _IGNORADOS_CRIAR_VIATURA)
        if not matricula.strip():
            raise ValueError(
                "matricula não pode ser uma string vazia — esta tool exige uma "
                "matrícula real (ao contrário de criar_marcacao_oficina, aqui "
                "não é opcional)."
            )
        _validar_data_hora_marcacao(inicio, "inicio")
        _validar_data_hora_marcacao(fim, "fim")

        viatura: Any = None
        dados_viatura: dict[str, Any] | None = None
        try:
            resposta_viatura = await client.get(f"/workshop/vehicles/{matricula}")
            viatura = resposta_viatura.get("data", {})
        except OfficegestNotFoundError as exc:
            if not criar_viatura_se_nao_existir:
                raise ValueError(
                    f"Não existe nenhuma viatura com a matrícula '{matricula}' "
                    "no Officegest. Chama outra vez com "
                    "criar_viatura_se_nao_existir=True para esta tool a "
                    "registar automaticamente (opcionalmente com "
                    "id_cliente_proprietario), ou confirma se a matrícula está "
                    "correta antes de o fazeres."
                ) from exc

            dados_viatura = {"plate": matricula}
            if id_cliente_proprietario is not None:
                dados_viatura["owner_customer_id"] = id_cliente_proprietario
                dados_viatura["billing_customer_id"] = id_cliente_proprietario
            mesclar_extra(dados_viatura, extra_viatura)

        aviso = None
        if (
            dados_viatura is None
            and id_cliente_proprietario is not None
            and (
                viatura.get("owner_customer_id") != id_cliente_proprietario
                or viatura.get("billing_customer_id") != id_cliente_proprietario
            )
        ):
            aviso = (
                f"A viatura '{matricula}' já existia, com owner_customer_id="
                f"{viatura.get('owner_customer_id')!r} e billing_customer_id="
                f"{viatura.get('billing_customer_id')!r} — DIFERENTE do "
                f"id_cliente_proprietario={id_cliente_proprietario!r} pedido. "
                "A viatura NÃO foi alterada por esta tool: corrige com "
                "atualizar_viatura(id_proprietario=..., id_cliente_faturacao=...). "
                "Para criar uma Ordem de Serviço a seguir, a viatura precisa de "
                "billing_customer_id definido (ver criar_ordem_servico)."
            )

        dados_marcacao: dict[str, Any] = {
            "subject": assunto,
            "start": inicio,
            "end": fim,
            "vehicle_plate": matricula,
        }
        if id_mecanico is not None:
            dados_marcacao["employee_id"] = id_mecanico
        if data_rececao is not None:
            dados_marcacao["reception_date"] = data_rececao
        if data_entrega_prevista is not None:
            dados_marcacao["delivery_date"] = data_entrega_prevista
        mesclar_extra(dados_marcacao, extra_marcacao)

        if not confirm:
            simulacao = simular_escrita(
                f"agendar '{assunto}' para a viatura {matricula} de {inicio} a {fim}"
                + (" e registar a viatura, que não existe" if dados_viatura else ""),
                "POST", "/workshop/appointments", dados_marcacao,
                viatura_existe=dados_viatura is None,
                viatura=viatura if dados_viatura is None else dados_viatura,
            )
            if aviso:
                simulacao["aviso_viatura"] = aviso
            return simulacao

        viatura_criada = False
        if dados_viatura is not None:
            resposta_criacao = await client.post("/workshop/vehicles", json=dados_viatura)
            viatura = resposta_criacao.get("data", {})
            viatura_criada = True

        try:
            resposta_marcacao = await client.post("/workshop/appointments", json=dados_marcacao)
        except OfficegestError as exc:
            if not viatura_criada:
                raise
            # Falha parcial: o agente não pode dizer que nada foi feito nem
            # voltar a registar a viatura.
            mensagem = (
                f"A viatura '{matricula}' FOI registada no Officegest, mas a marcação "
                f"falhou ({exc}). Não voltes a registar a viatura. Se o erro foi um "
                "tempo de espera esgotado, a marcação pode ter sido criada: confirma "
                "com listar_marcacoes_oficina antes de repetir; para a criar, usa "
                "criar_marcacao_oficina com esta matrícula."
            )
            if isinstance(exc, OfficegestAPIError):
                raise type(exc)(
                    status_code=exc.status_code,
                    message=mensagem,
                    endpoint=exc.endpoint,
                    body=exc.body,
                ) from exc
            raise OfficegestError(mensagem) from exc

        resultado: dict[str, Any] = {
            "marcacao": resposta_marcacao.get("data", {}),
            "viatura": viatura,
            "viatura_criada": viatura_criada,
        }
        if aviso:
            resultado["aviso"] = aviso
        return resultado

    @mcp.tool()
    async def procurar_viaturas(
        matricula: str | None = None,
        id_marca: int | None = None,
        id_proprietario: int | None = None,
        id_cliente_faturacao: int | None = None,
        inspecao_ate: str | None = None,
        ativa: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
        vin: str | None = None,
        matricula_contem: str | None = None,
        descricao: str | None = None,
        id_modelo: int | None = None,
        id_combustivel: int | None = None,
        criada_desde: str | None = None,
        id_categoria: int | None = None,
    ) -> dict[str, Any]:
        """Pesquisa viaturas registadas na oficina por matrícula (inteira ou
        parte), nº de quadro (VIN), descrição, marca, modelo, combustível,
        proprietário, cliente de faturação, data da próxima inspeção ou data
        de registo (`GET /workshop/vehicles`). Os filtros combinam-se. Para o
        detalhe de uma matrícula conhecida (com nome do proprietário), usa
        `obter_viatura`.

        Args:
            matricula: matrícula exata; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente). String vazia não filtra
                (devolve todas).
            id_marca: ID da marca (campo "brand_id"; "id" de
                `listar_marcas_viatura`).
            id_proprietario: ID interno do cliente proprietário (campo
                "owner_customer_id"; ver `procurar_clientes`). Não há filtro por
                nome do proprietário.
            id_cliente_faturacao: ID interno do cliente de faturação (campo
                "billing_customer_id").
            inspecao_ate: só viaturas com a próxima inspeção nesta data ou antes,
                "AAAA-MM-DD"; com a data de hoje dá as inspeções já em atraso
                (que `relatorio_alertas_inspecao` não mostra).
            ativa: True só viaturas ativas, False só inativas.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.
            vin: nº de quadro (VIN), inteiro ou parte (ex. os últimos
                dígitos).
            matricula_contem: parte da matrícula, como está gravada (com
                traços, ex. "FR-71" ou só "FR").
            descricao: parte da descrição da viatura (marca, modelo e versão
                por extenso, ex. "Golf").
            id_modelo: ID do modelo ("id" de `listar_modelos_viatura`).
            id_combustivel: ID do combustível ("id" de `listar_combustiveis`).
            criada_desde: só viaturas registadas nesta data ou depois,
                "AAAA-MM-DD" (para sincronizar viaturas novas).
            id_categoria: ID da categoria (ligeiro, carrinha...; "id" de
                `listar_categorias_viatura`).

        Returns:
            "viaturas": lista de {"plate", "description", "vin", "brand_id",
            "model_id", "version_id", "fuel_id", "category_id", "owner_customer_id",
            "billing_customer_id", "km_counter", "next_inspection_date",
            "is_active"}. "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if matricula is not None:
            params["plate"] = matricula
        if id_marca is not None:
            params["brand_id"] = id_marca
        if id_categoria is not None:
            params["category_id"] = id_categoria
        if id_proprietario is not None:
            params["owner_customer_id"] = id_proprietario
        if id_cliente_faturacao is not None:
            params["billing_customer_id"] = id_cliente_faturacao
        if inspecao_ate is not None:
            validar_data_iso(inspecao_ate, "inspecao_ate")
            params["next_inspection_date_lte"] = inspecao_ate
        if ativa is not None:
            params["is_active"] = "true" if ativa else "false"
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        if vin:
            params["filter[vin][ct]"] = vin.strip()
        if matricula_contem:
            params["filter[plate][ct]"] = matricula_contem.strip().upper()
        if descricao:
            params["filter[description][ct]"] = descricao
        if id_modelo is not None:
            params["model_id"] = id_modelo
        if id_combustivel is not None:
            params["fuel_id"] = id_combustivel
        if criada_desde is not None:
            validar_data_iso(criada_desde, "criada_desde")
            params["filter[created_at][gte]"] = criada_desde

        response = await client.get("/workshop/vehicles", params=params)
        meta = response.get("meta", {})
        return {
            "viaturas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def atualizar_viatura(
        matricula: str,
        id_marca: int | None = None,
        id_modelo: int | None = None,
        id_versao: int | None = None,
        id_combustivel: int | None = None,
        id_proprietario: int | None = None,
        id_cliente_faturacao: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Altera os dados de uma viatura registada (`PATCH
        /workshop/vehicles/{matricula}`): marca, modelo, versão, combustível,
        proprietário, cliente de faturação e, em `extra`, VIN, cor, portas,
        data da matrícula ou km mensais. Só muda o que enviares. O contador de
        km ("km_counter") não se altera por aqui: a API ignora-o e a tool
        recusa-o; os km ficam registados ao abrir uma Ordem de Serviço.

        Args:
            matricula: matrícula da viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            id_marca: ID da marca ("id" de `listar_marcas_viatura`).
            id_modelo: ID do modelo ("id" de `listar_modelos_viatura`).
            id_versao: ID da versão ("id" de `listar_versoes_viatura`).
            id_combustivel: ID do combustível ("id" de `listar_combustiveis`).
            id_proprietario: ID interno do cliente proprietário.
            id_cliente_faturacao: ID interno do cliente de faturação (necessário
                para abrir Ordens de Serviço).
            extra: outros campos com os nomes da API: "vin", "color",
                "door_count", "registration_plate_date" ("AAAA-MM-DD"),
                "monthly_kms".

        Returns:
            A viatura atualizada (mesmo formato de `obter_viatura`).

        Erros:
            404 se a viatura não existir. 422 se um ID não existir. `ValueError`
            se nada for indicado para alterar ou se `extra` trouxer "km_counter".
        """
        dados: dict[str, Any] = {
            campo: valor
            for campo, valor in (
                ("brand_id", id_marca),
                ("model_id", id_modelo),
                ("version_id", id_versao),
                ("fuel_id", id_combustivel),
                ("owner_customer_id", id_proprietario),
                ("billing_customer_id", id_cliente_faturacao),
            )
            if valor is not None
        }
        if extra and "km_counter" in extra:
            raise ValueError(
                "A API ignora 'km_counter' nesta rota: os km ficam registados ao abrir "
                "uma Ordem de Serviço da viatura."
            )
        mesclar_extra(dados, extra)
        if not dados:
            raise ValueError("Indica pelo menos um campo a alterar.")
        try:
            response = await client.patch(f"/workshop/vehicles/{matricula}", json=dados)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe nenhuma viatura com a matrícula '{matricula}'."
            ) from exc
        return (response or {}).get("data", {})

    @mcp.tool()
    async def identificar_viatura(matricula: str, confirm: bool = False) -> dict[str, Any]:
        """Recomendada para "que carro é a matrícula X?" quando a viatura pode não
        estar registada: devolve marca, modelo, versão, combustível, VIN e km
        (`POST /workshop/vehicles/plate`). Procura primeiro nas viaturas da
        oficina e, se não existir, num serviço externo de matrículas, que
        REGISTA a viatura no Officegest. Por isso, para uma matrícula que não
        existe, sem `confirm=True` só simula (diz que seria procurada fora e
        registada); para uma viatura já registada responde logo. Para a ficha
        completa de uma viatura registada, usa `obter_viatura`.

        Args:
            matricula: matrícula a identificar; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            confirm: só conta para matrículas não registadas: `True` procura no
                serviço externo e regista a viatura.

        Returns:
            "origem" ("equipment_ext" = já estava nas viaturas da oficina;
            outro valor = veio do serviço externo), "criada" (bool: registada
            agora) e
            "viatura" ({"plate", "description", "brand", "model", "version",
            "fuel", "brand_id", "model_id", "version_id", "fuel_id", "vin",
            "km_counter", "billing_customer_id"}). Simulação: "simulacao",
            "aviso", "pedido".

        Erros:
            404 se a matrícula não for encontrada em lado nenhum.
        """
        try:
            await client.get(f"/workshop/vehicles/{matricula}")
            registada = True
        except OfficegestNotFoundError:
            registada = False
        if not registada and not confirm:
            return simular_escrita(
                f"procurar a matrícula {matricula} no serviço externo e registá-la como "
                "viatura nova (não está registada)",
                "POST", "/workshop/vehicles/plate", {"plate": matricula},
            )
        try:
            response = await client.post("/workshop/vehicles/plate", json={"plate": matricula})
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"A matrícula '{matricula}' não foi encontrada na oficina nem no serviço externo."
            ) from exc
        dados = (response or {}).get("data", {})
        return {
            "origem": dados.get("origin"),
            "criada": dados.get("created"),
            "viatura": dados.get("vehicle", {}),
        }

    @mcp.tool()
    async def obter_viatura(matricula: str) -> dict[str, Any]:
        """Detalhe de uma viatura pela matrícula, incluindo proprietário e cliente
        de faturação (`GET /workshop/vehicles/{matricula}`). Usa antes de
        `criar_ordem_servico` para verificar "billing_customer_id". Para
        pesquisar sem matrícula exata, usa `procurar_viaturas`.

        Args:
            matricula: matrícula da viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente). Não pode ser vazia.

        Returns:
            Os campos de `procurar_viaturas` mais "owner_name", "brand_name",
            "model_name".

        Erros:
            404 se não existir viatura com essa matrícula. `ValueError` se
            `matricula` for vazia.
        """
        if not matricula.strip():
            raise ValueError(
                "matricula não pode ser uma string vazia — indica a "
                "matrícula da viatura (ex. \"34-FR-71\")."
            )
        response = await client.get(f"/workshop/vehicles/{matricula}")
        return response.get("data", {})

    @mcp.tool()
    async def listar_historico_artigos_viatura(
        matricula: str,
        faturado: bool | None = None,
        id_cliente: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Histórico de peças e mão-de-obra de uma viatura, com documento, data
        e km (`GET /workshop/vehicles/{matricula}/articles`): primeiro as
        linhas de documentos de venda, depois as linhas extra de OS não
        anuladas ("operation_type" "OS"). Com as linhas completas das OS
        abertas, usa `listar_artigos_aplicados_viatura`. Para notas da viatura, usa
        `listar_notas_viatura`; para avisos de
        manutenção futuros, `listar_avisos_manutencao`; para alertas de
        inspeção/óleo/pneus por cliente, `obter_alertas_cliente`.

        Args:
            matricula: matrícula da viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            faturado: True só linhas de documentos que movimentam a conta do
                cliente (faturas, vendas a dinheiro); False só as restantes
                (linhas de OS e documentos sem efeito na conta).
            id_cliente: só linhas deste cliente (ID interno, ver `procurar_clientes`).
            limit: máximo por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "historico": lista de {"article_id", "description",
            "document_number", "operation_type", "date", "quantity", "total",
            "family_name", "km_counter" (km da viatura nessa data),
            "customer_id", "account_update" ("T" faturado)}. "pagina",
            "por_pagina", "tem_mais".
        """
        response = await client.get(
            f"/workshop/vehicles/{matricula}/articles",
            params=_sem_nulos(
                account_update=None if faturado is None else "TF"[not faturado],
                customer_id=id_cliente,
                limit=limit,
                page=page,
            ),
        )
        return {"historico": _lista(response), **_paginacao(response)}

    @mcp.tool()
    async def listar_intervencoes(
        pesquisa: str | None = None,
        ativa: bool | None = None,
        numero_os: int | str | None = None,
        id_departamento: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Catálogo de intervenções da oficina — o preçário de mão-de-obra e
        serviços, com tempo estimado (`GET /workshop/interventions`). Para as
        intervenções de uma OS concreta, usa `listar_intervencoes_ordem_servico`;
        para uma lista curta sugerida, `listar_sugestoes_intervencao`.

        Args:
            pesquisa: texto contido na descrição, sem distinguir maiúsculas (ex.
                "revis" encontra "Revisão geral" e "Revisão A + B").
            ativa: True só intervenções ativas, False só inativas.
            numero_os: só as intervenções desta Ordem de Serviço, com nome e
                tempo do catálogo: número interno (ex. 100007) ou legível
                ("OSV 1/7").
            id_departamento: só as deste departamento (ver
                `listar_tabela_apoio(tabela="departamentos")`).
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "intervencoes": lista de {"id", "description", "estimated_time"
            (minutos), "value_without_vat", "vat_id", "department_id",
            "is_active"}. "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if pesquisa is not None:
            params["filter[description][ct]"] = pesquisa
        if ativa is not None:
            params["is_active"] = 1 if ativa else 0
        if numero_os is not None:
            params["service_order"] = await resolver_numero_os(client, numero_os)
        if id_departamento is not None:
            params["department_id"] = id_departamento
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/workshop/interventions", params=params)
        meta = response.get("meta", {})
        return {
            "intervencoes": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_sugestoes_intervencao() -> dict[str, Any]:
        """Intervenções do catálogo ativas para a receção de viaturas — a
        lista curta proposta ao rececionar (`GET
        /workshop/interventions/suggestions`). Pode incluir intervenções com
        "is_active" falso. Para o catálogo inteiro, usa `listar_intervencoes`.

        Returns:
            "sugestoes": mesmo formato de "intervencoes" em
            `listar_intervencoes`.
        """
        response = await client.get("/workshop/interventions/suggestions", params=_TUDO)
        return {"sugestoes": response.get("data", [])}

    @mcp.tool()
    async def obter_intervencao(id_intervencao: int) -> dict[str, Any]:
        """Detalhe de uma intervenção do catálogo da oficina
        (`GET /workshop/interventions/{id}`).

        Args:
            id_intervencao: ID da intervenção no catálogo (campo "id" de
                `listar_intervencoes`, ou "id" de
                `listar_intervencoes_ordem_servico`).

        Returns:
            A intervenção (mesmo formato de `listar_intervencoes`).

        Erros:
            404 se não existir intervenção com esse ID.
        """
        response = await client.get(f"/workshop/interventions/{id_intervencao}")
        return response.get("data", {})

    @mcp.tool()
    async def listar_estados_processo() -> dict[str, Any]:
        """Estados possíveis de um processo de oficina, com descrição legível e
        contagem de processos (`GET /workshop/processes/statuses`). Traduz o
        campo "process_status" de `listar_processos`; NÃO traduz o "status" das
        Ordens de Serviço — para isso usa
        `listar_estados_configurados_ordem_servico`.

        Returns:
            "estados": lista de {"id", "description" (ex. "Aberto",
            "Orçamentado"), "is_closing_status", "is_active", "total"
            (processos nesse estado)}.
        """
        response = await client.get("/workshop/processes/statuses", params=_TUDO)
        return {"estados": response.get("data", [])}

    @mcp.tool()
    async def listar_processos(
        matricula: str | None = None,
        id_estado: int | None = None,
        id_cliente: int | None = None,
        fechado: bool | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista processos de oficina — registos que ligam viatura, cliente e
        estado, com anexos e peças próprios (`GET /workshop/processes`). São um
        recurso separado das Ordens de Serviço: para OS, usa
        `listar_ordens_servico`. Para criar, usa `criar_processo`.

        Args:
            matricula: matrícula da viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            id_estado: só processos neste estado ("id" de `listar_estados_processo`).
            id_cliente: só processos deste cliente (ID interno, ver `procurar_clientes`).
            fechado: True só processos em estado de fecho, False só os abertos.
            data_inicio: criados nesta data ou depois, "AAAA-MM-DD".
            data_fim: criados nesta data ou antes, "AAAA-MM-DD".
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "processos": lista de {"id" (usa em `obter_processo`), "plate",
            "km_counter", "created_at", "process_status" ({"id", "description",
            "is_closing_status"}), "vehicle", "customer" ({"id", "name"})}.
            "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if matricula is not None:
            params["plate"] = matricula
        if id_estado is not None:
            params["status_id"] = id_estado
        if id_cliente is not None:
            params["customer_id"] = id_cliente
        if fechado is not None:
            params["is_closing_status"] = int(fechado)
        for nome, valor, operador in (("data_inicio", data_inicio, "gte"), ("data_fim", data_fim, "lte")):
            if valor is not None:
                validar_data_iso(valor, nome)
                params[f"filter[created_at][{operador}]"] = valor
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/workshop/processes", params=params)
        meta = response.get("meta", {})
        return {
            "processos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_processo(id_processo: int) -> dict[str, Any]:
        """Detalhe de um processo de oficina (`GET /workshop/processes/{id}`).

        Args:
            id_processo: ID do processo (campo "id" de `listar_processos`).

        Returns:
            O processo (mesmo formato de `listar_processos`).

        Erros:
            404 se não existir processo com esse ID.
        """
        response = await client.get(f"/workshop/processes/{id_processo}")
        return response.get("data", {})

    @mcp.tool()
    async def listar_marcas_viatura(
        pesquisa: str | None = None,
        ativa: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Marcas de viatura configuradas (ex. "VW", "OPEL")
        (`GET /workshop/brands`). Para criar ou alterar, usa
        `criar_marca_viatura` / `atualizar_marca_viatura`.

        Args:
            pesquisa: texto contido no nome (ex. "peu").
            ativa: True só marcas ativas, False só inativas.
            limit: máximo por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "marcas": lista de {"id" (usa em `listar_modelos_viatura`,
            `procurar_viaturas`, `criar_modelo_viatura`), "name"}. "pagina",
            "por_pagina", "tem_mais".
        """
        response = await client.get(
            "/workshop/brands",
            params=_sem_nulos(
                search=pesquisa,
                is_active=None if ativa is None else int(ativa),
                limit=limit,
                page=page,
            ),
        )
        return {"marcas": _lista(response), **_paginacao(response)}

    @mcp.tool()
    async def listar_modelos_viatura(
        id_marca: int | None = None,
        pesquisa: str | None = None,
        ativo: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Modelos de viatura configurados, opcionalmente de uma só marca
        (`GET /workshop/models`).

        Args:
            id_marca: ID da marca (campo "id" de `listar_marcas_viatura`); omite
                para todos os modelos.
            pesquisa: texto contido no nome (ex. "golf").
            ativo: True só modelos ativos, False só inativos.
            limit: máximo por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "modelos": lista de {"id" (usa em `listar_versoes_viatura`), "name",
            "brand_id", "active"}. "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            "/workshop/models",
            params=_sem_nulos(
                brand_id=id_marca,
                search=pesquisa,
                active=None if ativo is None else int(ativo),
                limit=limit,
                page=page,
            ),
        )
        return {"modelos": _lista(response), **_paginacao(response)}

    @mcp.tool()
    async def listar_versoes_viatura(
        id_modelo: int | None = None,
        pesquisa: str | None = None,
        ativa: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Versões/motorizações de viatura configuradas (ex. "1.6 TDI"),
        opcionalmente de um só modelo (`GET /workshop/versions`).

        Args:
            id_modelo: ID do modelo (campo "id" de `listar_modelos_viatura`);
                omite para todas as versões.
            pesquisa: texto contido no nome, VIN ou motor (ex. "tdi").
            ativa: True só versões ativas, False só inativas.
            limit: máximo por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "versoes": lista de {"id", "name", "model_id", "active"}.
            "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            "/workshop/versions",
            params=_sem_nulos(
                model_id=id_modelo,
                search=pesquisa,
                active=None if ativa is None else int(ativa),
                limit=limit,
                page=page,
            ),
        )
        return {"versoes": _lista(response), **_paginacao(response)}

    @mcp.tool()
    async def listar_combustiveis() -> dict[str, Any]:
        """Tipos de combustível configurados (ex. "Gasóleo")
        (`GET /workshop/fuels`).

        Returns:
            "combustiveis": lista de {"id" (valor de "fuel_id" nas viaturas),
            "name"}.
        """
        response = await client.get("/workshop/fuels", params=_TUDO)
        return {"combustiveis": _lista(response)}

    @mcp.tool()
    async def listar_checklists_oficina(
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Catálogo de modelos de checklist da oficina (ex. "Receção Viaturas",
        "Revisão Geral") (`GET /workshop/checklists`). Para os checklists já
        atribuídos a uma OS e o estado dos itens, usa
        `listar_checklists_ordem_servico`.

        Args:
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "checklists": lista de {"id" (usa em
            `atribuir_checklist_ordem_servico`), "description", "is_active"}.
            "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/workshop/checklists", params=params)
        meta = response.get("meta", {})
        return {
            "checklists": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_avisos_manutencao(
        limit: int | None = None,
        page: int | None = None,
        matricula: str | None = None,
        concluido: bool | None = None,
        data_limite_ate: str | None = None,
    ) -> dict[str, Any]:
        """Avisos de manutenção configurados por viatura, com km ou data limite
        (ex. "substituir correia de distribuição aos 90000 km")
        (`GET /workshop/maintenance-notices`). Para o que já foi faturado à
        viatura, usa `listar_historico_artigos_viatura`; para alertas de
        inspeção/óleo/pneus de um cliente, `obter_alertas_cliente`.

        Args:
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.
            matricula: só os avisos desta viatura; aceita "34-FR-71",
                "34FR71" ou "34 fr 71" (convertido automaticamente).
            concluido: `False` só os avisos por cumprir; `True` só os já
                cumpridos.
            data_limite_ate: só avisos com data limite até este dia
                (inclusive), "AAAA-MM-DD".

        Returns:
            "avisos": lista de {"plate", "km_vehicle" (km limite),
            "limit_date", "obs"}. "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if matricula:
            params["filter[plate]"] = matricula
        if concluido is not None:
            params["filter[is_completed]"] = "T" if concluido else "F"
        if data_limite_ate is not None:
            validar_data_iso(data_limite_ate, "data_limite_ate")
            params["filter[limit_date]"] = data_limite_ate
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/workshop/maintenance-notices", params=params)
        meta = response.get("meta", {})
        return {
            "avisos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_alertas_cliente(id_cliente: int) -> dict[str, Any]:
        """Alertas de oficina das viaturas de um cliente: inspeções, óleo e pneus
        a precisar de atenção (`GET /workshop/alerts/{id_cliente}`). Para os
        avisos de manutenção configurados por viatura, usa
        `listar_avisos_manutencao`.

        Args:
            id_cliente: ID interno do cliente (ver `procurar_clientes`).

        Returns:
            "inspecoes", "oleo", "pneus": listas (vazias se não houver alertas
            dessa categoria).
        """
        response = await client.get(f"/workshop/alerts/{id_cliente}")
        data = response.get("data", {})
        return {
            "inspecoes": data.get("inspections", []),
            "oleo": data.get("oil", []),
            "pneus": data.get("tires", []),
        }

    @mcp.tool()
    async def criar_viatura(
        matricula: str,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista uma viatura nova na oficina (`POST /workshop/vehicles`). A API
        só exige a matrícula, mas se a oficina definiu campos obrigatórios para
        viaturas novas ("required_fields_on_create" em
        `obter_parametros(["workshop"])`, ex. marca e modelo), preenche-os em
        `extra` para a ficha ficar completa. A API não apaga viaturas (corrige os dados com
        `atualizar_viatura`), por isso confirma a matrícula antes. Para saber
        marca e modelo de uma matrícula, usa `identificar_viatura`. Por omissão (`confirm=False`) só simula: mostra os dados e se a
        matrícula já existe; mostra-os ao utilizador e só depois repete com
        `confirm=True`. Para registar a viatura e agendar de uma vez, usa
        `agendar_reparacao_oficina`.

        Args:
            matricula: matrícula da nova viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente) — é gravada
                no formato com traços.
            extra: outros campos com os nomes da API: "brand_id", "model_id",
                "version_id" (geram a descrição), "fuel_id", "vin" (nº de
                quadro), "color", "door_count", "registration_plate_date"
                ("AAAA-MM-DD"), "monthly_kms", "owner_customer_id",
                "billing_customer_id" (precisas dele para abrir Ordens de
                Serviço). Sem "description" nem "km_counter": a API
                ignora-os (a tool recusa-os); os km registam-se ao abrir a OS.
            confirm: `False` (omissão) só simula; `True` regista a viatura.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "ja_existe" (a criação
            falharia com 422). Com `confirm=True`: a viatura criada (mesmo
            formato de `obter_viatura`).

        Erros:
            422 se a matrícula já existir ou algum campo de `extra` for inválido.
            `ValueError` se `extra` trouxer "description" ou "km_counter".
        """
        _recusar_campos_ignorados(extra, _IGNORADOS_CRIAR_VIATURA)
        dados: dict[str, Any] = {"plate": matricula}
        mesclar_extra(dados, extra)

        if not confirm:
            try:
                await client.get(f"/workshop/vehicles/{matricula}")
                ja_existe = True
            except OfficegestNotFoundError:
                ja_existe = False
            return simular_escrita(
                f"registar a viatura {matricula}", "POST", "/workshop/vehicles", dados,
                ja_existe=ja_existe,
            )

        response = await client.post("/workshop/vehicles", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def criar_intervencao(
        descricao: str,
        tempo_estimado: int,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Acrescenta uma intervenção ao catálogo da oficina (ex. "substituição de
        pastilhas de travão") (`POST /workshop/interventions`).

        Args:
            descricao: descrição da intervenção (campo "description").
            tempo_estimado: tempo estimado em MINUTOS (campo "estimated_time").
            extra: outros campos com os nomes da API: "value_without_vat",
                "vat_id", "is_active", "is_splittable" (pode ser interrompida
                a meio), "sequence" (ordem de execução numa marcação; 0 = sem
                ordem; não pode repetir outra intervenção), "depends_on" (IDs
                das intervenções de que depende). O departamento não se
                define pela API (a tool recusa "department_id").

        Returns:
            A intervenção criada (mesmo formato de `obter_intervencao`).

        Erros:
            422 se algum campo for inválido, a sequência já estiver usada ou
            as dependências criarem um ciclo. `ValueError` com "department_id".
        """
        _recusar_campos_ignorados(extra, _IGNORADOS_INTERVENCAO)
        dados: dict[str, Any] = {
            "description": descricao,
            "estimated_time": tempo_estimado,
        }
        mesclar_extra(dados, extra)

        response = await client.post("/workshop/interventions", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_intervencao(
        id_intervencao: int,
        descricao: str | None = None,
        tempo_estimado: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Altera parcialmente uma intervenção do catálogo da oficina
        (`PATCH /workshop/interventions/{id}`). Só envia os campos indicados.

        Args:
            id_intervencao: ID da intervenção no catálogo (campo "id" de
                `listar_intervencoes`).
            descricao: nova descrição; omite para manter.
            tempo_estimado: novo tempo estimado em minutos; omite para manter.
            extra: outros campos a alterar, com os nomes da API (os mesmos de
                `criar_intervencao`, ex. "value_without_vat"; "depends_on"
                substitui a lista toda). Sem "department_id": a API ignora-o.

        Returns:
            A intervenção atualizada.

        Erros:
            404 se não existir intervenção com esse ID. `ValueError` com
            "department_id".
        """
        _recusar_campos_ignorados(extra, _IGNORADOS_INTERVENCAO)
        dados: dict[str, Any] = {}
        if descricao is not None:
            dados["description"] = descricao
        if tempo_estimado is not None:
            dados["estimated_time"] = tempo_estimado
        mesclar_extra(dados, extra)

        response = await client.patch(f"/workshop/interventions/{id_intervencao}", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def criar_modelo_viatura(
        nome: str,
        id_marca: int,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um modelo de viatura numa marca existente
        (`POST /workshop/models`). Escolhe a marca com
        `listar_marcas_viatura`.

        Args:
            nome: nome do modelo (campo "name").
            id_marca: ID da marca (campo "id" de `listar_marcas_viatura`).
            extra: outros campos com os nomes da API.

        Returns:
            O modelo criado: {"id", "name", "brand_id", "active"}.

        Erros:
            422 se `id_marca` não existir.
        """
        dados: dict[str, Any] = {"name": nome, "brand_id": id_marca}
        mesclar_extra(dados, extra)

        response = await client.post("/workshop/models", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_modelo_viatura(
        id_modelo: int,
        nome: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Altera parcialmente um modelo de viatura (`PATCH /workshop/models/{id}`).

        Args:
            id_modelo: ID do modelo (campo "id" de `listar_modelos_viatura`).
            nome: novo nome; omite para manter.
            extra: outros campos a alterar, com os nomes da API (ex. "brand_id"
                para mudar de marca).

        Returns:
            O modelo atualizado.

        Erros:
            404 se não existir modelo com esse ID.
        """
        dados: dict[str, Any] = {}
        if nome is not None:
            dados["name"] = nome
        mesclar_extra(dados, extra)

        response = await client.patch(f"/workshop/models/{id_modelo}", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def criar_versao_viatura(
        nome: str,
        id_modelo: int,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria uma versão/motorização num modelo de viatura existente
        (`POST /workshop/versions`).

        Args:
            nome: nome da versão (ex. "1.6 TDI"; campo "name").
            id_modelo: ID do modelo (campo "id" de `listar_modelos_viatura`).
            extra: outros campos com os nomes da API.

        Returns:
            A versão criada: {"id", "name", "model_id", "active"}.

        Erros:
            422 se `id_modelo` não existir.
        """
        dados: dict[str, Any] = {"name": nome, "model_id": id_modelo}
        mesclar_extra(dados, extra)

        response = await client.post("/workshop/versions", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_versao_viatura(
        id_versao: int,
        nome: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Altera parcialmente uma versão/motorização de viatura
        (`PATCH /workshop/versions/{id}`).

        Args:
            id_versao: ID da versão (campo "id" de `listar_versoes_viatura`).
            nome: novo nome; omite para manter.
            extra: outros campos a alterar, com os nomes da API (ex. "model_id").

        Returns:
            A versão atualizada.

        Erros:
            404 se não existir versão com esse ID.
        """
        dados: dict[str, Any] = {}
        if nome is not None:
            dados["name"] = nome
        mesclar_extra(dados, extra)

        response = await client.patch(f"/workshop/versions/{id_versao}", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def criar_combustivel(
        nome: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um tipo de combustível (`POST /workshop/fuels`).

        Args:
            nome: nome do combustível (ex. "GPL"; campo "name").
            extra: outros campos com os nomes da API.

        Returns:
            O combustível criado: {"id", "name"}.
        """
        dados: dict[str, Any] = {"name": nome}
        mesclar_extra(dados, extra)

        response = await client.post("/workshop/fuels", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_combustivel(
        id_combustivel: int,
        nome: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Altera parcialmente um tipo de combustível (`PATCH /workshop/fuels/{id}`).

        Args:
            id_combustivel: ID do combustível (campo "id" de
                `listar_combustiveis`).
            nome: novo nome; omite para manter.
            extra: outros campos a alterar, com os nomes da API.

        Returns:
            O combustível atualizado.

        Erros:
            404 se não existir combustível com esse ID.
        """
        dados: dict[str, Any] = {}
        if nome is not None:
            dados["name"] = nome
        mesclar_extra(dados, extra)

        response = await client.patch(f"/workshop/fuels/{id_combustivel}", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def criar_ordem_servico(
        matricula: str,
        linhas: list[dict[str, Any]],
        id_cliente: int | None = None,
        quilometros: int | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria uma Ordem de Serviço (OS) completa, com linhas de artigo/serviço
        (`POST /workshop/service-orders`). Para registar só a entrada da viatura,
        sem linhas, usa `criar_rascunho_ordem_servico`.

        Por omissão (`confirm=False`) só simula: mostra o pedido e o cliente a
        faturar; mostra-o ao utilizador e só depois repete com `confirm=True`.

        O cliente faturado é `id_cliente` ou, sem ele, o "billing_customer_id"
        da viatura ("owner_customer_id" não conta). As linhas usam
        "article_id"/"unit_price", não "idarticle"/"sellingprice". As OS
        criadas pela API podem ter série própria (ex. "OSV 9999/<n>").
        Mecânico, vendedor e observações técnicas definem-se a seguir com
        `atualizar_ordem_servico`.

        Args:
            matricula: matrícula de uma viatura registada; aceita "34-FR-71",
                "34FR71" ou "34 fr 71" (convertido automaticamente).
            linhas: lista de {"article_id", "quantity", "unit_price"} e,
                opcionais, "discount" (%), "vat_id" e "reason_exemption_vat"
                (motivo de isenção, de `listar_tabela_apoio`). "article_id" vem
                de `procurar_artigos` (pode ser um código de serviço, ex. "-");
                o artigo de mão-de-obra do tenant está em
                `obter_parametros_oficina`.
            id_cliente: cliente a faturar (ID interno, ver `procurar_clientes`;
                campo "customer_id"). Omite para usar o cliente de faturação
                da viatura.
            quilometros: km atuais da viatura (campo "km_counter", maior que
                0); é assim que os km da viatura ficam registados.
            extra: outros campos do cabeçalho com os nomes da API:
                "observations", "expected_delivery_date" e "reception_date"
                ("AAAA-MM-DD" ou com hora), "department_id", "series",
                "currency_code", "awaiting_authorization", "status" ("ESP" ou
                "RAS"), "appointment_date" com "appointment_interval"
                ("HH:MM-HH:MM"; módulo CRM), "interventions" (lista de {"id" de
                `listar_intervencoes`, "estimated_time"}).
            confirm: `False` (omissão) só simula; `True` cria a OS.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "cliente_faturacao"
            (`id_cliente` ou o "billing_customer_id" da viatura; `None` = a
            criação falharia com 409) e "total_estimado_sem_iva" (soma de
            quantidade vezes "unit_price"; linhas sem preço contam 0). Com
            `confirm=True`: {"number" (número interno, usa nas outras tools de
            OS), "document_number", "status", "date", "plate", "customer_id",
            "total", "observations"}.

        Erros:
            409 "Missing or invalid customer for plate" sem `id_cliente` nem
            "billing_customer_id" válido na viatura; "Invalid customer_id"
            com `id_cliente` inexistente. 422 se faltar um campo numa linha.
            404 na simulação se a viatura não existir. `ValueError` se
            `quilometros` não for positivo ou com "mechanic_id" em `extra`.
        """
        _recusar_campos_ignorados(extra, _IGNORADOS_CRIAR_OS)
        if quilometros is not None and quilometros <= 0:
            raise ValueError("quilometros tem de ser maior que 0 (a API recusa 0 ou negativos).")
        dados: dict[str, Any] = {"plate": matricula, "lines": linhas}
        if id_cliente is not None:
            dados["customer_id"] = id_cliente
        if quilometros is not None:
            dados["km_counter"] = quilometros
        mesclar_extra(dados, extra)

        if not confirm:
            viatura = await obter_ou_404(
                client,
                f"/workshop/vehicles/{matricula}",
                f"Não existe nenhuma viatura com a matrícula '{matricula}'.",
            )
            total = sum(
                float(linha.get("quantity") or 0) * float(linha.get("unit_price") or 0)
                for linha in linhas
                if isinstance(linha, dict)
            )
            cliente = dados.get("customer_id")
            if not cliente and isinstance(viatura, dict):
                cliente = viatura.get("billing_customer_id")
            return simular_escrita(
                f"abrir uma Ordem de Serviço para a viatura {matricula}",
                "POST", "/workshop/service-orders", dados,
                cliente_faturacao=cliente or None,
                total_estimado_sem_iva=round(total, 2),
            )

        response = await client.post("/workshop/service-orders", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def criar_rascunho_ordem_servico(
        id_cliente: int,
        matricula: str,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria uma Ordem de Serviço (OS) em rascunho (estado "RAS"), sem linhas —
        regista que um cliente trouxe uma viatura antes de saber o trabalho a
        fazer (`POST /workshop/service-orders/drafts`). O rascunho recebe um
        número novo e é uma OS normal em `obter_ordem_servico`/`listar_ordens_servico`.
        Para uma OS já com linhas, usa `criar_ordem_servico`.

        A API não permite apagar o rascunho, por isso por omissão
        (`confirm=False`) só simula: mostra o pedido e a viatura com esta
        matrícula; mostra-o ao utilizador e só depois repete com `confirm=True`.

        Args:
            id_cliente: ID interno do cliente (campo "customer_id"; ver
                `procurar_clientes`).
            matricula: matrícula da viatura (campo "plate"); aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            extra: outros campos do cabeçalho com os nomes da API (ex.
                "mechanic_id", "observations", "department_id").
            confirm: `False` (omissão) só simula; `True` cria o rascunho.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "viatura_existe" e
            "viatura" (a registada com esta matrícula, ou `None`). Com
            `confirm=True`: a OS criada (formato de `obter_ordem_servico`), com
            "status": "RAS" e "number" (número interno).

        Erros:
            422 se faltar cliente ou matrícula.
        """
        dados: dict[str, Any] = {"customer_id": id_cliente, "plate": matricula}
        mesclar_extra(dados, extra)

        if not confirm:
            try:
                viatura = (await client.get(f"/workshop/vehicles/{matricula}")).get("data")
            except OfficegestNotFoundError:
                viatura = None
            return simular_escrita(
                f"abrir um rascunho de Ordem de Serviço para a viatura {matricula} "
                f"e o cliente {id_cliente}, sem forma de o apagar depois",
                "POST", "/workshop/service-orders/drafts", dados,
                viatura_existe=viatura is not None,
                viatura=viatura,
            )

        response = await client.post("/workshop/service-orders/drafts", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def criar_tempo_ordem_servico(
        numero: int | str,
        id_funcionario: int,
        data_inicio: str,
        hora_inicio: str,
        data_fim: str,
        hora_fim: str,
        id_intervencao: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Regista um tempo (picagem) de um mecânico numa Ordem de Serviço (OS)
        (`POST /workshop/service-orders/{numero}/times`). Data e hora vão em
        campos separados, embora as leituras as devolvam combinadas. A tool
        valida datas e horas antes de enviar (a API devolve 500 a uma hora
        inválida).

        Nas oficinas que gerem os tempos por intervenção ("time_tracking_mode"
        "intervention" em `obter_parametros(["workshop"])`), uma OS com
        intervenções exige `id_intervencao`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            id_funcionario: ID do mecânico (campo "employee_id"; "id" de
                `listar_mecanicos`).
            data_inicio: data de início, "AAAA-MM-DD".
            hora_inicio: hora de início, "HH:MM".
            data_fim: data de fim, "AAAA-MM-DD".
            hora_fim: hora de fim, "HH:MM".
            id_intervencao: intervenção da OS a que o tempo se refere ("id" de
                `listar_intervencoes(numero_os=...)`).
            extra: outros campos com os nomes da API.

        Returns:
            O registo criado (formato de um elemento de `listar_tempos_ordem_servico`),
            com "id".

        Erros:
            `ValueError` se alguma data/hora for inválida. 404 se a OS não
            existir. 422 se faltarem campos ("Intervention is required when
            service order has interventions": falta `id_intervencao`).
        """
        numero = await resolver_numero_os(client, numero)
        validar_data_iso(data_inicio, "data_inicio")
        validar_data_iso(data_fim, "data_fim")
        validar_hora_hhmm(hora_inicio, "hora_inicio")
        validar_hora_hhmm(hora_fim, "hora_fim")

        dados: dict[str, Any] = {
            "employee_id": id_funcionario,
            "start_date": data_inicio,
            "start_time": hora_inicio,
            "end_date": data_fim,
            "end_time": hora_fim,
        }
        if id_intervencao is not None:
            dados["intervention_id"] = id_intervencao
        mesclar_extra(dados, extra)

        response = await client.post(f"/workshop/service-orders/{numero}/times", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_tempo_ordem_servico(
        numero: int | str,
        id_tempo: int,
        id_funcionario: int | None = None,
        data_inicio: str | None = None,
        hora_inicio: str | None = None,
        data_fim: str | None = None,
        hora_fim: str | None = None,
        id_intervencao: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Corrige parcialmente um registo de tempo de uma Ordem de Serviço (OS)
        (`PATCH /workshop/service-orders/{numero}/times/{id}`). Data e hora vão
        separadas, como em `criar_tempo_ordem_servico`; o formato combinado das
        leituras ("AAAA-MM-DD HH:MM:SS") faz a API devolver 500. Só envia os
        campos indicados.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            id_tempo: ID do registo de tempo (campo "id" de
                `listar_tempos_ordem_servico`).
            id_funcionario: novo mecânico ("id" de `listar_mecanicos`); omite
                para manter.
            data_inicio: nova data de início, "AAAA-MM-DD".
            hora_inicio: nova hora de início, "HH:MM".
            data_fim: nova data de fim, "AAAA-MM-DD".
            hora_fim: nova hora de fim, "HH:MM".
            id_intervencao: nova intervenção ("id" de
                `listar_intervencoes(numero_os=...)`; obrigatória nas OS com
                intervenções quando a oficina gere os tempos por intervenção).
            extra: outros campos a alterar, com os nomes da API.

        Returns:
            O registo de tempo atualizado.

        Erros:
            409 "Service order state does not allow editing hours" se o estado
            da OS (ex. faturada) não permitir editar horas. 404 se a OS ou o
            registo não existirem. `ValueError` se alguma data/hora for inválida.
        """
        numero = await resolver_numero_os(client, numero)
        if data_inicio is not None:
            validar_data_iso(data_inicio, "data_inicio")
        if data_fim is not None:
            validar_data_iso(data_fim, "data_fim")
        if hora_inicio is not None:
            validar_hora_hhmm(hora_inicio, "hora_inicio")
        if hora_fim is not None:
            validar_hora_hhmm(hora_fim, "hora_fim")

        dados: dict[str, Any] = {}
        if id_funcionario is not None:
            dados["employee_id"] = id_funcionario
        if data_inicio is not None:
            dados["start_date"] = data_inicio
        if hora_inicio is not None:
            dados["start_time"] = hora_inicio
        if data_fim is not None:
            dados["end_date"] = data_fim
        if hora_fim is not None:
            dados["end_time"] = hora_fim
        if id_intervencao is not None:
            dados["intervention_id"] = id_intervencao
        mesclar_extra(dados, extra)

        response = await client.patch(
            f"/workshop/service-orders/{numero}/times/{id_tempo}", json=dados
        )
        return response.get("data", {})

    @mcp.tool()
    async def listar_agenda_oficina(
        data_inicio: str | None = None,
        data_fim: str | None = None,
        matricula: str | None = None,
        id_cliente: int | None = None,
        numero_os: int | None = None,
        concluida: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Agenda da oficina (`GET /workshop/schedules`): eventos de clientes
        com data e hora separadas e, quando existe, a Ordem de Serviço ligada.
        Sem `data_inicio`, a API só devolve eventos a partir de ontem. Para
        próximas marcações, usa `listar_proximas_marcacoes_oficina`; para
        entradas/saídas de viaturas num intervalo,
        `listar_rececoes_entregas_oficina`.

        Args:
            data_inicio: eventos que começam nesta data ou depois, "AAAA-MM-DD".
            data_fim: eventos que acabam nesta data ou antes, "AAAA-MM-DD".
            matricula: só esta viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            id_cliente: só eventos deste cliente (ID interno, ver `procurar_clientes`).
            numero_os: só eventos ligados a esta OS (número interno, ex. 100007).
            concluida: True só eventos realizados, False só por realizar.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "agenda": lista de {"id", "subject", "plate", "start_date",
            "end_date", "start_time", "end_time", "customer_id", "priority",
            "is_accomplished" ("T"/"F"), "service_order" ({"number",
            "document_number"}, ou null)}. "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        for nome, valor in (("data_inicio", data_inicio), ("data_fim", data_fim)):
            if valor is not None:
                validar_data_iso(valor, nome)
        params.update(
            _sem_nulos(
                **{
                    "filter[start_date]": data_inicio,
                    "filter[end_date]": data_fim,
                    "filter[plate]": matricula,
                    "filter[customer_id]": id_cliente,
                    "filter[service_order]": numero_os,
                    "filter[is_accomplished]": None if concluida is None else "TF"[not concluida],
                }
            )
        )
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/workshop/schedules", params=params)
        meta = response.get("meta", {})
        return {
            "agenda": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_parametros_oficina() -> dict[str, Any]:
        """Configuração da agenda e das Ordens de Serviço deste tenant
        (`GET /workshop/parameters`): horário de funcionamento, dias úteis,
        checklists por omissão, artigo de mão-de-obra, etc. Usa para respeitar
        as regras do tenant em vez de assumir valores. Só leitura.

        Returns:
            Objeto da API com, pelo menos, "agenda" ("default_view",
            "business_hours_start", "business_hours_end", "business_days",
            "employee_concurrent_appointments", ...) e "service_orders"
            ("uses_checklist", "default_checklists", "default_labour_article"
            — código do artigo de mão-de-obra para `criar_ordem_servico` /
            `criar_linha_extra_ordem_servico`, "upcoming_agenda_days", ...).
        """
        response = await client.get("/workshop/parameters")
        return response.get("data", {})

    @mcp.tool()
    async def listar_rececoes_entregas_oficina(
        inicio: str,
        fim: str,
    ) -> dict[str, Any]:
        """Receções e entregas de viaturas num intervalo de datas, ligadas à Ordem
        de Serviço, com intervenções pendentes/executadas
        (`GET /workshop/appointments/receptions-deliveries`). Para as marcações
        em si, usa `listar_proximas_marcacoes_oficina`; para o que está agora
        no parque, `relatorio_viaturas_em_parque`.

        Args:
            inicio: data inicial, "AAAA-MM-DD"; obrigatória.
            fim: data final, "AAAA-MM-DD"; obrigatória.

        Returns:
            "eventos": lista de {"id", "pair_id" (liga a receção à entrega),
            "type" ("reception"/"delivery"), "title" (matrícula), "start", "end",
            "reception_at", "delivery_at", "service_order" ({"id", "number"}),
            "vehicle", "customer" ({"id", "name"}), "interventions"
            ({"pending_count", "remaining_minutes", "executed_count", ...})}.
        """
        response = await client.get(
            "/workshop/appointments/receptions-deliveries",
            params={"start": inicio, "end": fim},
        )
        return {"eventos": response.get("data", [])}

    @mcp.tool()
    async def listar_monitor_ordens_servico(
        estado: str | None = None,
        matricula: str | None = None,
        id_cliente: int | None = None,
        aguarda_pecas: bool | None = None,
        prioridade: int | None = None,
        numero_os: int | None = None,
        numero_documento: str | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        limit: int | None = None,
        page: int | None = None,
        entrega_prevista_inicio: str | None = None,
        entrega_prevista_fim: str | None = None,
        nome_cliente: str | None = None,
    ) -> dict[str, Any]:
        """Monitor de Ordens de Serviço em curso com viatura detalhada (marca,
        modelo, versão e combustível por nome), "document_number", orçamentos e
        cor do cartão (`GET /workshop/monitor/service-orders`). Versão mais
        rica de `listar_monitor_oficina`; para contagens do parque, usa
        `relatorio_viaturas_em_parque_por_estado`; para pesquisar qualquer OS,
        `listar_ordens_servico`.

        Args:
            estado: código de estado da OS (campo "status"). Os códigos variam
                por tenant: obtém-nos em `listar_estados_configurados_ordem_servico`.
            matricula: só esta viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            id_cliente: só as OS deste cliente (ID interno, ver `procurar_clientes`).
            aguarda_pecas: `True` só OS a aguardar peças; `False` só as outras.
            prioridade: só OS com esta prioridade (número).
            numero_os: só a OS com este número interno (ex. 100007).
            numero_documento: só a OS com este número legível (ex. "OSV 1/7").
            data_inicio: data mínima da OS, "AAAA-MM-DD".
            data_fim: data máxima da OS, "AAAA-MM-DD".
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.
            entrega_prevista_inicio: só OS com entrega prevista nesta data ou
                depois, "AAAA-MM-DD".
            entrega_prevista_fim: só OS com entrega prevista até esta data,
                "AAAA-MM-DD".
            nome_cliente: parte do nome de faturação da OS.

        Returns:
            "ordens_servico": lista com "number" (número interno),
            "document_number", "status", "date", "customer_id", "vehicle_plate",
            "vehicle", "awaiting_parts", "completion_percentage",
            "estimated_completion_date", "badge_color", "interventions",
            "mechanics", "budgets". "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = _sem_nulos(
            status=estado,
            vehicle_plate=matricula,
            customer_id=id_cliente,
            awaiting_parts=None if aguarda_pecas is None else int(aguarda_pecas),
            priority=prioridade,
            document_number=numero_documento,
            limit=limit,
            page=page,
        )
        params.update(_filtros_monitor(
            numero_os, data_inicio, data_fim,
            entrega_prevista_inicio, entrega_prevista_fim, nome_cliente,
        ))

        response = await client.get("/workshop/monitor/service-orders", params=params)
        meta = response.get("meta", {})
        return {
            "ordens_servico": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_notas_ordem_servico(
        numero: int | str, cursor: str | None = None
    ) -> dict[str, Any]:
        """Notas internas de uma Ordem de Serviço (OS)
        (`GET /workshop/service-orders/{numero}/notes`). Para notas da viatura
        (não da OS), usa `listar_notas_viatura`. Pagina por cursor.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            cursor: valor de "cursor_seguinte" de uma chamada anterior; omite
                na primeira página.

        Returns:
            "notas": lista de {"id" (usa em `eliminar_nota_ordem_servico`),
            "number", "subject", "content"}. "cursor_seguinte",
            "cursor_anterior", "tem_mais".

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        response = await client.get(
            f"/workshop/service-orders/{numero}/notes",
            params={"cursor": cursor} if cursor else None,
        )
        meta = response.get("meta", {})
        return {
            "notas": response.get("data", []),
            "cursor_seguinte": meta.get("next"),
            "cursor_anterior": meta.get("previous"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def criar_nota_ordem_servico(
        numero: int | str,
        assunto: str,
        conteudo: str,
    ) -> dict[str, Any]:
        """Acrescenta uma nota interna a uma Ordem de Serviço (OS)
        (`POST /workshop/service-orders/{numero}/notes`).

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            assunto: assunto da nota (campo "subject").
            conteudo: texto da nota (campo "content").

        Returns:
            A nota criada: {"id", "number", "subject", "content"}.

        Erros:
            422 se faltar assunto ou conteúdo. 404 se a OS não existir.
        """
        numero = await resolver_numero_os(client, numero)
        response = await client.post(
            f"/workshop/service-orders/{numero}/notes",
            json={"subject": assunto, "content": conteudo},
        )
        return response.get("data", {})

    @mcp.tool()
    async def listar_linhas_extra_ordem_servico(
        numero: int | str, limit: int | None = None, page: int | None = None
    ) -> dict[str, Any]:
        """Linhas extra de faturação (artigos/serviços) de uma Ordem de Serviço
        (OS), com mais detalhe por linha do que o campo "extra_lines" de
        `obter_ordem_servico` (`GET /workshop/service-orders/{numero}/extra-lines`).
        Pagina por `page`/`limit` (15 por página por omissão). Em alguns
        estados da OS (ex. "ESP") a lista pode vir vazia apesar de existirem
        linhas: nesse caso usa "extra_lines" de `obter_ordem_servico`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            limit: máximo de linhas por página (omissão da API: 15).
            page: número da página, a partir de 1.

        Returns:
            "linhas_extra": lista de {"line_number", "article_id",
            "description", "quantity", "unit_price", "total_without_vat",
            "status", "out_of_stock"}. "pagina", "por_pagina", "tem_mais".

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        params = {k: v for k, v in {"limit": limit, "page": page}.items() if v is not None}
        response = await client.get(
            f"/workshop/service-orders/{numero}/extra-lines", params=params or None
        )
        meta = response.get("meta", {})
        return {
            "linhas_extra": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def criar_linha_extra_ordem_servico(
        numero: int | str,
        id_artigo: str,
        quantidade: float,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Acrescenta uma linha de artigo ou serviço à faturação de uma Ordem de
        Serviço (OS) (`POST /workshop/service-orders/{numero}/extra-lines`).
        Consome stock do artigo.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            id_artigo: código do artigo/serviço (campo "article_id"; ver
                `procurar_artigos`; pode ser um código de serviço, ex. "-"). O
                artigo de mão-de-obra do tenant está em `obter_parametros_oficina`.
            quantidade: quantidade (campo "quantity").
            extra: outros campos com os nomes da API (ex. "unit_price",
                "warehouse_id", "mechanic_id").

        Returns:
            "linhas_extra": a lista completa de linhas extra da OS (formato de
            `listar_linhas_extra_ordem_servico`); a nova linha traz "line_number".

        Erros:
            422 se faltar artigo ou quantidade. 404 se a OS não existir.
        """
        numero = await resolver_numero_os(client, numero)
        dados: dict[str, Any] = {"article_id": id_artigo, "quantity": quantidade}
        mesclar_extra(dados, extra)

        response = await client.post(
            f"/workshop/service-orders/{numero}/extra-lines", json=dados
        )
        return {"linhas_extra": response.get("data", [])}

    @mcp.tool()
    async def obter_resumo_financeiro_ordem_servico(numero: int | str) -> dict[str, Any]:
        """Soma dos totais dos documentos financeiros não anulados de uma Ordem
        de Serviço (OS) (`GET /workshop/service-orders/{numero}/flow-docs`),
        um por fatura/documento ligado. Só tem valor
        depois de a OS ser faturada; antes disso devolve "total": None (não é
        erro). Para as linhas e preços da OS, usa `obter_ordem_servico`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.

        Returns:
            {"total": soma dos totais, ou None sem documentos financeiros;
            "documentos": quantos documentos entraram na soma}.

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        response = await client.get(f"/workshop/service-orders/{numero}/flow-docs", params=_TUDO)
        dados = [d for d in _lista(response) if isinstance(d, dict)]
        totais = [d["total"] for d in dados if isinstance(d.get("total"), (int, float))]
        if not totais:
            return {"total": None, "documentos": len(dados)}
        return {"total": round(sum(totais), 2), "documentos": len(dados)}

    @mcp.tool()
    async def listar_imagens_ordem_servico(numero: int | str) -> dict[str, Any]:
        """Imagens associadas a uma Ordem de Serviço (OS)
        (`GET /workshop/service-orders/{numero}/images`). Devolve lista vazia
        quando a OS não tem imagens. Para fotos/vídeos de um processo, usa
        `listar_anexos_processo`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.

        Returns:
            "imagens": lista de imagens (vazia se não houver).

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        response = await client.get(f"/workshop/service-orders/{numero}/images", params=_TUDO)
        if not response:
            return {"imagens": []}
        return {"imagens": response.get("data", [])}

    @mcp.tool()
    async def listar_intervencoes_ordem_servico(numero: int | str) -> dict[str, Any]:
        """Intervenções atribuídas a uma Ordem de Serviço (OS), por ordem de linha
        (`GET /workshop/service-orders/{numero}/interventions`), sem descrição
        nem indicação de executada. Para o nome de cada intervenção e se já
        está feita ("is_executed"), usa `relatorio_estados_ordens_servico`;
        para o catálogo de intervenções da oficina, `listar_intervencoes`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.

        Returns:
            "intervencoes": lista de {"line_number" (usa como `sequencia` em
            `concluir_intervencao_ordem_servico`), "service_order" ({"number",
            "document_number"}), "estimated_time"}. Para o nome de cada
            intervenção, `listar_intervencoes(numero_os=...)`.

        Erros:
            404 se não existir OS com esse número.
        """
        numero = await resolver_numero_os(client, numero)
        response = await client.get(f"/workshop/service-orders/{numero}/interventions", params=_TUDO)
        return {"intervencoes": response.get("data", [])}

    @mcp.tool()
    async def adicionar_intervencao_ordem_servico(
        numero: int | str,
        id_intervencao: int,
        tempo_estimado: int | None = None,
        descricao_extra: str | None = None,
        observacoes: str | None = None,
        prioridade: int | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Acrescenta uma intervenção do catálogo a uma Ordem de Serviço (OS),
        na linha seguinte (`POST /workshop/service-orders/{numero}/interventions`).
        A API não permite retirar intervenções de uma OS, por isso por omissão
        (`confirm=False`) só simula: mostra a OS e a intervenção; mostra-as ao
        utilizador e só depois repete com `confirm=True`. Para o catálogo de
        intervenções, usa `listar_intervencoes`; para as linhas de artigos, usa
        `criar_linha_extra_ordem_servico`.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            id_intervencao: ID da intervenção no catálogo ("id" de
                `listar_intervencoes`).
            tempo_estimado: minutos previstos; omitido = o tempo do catálogo.
            descricao_extra: texto adicional à descrição da intervenção.
            observacoes: observações livres.
            prioridade: prioridade (número).
            confirm: `False` (omissão) só simula; `True` acrescenta a intervenção.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "intervencao" (do
            catálogo). Com `confirm=True`: "intervencoes", as intervenções da OS
            ({"line_number", "estimated_time", ...}).

        Erros:
            404 se a OS ou a intervenção não existirem. 422 se a OS não aceitar
            alterações.
        """
        numero = await resolver_numero_os(client, numero)
        dados: dict[str, Any] = {"intervention_id": id_intervencao}
        dados.update(
            {
                campo: valor
                for campo, valor in (
                    ("estimated_time", tempo_estimado),
                    ("extra_description", descricao_extra),
                    ("observations", observacoes),
                    ("priority", prioridade),
                )
                if valor is not None
            }
        )
        endpoint = f"/workshop/service-orders/{numero}/interventions"
        if not confirm:
            intervencao = await obter_ou_404(
                client,
                f"/workshop/interventions/{id_intervencao}",
                f"Não existe nenhuma intervenção com o ID {id_intervencao} no catálogo.",
            )
            return simular_escrita(
                f"acrescentar a intervenção {id_intervencao} à OS {numero}",
                "POST", endpoint, dados, intervencao=intervencao,
            )
        try:
            response = await client.post(endpoint, json=dados)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe a OS {numero} ou a intervenção {id_intervencao}."
            ) from exc
        return {"intervencoes": (response or {}).get("data", [])}

    @mcp.tool()
    async def listar_anexos_processo(id_processo: int) -> dict[str, Any]:
        """Anexos (fotos, vídeos, documentos) de um processo de oficina, com link
        direto assinado (`GET /workshop/processes/{id}/attachments`). Não é o
        mesmo conjunto que `listar_imagens_processo`: consulta os dois se
        precisares de todos os ficheiros.

        Args:
            id_processo: ID do processo (campo "id" de `listar_processos`).

        Returns:
            "anexos": lista de {"description", "show_name", "file_type",
            "file_size", "is_public", "created_at", "url" (link direto
            assinado)}.

        Erros:
            404 se não existir processo com esse ID.
        """
        response = await client.get(f"/workshop/processes/{id_processo}/attachments", params=_TUDO)
        return {"anexos": response.get("data", [])}

    @mcp.tool()
    async def listar_imagens_processo(id_processo: int) -> dict[str, Any]:
        """Imagens de um processo de oficina (`GET /workshop/processes/{id}/images`).
        É um recurso distinto de `listar_anexos_processo`, com conteúdo
        parcialmente sobreposto.

        Args:
            id_processo: ID do processo (campo "id" de `listar_processos`).

        Returns:
            "imagens": mesmo formato de `listar_anexos_processo`.

        Erros:
            404 se não existir processo com esse ID.
        """
        response = await client.get(f"/workshop/processes/{id_processo}/images", params=_TUDO)
        return {"imagens": response.get("data", [])}

    async def _enviar_ficheiro_processo(
        recurso: str,
        rotulo: str,
        id_processo: int,
        conteudo_base64: str,
        nome_ficheiro: str,
        descricao: str,
        tipo_mime: str | None,
        confirm: bool,
    ) -> dict[str, Any]:
        """Envio comum de `criar_anexo_processo`/`criar_imagem_processo`. A
        simulação nunca devolve o conteúdo base64 (só nome, tipo e tamanho):
        repeti-lo enchia o contexto do agente sem ajudar a decidir."""
        try:
            conteudo = base64.b64decode(conteudo_base64, validate=True)
        except Exception as exc:
            raise ValueError(f"conteudo_base64 não é base64 válido: {exc}") from exc

        endpoint = f"/workshop/processes/{id_processo}/{recurso}"
        mime = tipo_mime or "application/octet-stream"
        if not confirm:
            processo = await obter_ou_404(
                client,
                f"/workshop/processes/{id_processo}",
                f"Não existe nenhum processo de oficina com o ID {id_processo}.",
            )
            return simular_escrita(
                f"enviar {rotulo} '{nome_ficheiro}' ({len(conteudo)} bytes) para o "
                f"processo {id_processo}, sem forma de o apagar depois",
                "POST", endpoint,
                {
                    "description": descricao,
                    "file": {
                        "nome": nome_ficheiro,
                        "tipo_mime": mime,
                        "tamanho_bytes": len(conteudo),
                    },
                },
                processo=processo,
            )

        response = await client.post(
            endpoint,
            data={"description": descricao},
            files={"file": (nome_ficheiro, conteudo, mime)},
        )
        return (response or {}).get("data", {})

    @mcp.tool()
    async def criar_anexo_processo(
        id_processo: int,
        conteudo_base64: str,
        nome_ficheiro: str,
        descricao: str,
        tipo_mime: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Envia um ficheiro (foto, vídeo ou documento) como anexo de um processo
        de oficina (`POST /workshop/processes/{id}/attachments`). Para o
        recurso de imagens do processo, usa `criar_imagem_processo`.

        A API não permite apagar nem editar o anexo, por isso por omissão
        (`confirm=False`) só simula: mostra o processo, o nome, o tipo e o
        tamanho do ficheiro; mostra-o ao utilizador e só depois repete com
        `confirm=True`.

        Args:
            id_processo: ID do processo (campo "id" de `listar_processos`).
            conteudo_base64: conteúdo do ficheiro em base64, sem prefixo
                "data:...;base64,".
            nome_ficheiro: nome do ficheiro (devolvido como "show_name").
            descricao: descrição do anexo; obrigatória.
            tipo_mime: tipo MIME (ex. "image/jpeg"); omissão
                "application/octet-stream".
            confirm: `False` (omissão) só simula; `True` envia o ficheiro.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" (com o nome, o tipo e o
            tamanho em bytes do ficheiro, sem o conteúdo) e "processo". Com
            `confirm=True`: o anexo criado (formato de `listar_anexos_processo`).

        Erros:
            `ValueError` se `conteudo_base64` não for base64 válido. 422 se
            faltar ficheiro ou descrição. 404 se o processo não existir.
        """
        return await _enviar_ficheiro_processo(
            "attachments", "o anexo", id_processo, conteudo_base64, nome_ficheiro,
            descricao, tipo_mime, confirm,
        )

    @mcp.tool()
    async def criar_imagem_processo(
        id_processo: int,
        conteudo_base64: str,
        nome_ficheiro: str,
        descricao: str,
        tipo_mime: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Envia uma imagem para o recurso de imagens de um processo de oficina
        (`POST /workshop/processes/{id}/images`). Para anexos em geral, usa
        `criar_anexo_processo`.

        A API não permite apagar nem editar a imagem, por isso por omissão
        (`confirm=False`) só simula: mostra o processo, o nome, o tipo e o
        tamanho do ficheiro; mostra-o ao utilizador e só depois repete com
        `confirm=True`.

        Args:
            id_processo: ID do processo (campo "id" de `listar_processos`).
            conteudo_base64: conteúdo da imagem em base64, sem prefixo
                "data:...;base64,".
            nome_ficheiro: nome do ficheiro.
            descricao: descrição da imagem; obrigatória.
            tipo_mime: tipo MIME (ex. "image/png"); omissão
                "application/octet-stream".
            confirm: `False` (omissão) só simula; `True` envia a imagem.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" (com o nome, o tipo e o
            tamanho em bytes do ficheiro, sem o conteúdo) e "processo". Com
            `confirm=True`: a imagem criada (formato de `listar_imagens_processo`).

        Erros:
            `ValueError` se `conteudo_base64` não for base64 válido. 422 se
            faltar ficheiro ou descrição. 404 se o processo não existir.
        """
        return await _enviar_ficheiro_processo(
            "images", "a imagem", id_processo, conteudo_base64, nome_ficheiro,
            descricao, tipo_mime, confirm,
        )

    @mcp.tool()
    async def ler_matricula_imagem(
        conteudo_base64: str,
        nome_ficheiro: str = "matricula.jpg",
        tipo_mime: str = "image/jpeg",
    ) -> dict[str, Any]:
        """Lê a matrícula de uma fotografia de viatura com o serviço de OCR do
        Officegest (`POST /workshop/vehicles/plate-readings`) e diz se a
        viatura já está registada. Não regista nada; para os dados da viatura
        a seguir, usa `obter_viatura` (registada) ou `identificar_viatura`.

        Args:
            conteudo_base64: imagem em base64 (JPEG, PNG, WebP, BMP ou GIF),
                sem prefixo "data:...;base64,". A matrícula tem de se ler bem.
            nome_ficheiro: nome do ficheiro enviado; omissão "matricula.jpg".
            tipo_mime: tipo MIME da imagem; omissão "image/jpeg".

        Returns:
            {"matricula" (ex. "50-SS-88"), "viatura_registada" (bool)}.

        Erros:
            `ValueError` se `conteudo_base64` não for base64 válido. 422 se
            não se reconhecer nenhuma matrícula na imagem.
        """
        try:
            conteudo = base64.b64decode(conteudo_base64, validate=True)
        except Exception as exc:
            raise ValueError(f"conteudo_base64 não é base64 válido: {exc}") from exc
        response = await client.post(
            "/workshop/vehicles/plate-readings",
            files={"file": (nome_ficheiro, conteudo, tipo_mime)},
        )
        data = (response or {}).get("data") or {}
        return {"matricula": data.get("plate"), "viatura_registada": data.get("vehicle_found")}

    @mcp.tool()
    async def criar_foto_viatura(
        matricula: str,
        conteudo_base64: str,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Junta uma fotografia JPEG aos anexos de uma viatura registada
        (`POST /workshop/vehicles/photos`). Para anexos de um processo de
        oficina, usa `criar_imagem_processo`.

        A API não deixa apagar anexos, por isso por omissão (`confirm=False`)
        só simula: confirma que a viatura existe e mostra o tamanho da foto;
        mostra-o ao utilizador e só depois repete com `confirm=True`.

        Args:
            matricula: matrícula da viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            conteudo_base64: foto em JPEG, em base64, sem prefixo
                "data:...;base64,". Outros formatos dão 422.
            extra: campos opcionais com nomes da API: "category_id"
                (categoria de `listar_categorias_anexo`), "process_id",
                "entity_type" ("C", "F", "R" ou "T") com "entity_id", e
                "employee_id".
            confirm: `False` (omissão) só simula; `True` envia a foto.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" (com o tamanho da foto,
            sem o conteúdo) e "viatura". Com `confirm=True`: {"id_anexo"}.

        Erros:
            `ValueError` se `conteudo_base64` não for base64 válido ou não for
            JPEG. 404 se a viatura não estiver registada.
        """
        try:
            conteudo = base64.b64decode(conteudo_base64, validate=True)
        except Exception as exc:
            raise ValueError(f"conteudo_base64 não é base64 válido: {exc}") from exc
        if not conteudo.startswith(b"\xff\xd8"):
            raise ValueError(
                "A foto tem de ser JPEG (a API recusa outros formatos). Converte a "
                "imagem para JPEG antes de a enviar."
            )
        dados: dict[str, Any] = {"plate": matricula, "photo": conteudo_base64}
        mesclar_extra(dados, extra)
        if not confirm:
            viatura = await obter_ou_404(
                client,
                f"/workshop/vehicles/{matricula}",
                f"Não existe nenhuma viatura registada com a matrícula {matricula}.",
            )
            return simular_escrita(
                f"juntar uma foto JPEG ({len(conteudo)} bytes) à viatura {matricula}, "
                "sem forma de a apagar depois",
                "POST", "/workshop/vehicles/photos",
                {**dados, "photo": f"<JPEG, {len(conteudo)} bytes>"},
                viatura=viatura,
            )
        try:
            response = await client.post("/workshop/vehicles/photos", json=dados)
        except OfficegestAPIError as exc:
            if exc.status_code == 422 and "plate" in str(exc):
                raise ValueError(
                    f"Não existe nenhuma viatura registada com a matrícula {matricula}."
                ) from exc
            raise
        return {"id_anexo": ((response or {}).get("data") or {}).get("attachment_id")}

    @mcp.tool()
    async def adicionar_pecas_processo(
        id_processo: int,
        pecas: list[dict[str, Any]],
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista o consumo de peças de stock num processo de oficina
        (`POST /workshop/processes/{id}/parts`). Baixa stock real e a API não o
        deixa reverter, por isso por omissão (`confirm=False`) só simula:
        mostra o processo e as peças; mostra-os ao utilizador e só depois
        repete com `confirm=True`. Para artigos numa Ordem de Serviço, usa
        `criar_linha_extra_ordem_servico`.

        Args:
            id_processo: ID do processo (campo "id" de `listar_processos`).
            pecas: lista de {"article_id" (ver `procurar_artigos`), "quantity"}
                e, opcionais, "selling_price" (preço unitário sem IVA),
                "designation", "subfamily" e "generic_article_number" (TecDoc).
            confirm: `False` (omissão) só simula; `True` regista o consumo.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "processo". Com
            `confirm=True`: a resposta da API tal como vem (formato não
            garantido).

        Erros:
            422 se faltar "article_id" ou "quantity" em alguma peça. 404 se o
            processo não existir.
        """
        endpoint = f"/workshop/processes/{id_processo}/parts"
        if not confirm:
            processo = await obter_ou_404(
                client,
                f"/workshop/processes/{id_processo}",
                f"Não existe nenhum processo de oficina com o ID {id_processo}.",
            )
            return simular_escrita(
                f"baixar do stock {len(pecas)} peça(s) no processo {id_processo}",
                "POST", endpoint, {"articles": pecas}, processo=processo,
            )
        response = await client.post(endpoint, json={"articles": pecas})
        return response if isinstance(response, dict) else {"resultado": response}

    async def eliminar_marcacao_oficina(id_marcacao: int, confirm: bool = False) -> dict[str, Any]:
        """ELIMINA PERMANENTEMENTE uma marcação de oficina
        (`DELETE /workshop/appointments/{id}`). Sem `confirm=True` só simula.
        Marcações criadas pelo CRM aparecem também nas leituras de oficina, mas
        não podem ser apagadas aqui: a API devolve 500 e a marcação fica intacta.
        Para essas, usa `eliminar_marcacao`.

        Args:
            id_marcacao: ID da marcação (campo "id" de
                `listar_proximas_marcacoes_oficina` ou `listar_marcacoes_oficina`).
            confirm: `False` (omissão) só simula e mostra a marcação atual;
                `True` elimina de forma irreversível.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido", "registo_atual"}.
            Execução: {"eliminado": True, "resposta_api"}.

        Erros:
            404 se a marcação não existir. 500 se tiver sido criada pelo CRM.
        """
        endpoint = f"/workshop/appointments/{id_marcacao}"
        atual = await obter_ou_404(
            client, endpoint, f"Não existe nenhuma marcação com o ID {id_marcacao}."
        )
        try:
            return await executar_eliminacao(
                client,
                acao="eliminar_marcacao_oficina",
                endpoint=endpoint,
                descricao=f"eliminar a marcação de oficina {id_marcacao}",
                confirm=confirm,
                registo_atual=atual,
            )
        except OfficegestAPIError as exc:
            if exc.status_code != 500:
                raise
            raise OfficegestAPIError(
                status_code=500,
                message=(
                    f"A API devolveu 500 ao eliminar a marcação {id_marcacao} e a "
                    "marcação não foi apagada. Isto acontece com marcações criadas "
                    "pelo CRM, que esta rota não consegue apagar (e a API não tem "
                    "outra forma de as eliminar)."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

    async def eliminar_nota_ordem_servico(
        numero: int | str, id_nota: int, confirm: bool = False
    ) -> dict[str, Any]:
        """ELIMINA PERMANENTEMENTE uma nota de uma Ordem de Serviço (OS)
        (`DELETE /workshop/service-orders/{numero}/notes/{id}`). Sem
        `confirm=True` só simula. Só o autor da nota a pode apagar (privilégio
        `oficinas:padscreen:notas:delete`).

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            id_nota: ID da nota (campo "id" de `listar_notas_ordem_servico`).
            confirm: `False` (omissão) só simula; `True` elimina de forma
                irreversível.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido", "registo_atual"
            (a nota, se estiver na primeira página)}. Execução:
            {"eliminado": True}.

        Erros:
            404 se a OS não existir ou a nota não lhe pertencer. 403 se o
            utilizador autenticado não for o autor.
        """
        numero = await resolver_numero_os(client, numero)
        try:
            notas = (await client.get(f"/workshop/service-orders/{numero}/notes")).get("data", [])
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma Ordem de Serviço com o número {numero}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        atual = next((n for n in notas if n.get("id") == id_nota), None)
        try:
            return await executar_eliminacao(
                client,
                acao="eliminar_nota_ordem_servico",
                endpoint=f"/workshop/service-orders/{numero}/notes/{id_nota}",
                descricao=f"eliminar a nota {id_nota} da Ordem de Serviço {numero}",
                confirm=confirm,
                registo_atual=atual,
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma nota {id_nota} na Ordem de Serviço {numero}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

    async def eliminar_linha_extra_ordem_servico(
        numero: int | str, numero_linha: int, confirm: bool = False
    ) -> dict[str, Any]:
        """ELIMINA PERMANENTEMENTE uma linha extra (artigo/serviço) de uma Ordem de
        Serviço (OS) (`DELETE
        /workshop/service-orders/{numero}/extra-lines/{linha}`). Sem
        `confirm=True` só simula. A API remove também as linhas complementares
        e filhas de conjunto associadas, e devolve ao artigo o stock consumido.

        Args:
            numero: número da Ordem de Serviço: o interno (ex. 100007) ou o legível tal como
                aparece na aplicação (ex. "OSV 1/7"), convertido automaticamente.
            numero_linha: campo "line_number" da linha (de "extra_lines" em
                `obter_ordem_servico` ou da resposta de
                `criar_linha_extra_ordem_servico`).
            confirm: `False` (omissão) só simula e mostra a linha, se
                encontrada; `True` elimina de forma irreversível.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido", "registo_atual"}.
            Execução: {"eliminado": True}.

        Erros:
            404 se a OS não existir. 500 se a linha não existir (a API não
            devolve 404 neste caso).
        """
        numero = await resolver_numero_os(client, numero)
        ordem = await obter_ou_404(
            client,
            f"/workshop/service-orders/{numero}",
            f"Não existe nenhuma Ordem de Serviço com o número {numero}.",
        )
        linhas = (ordem.get("extra_lines") or []) if isinstance(ordem, dict) else []
        atual = next((x for x in linhas if x.get("line_number") == numero_linha), None)
        try:
            return await executar_eliminacao(
                client,
                acao="eliminar_linha_extra_ordem_servico",
                endpoint=f"/workshop/service-orders/{numero}/extra-lines/{numero_linha}",
                descricao=f"eliminar a linha extra {numero_linha} da Ordem de Serviço {numero}",
                confirm=confirm,
                registo_atual=atual,
            )
        except OfficegestAPIError as exc:
            if exc.status_code != 500:
                raise
            raise OfficegestAPIError(
                status_code=500,
                message=(
                    f"A API devolveu 500 ao eliminar a linha {numero_linha} da OS "
                    f"{numero}: a linha não existe (a API responde 500 em vez de 404 "
                    "neste caso). Confirma o line_number em obter_ordem_servico."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

    @mcp.tool()
    async def listar_categorias_viatura(
        limit: int | None = None, page: int | None = None
    ) -> dict[str, Any]:
        """Categorias de viatura (ligeiro, carrinha, furgão...) (`GET
        /workshop/vehicles/categories`): os valores de "category_id" das
        viaturas (`obter_viatura`, `procurar_viaturas`).

        Args:
            limit: categorias por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            {"categorias": [{"id", "name"}], "tem_mais"}.
        """
        params = {k: v for k, v in (("limit", limit), ("page", page)) if v is not None}
        response = await client.get("/workshop/vehicles/categories", params=params)
        return {
            "categorias": response.get("data", []),
            "tem_mais": response.get("meta", {}).get("has_more"),
        }

    @mcp.tool()
    async def listar_campos_obrigatorios_viatura() -> dict[str, Any]:
        """Campos que o registo de uma viatura exige nesta empresa (`GET
        /workshop/vehicles/required-fields`): a matrícula mais os ativados na
        configuração da oficina, com os nomes usados ao registar. Consulta
        antes de `criar_viatura` para pedir ao utilizador o que falta.

        Returns:
            {"campos_obrigatorios": ["plate", "brand_id", ...]}.
        """
        response = await client.get("/workshop/vehicles/required-fields")
        data = response.get("data", {}) if isinstance(response, dict) else {}
        return {"campos_obrigatorios": data.get("required_fields", [])}

    def _corpo_evento_interno(
        assunto: str | None, inicio: str | None, fim: str | None, bloqueante: bool | None,
        ids_colaboradores: list[int] | None, dia_inteiro: bool | None, notas: str | None,
        id_categoria_evento: str | None, extra: dict[str, Any] | None,
    ) -> dict[str, Any]:
        for valor, nome in ((inicio, "inicio"), (fim, "fim")):
            if valor is not None:
                _validar_data_hora_marcacao(valor, nome)
        dados = {
            chave: valor for chave, valor in (
                ("subject", assunto), ("start", inicio), ("end", fim), ("blocking", bloqueante),
                ("employee_ids", ids_colaboradores), ("all_day", dia_inteiro), ("notes", notas),
                ("category_id", id_categoria_evento),
            ) if valor is not None
        }
        mesclar_extra(dados, extra)
        return dados

    @mcp.tool()
    async def criar_evento_interno_oficina(
        assunto: str,
        inicio: str,
        fim: str,
        ids_colaboradores: list[int],
        bloqueante: bool = False,
        dia_inteiro: bool | None = None,
        notas: str | None = None,
        id_categoria_evento: str | None = None,
        repeticao: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um evento interno na agenda da oficina (reunião, formação,
        indisponibilidade...) para um ou mais colaboradores (`POST
        /workshop/internal-events`). Segue as regras das marcações: feriados,
        férias, ausências, horário e pausas de cada colaborador. Um evento
        bloqueante impede marcações por cima e é recusado se cobrir uma
        marcação existente. Aparece em `listar_marcacoes_oficina` uma vez por
        colaborador, com "type" "internal". Altera-se com
        `atualizar_evento_interno_oficina` e apaga-se com
        `eliminar_evento_interno_oficina`.

        Args:
            assunto: título do evento.
            inicio: "AAAA-MM-DD HH:MM".
            fim: "AAAA-MM-DD HH:MM".
            ids_colaboradores: colaboradores abrangidos ("id" de
                `listar_mecanicos`).
            bloqueante: `True` impede marcações nesse período.
            dia_inteiro: `True` para evento de dia inteiro.
            notas: observações.
            id_categoria_evento: código da categoria de evento de marcação.
            repeticao: repete o evento: {"frequency": "daily" | "weekly" |
                "monthly", e exatamente um de "until" ("AAAA-MM-DD",
                inclusive) ou "count" (ocorrências, a primeira incluída)}. Se
                uma ocorrência for recusada, nenhuma é criada.

        Returns:
            O evento criado: {"id", "subject", "start", "end", "all_day",
            "blocking", "notes", "employee_ids", "recurrence", ...}.

        Erros:
            409 se um colaborador não puder (feriado, férias, fora de horas,
            marcação por baixo de um bloqueante). 422 se faltar um campo ou um
            colaborador não existir.
        """
        if not ids_colaboradores:
            raise ValueError("Indica pelo menos um colaborador em 'ids_colaboradores'.")
        dados = _corpo_evento_interno(
            assunto, inicio, fim, bloqueante, ids_colaboradores, dia_inteiro, notas,
            id_categoria_evento, None,
        )
        if repeticao:
            dados["recurrence"] = repeticao
        response = await client.post("/workshop/internal-events", json=dados)
        return response.get("data", {}) if isinstance(response, dict) else {}

    @mcp.tool()
    async def atualizar_evento_interno_oficina(
        id_evento: int,
        assunto: str | None = None,
        inicio: str | None = None,
        fim: str | None = None,
        ids_colaboradores: list[int] | None = None,
        bloqueante: bool | None = None,
        dia_inteiro: bool | None = None,
        notas: str | None = None,
        id_categoria_evento: str | None = None,
        alcance: Literal["this", "following", "all"] | None = None,
    ) -> dict[str, Any]:
        """Altera um evento interno da agenda da oficina para todos os seus
        colaboradores (`PATCH /workshop/internal-events/{id}`); só muda o que
        enviares e cada campo é verificado com os gravados, com as mesmas
        regras de `criar_evento_interno_oficina`.

        Args:
            id_evento: ID do evento ("id" devolvido ao criar).
            assunto: novo título.
            inicio: novo início, "AAAA-MM-DD HH:MM".
            fim: novo fim, "AAAA-MM-DD HH:MM".
            ids_colaboradores: substitui os colaboradores.
            bloqueante: novo valor de bloqueante.
            dia_inteiro: novo valor de dia inteiro.
            notas: novas observações.
            id_categoria_evento: nova categoria ("" limpa).
            alcance: num evento repetido, "this" (omissão, só esta
                ocorrência), "following" (esta e as seguintes) ou "all".

        Returns:
            O evento atualizado.

        Erros:
            404 se o evento não existir; 409/422 como ao criar. ValueError se
            não houver nada para alterar.
        """
        dados = _corpo_evento_interno(
            assunto, inicio, fim, bloqueante, ids_colaboradores, dia_inteiro, notas,
            id_categoria_evento, None,
        )
        if not dados:
            raise ValueError("Indica pelo menos um campo a alterar.")
        if alcance is not None:
            dados["scope"] = alcance
        response = await client.patch(f"/workshop/internal-events/{id_evento}", json=dados)
        return response.get("data", {}) if isinstance(response, dict) else {}

    async def eliminar_evento_interno_oficina(
        id_evento: int,
        alcance: Literal["this", "following", "all"] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Apaga um evento interno da agenda da oficina para todos os seus
        colaboradores (`DELETE /workshop/internal-events/{id}`). Se uma
        ocorrência não se puder apagar, nenhuma é apagada.

        Por omissão (`confirm=False`) só simula; passa `confirm=True` para
        apagar.

        Args:
            id_evento: ID do evento.
            alcance: num evento repetido, "this" (só esta ocorrência),
                "following" (esta e as seguintes) ou "all".
            confirm: `False` (omissão) só simula; `True` apaga a sério.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`:
            {"eliminado": true}.

        Erros:
            404 se o evento não existir.
        """
        return await executar_eliminacao(
            client,
            acao="eliminar_evento_interno_oficina",
            endpoint=f"/workshop/internal-events/{id_evento}",
            descricao=f"apagar o evento interno {id_evento} da agenda da oficina",
            confirm=confirm,
            corpo={"scope": alcance} if alcance else None,
        )

    @mcp.tool()
    async def converter_marcacao_crm_oficina(
        id_marcacao: int,
        assunto: str,
        inicio: str,
        fim: str,
        matricula: str | None = None,
        id_mecanico: int | None = None,
        id_cliente: int | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Transforma uma marcação da agenda CRM numa marcação de oficina, na
        mesma marcação (`POST /workshop/appointments/{id}/convert-from-crm`):
        o número, faltas, reagendamentos e relatório CRM mantêm-se e não se
        cria outra marcação. Valida as regras da agenda da oficina, pode abrir
        a Ordem de Serviço conforme as definições da agenda e envia as
        notificações pedidas, como ao criar. Os campos omitidos mantêm o valor
        guardado.

        Não se desfaz pela API, por isso por omissão (`confirm=False`) só
        simula; mostra a simulação ao utilizador e repete com `confirm=True`.

        Args:
            id_marcacao: ID da marcação CRM (ver `listar_marcacoes`).
            assunto: título.
            inicio: "AAAA-MM-DD HH:MM".
            fim: "AAAA-MM-DD HH:MM".
            matricula: matrícula de uma viatura registada.
            id_mecanico: mecânico ("id" de `listar_mecanicos`).
            id_cliente: cliente ("id" de `procurar_clientes`).
            extra: outros campos de `criar_marcacao_oficina` com os nomes da
                API (ex. "interventions", "reception_date", "delivery_date",
                "observations", "notify_send_email", "notify_send_sms").
            confirm: `False` (omissão) só simula; `True` converte a sério.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`: a
            marcação de oficina resultante.

        Erros:
            404 se a marcação não existir; 422 se não for uma marcação CRM ou
            não cumprir as regras da agenda (ex. "plan" não é aceite).
        """
        _validar_data_hora_marcacao(inicio, "inicio")
        _validar_data_hora_marcacao(fim, "fim")
        dados: dict[str, Any] = {"subject": assunto, "start": inicio, "end": fim}
        if matricula is not None:
            dados["vehicle_plate"] = matricula
        if id_mecanico is not None:
            dados["employee_id"] = id_mecanico
        if id_cliente is not None:
            dados["customer_id"] = id_cliente
        mesclar_extra(dados, extra)
        endpoint = f"/workshop/appointments/{id_marcacao}/convert-from-crm"
        if not confirm:
            return simular_escrita(
                f"converter a marcação CRM {id_marcacao} em marcação de oficina",
                "POST", endpoint, dados,
            )
        response = await client.post(endpoint, json=dados)
        return response.get("data", {}) if isinstance(response, dict) else {}

    registar_tools_eliminacao(
        mcp,
        client,
        eliminar_evento_interno_oficina,
        eliminar_marcacao_oficina,
        eliminar_nota_ordem_servico,
        eliminar_linha_extra_ordem_servico,
    )

    @mcp.tool()
    async def listar_artigos_aplicados_viatura(
        matricula: str,
        maximo_os_abertas: int = 10,
        excluir_estados: list[str] | None = None,
    ) -> dict[str, Any]:
        """Recomendada para "que peças/serviços já foram aplicados nesta
        viatura?": junta o histórico já faturado com as linhas das Ordens de
        Serviço ainda abertas da mesma viatura (`GET
        /workshop/vehicles/{matricula}/articles` + `GET /workshop/service-orders`
        filtrado por matrícula). Só o faturado: `listar_historico_artigos_viatura`.

        "Abertas" = OS fora de `excluir_estados`; por omissão assume os
        códigos FAC (faturada), ENT (entregue), ANU (anulada) e RAS
        (rascunho), e inclui as fechadas por faturar. Os códigos de estado
        variam por empresa: se `listar_estados_configurados_ordem_servico`
        mostrar outros, passa-os em `excluir_estados`. Cada OS detalhada é
        um pedido à API. Peças, serviços e mão-de-obra vêm misturados:
        distingue-os pelo artigo ("article_type" nas linhas extra, ou
        `obter_artigo`).

        Args:
            matricula: matrícula da viatura; aceita "34-FR-71", "34FR71" ou "34 fr 71" (convertido automaticamente).
            maximo_os_abertas: quantas OS abertas detalhar, das mais recentes
                para as mais antigas (omissão 10, máximo 20; valores acima
                contam como 20).
            excluir_estados: códigos de estado das OS que não contam como
                abertas ("code" de `listar_estados_configurados_ordem_servico`);
                omissão ["FAC", "ANU", "ENT", "RAS"].

        Returns:
            "faturados": lista do histórico faturado (como
            `listar_historico_artigos_viatura`); "em_os_abertas": lista de
            {"numero", "document_number", "status", "date", "linhas" (cada uma
            com "origem": "linha" ou "linha_extra", "article_id", "description",
            "quantity", "total_without_vat")}; "os_abertas_omitidas": `True` se
            havia mais OS abertas do que `maximo_os_abertas`.

        Erros:
            `ValueError` se `matricula` for vazia ou `excluir_estados` for
            uma lista vazia.
        """
        if not matricula.strip():
            raise ValueError('matricula não pode ser vazia — indica a matrícula (ex. "50-SS-88").')
        if excluir_estados is not None and not [e for e in excluir_estados if e.strip()]:
            raise ValueError(
                "excluir_estados não pode ser uma lista vazia — omite-o para usar "
                '["FAC", "ANU", "ENT", "RAS"] ou indica os códigos de '
                "listar_estados_configurados_ordem_servico."
            )
        # Cada OS aberta custa um GET: o máximo protege o limite de pedidos por minuto.
        maximo = max(1, min(maximo_os_abertas, _MAXIMO_OS_ABERTAS_DETALHADAS))
        excluidos = [e.strip() for e in (excluir_estados or _ESTADOS_OS_FECHADAS) if e.strip()]
        faturados = _lista(
            await client.get(
                f"/workshop/vehicles/{matricula}/articles",
                params={"account_update": "T", **_TUDO},
            )
        )
        lista = await client.get(
            "/workshop/service-orders",
            params={
                "plate": matricula,
                "status_not_in": ",".join(excluidos),
                "sort": "-date",
                "limit": maximo,
            },
        )
        abertas = lista.get("data", [])[:maximo]
        em_os_abertas = []
        for os_resumo in abertas:
            detalhe = (await client.get(f"/workshop/service-orders/{os_resumo['number']}")).get(
                "data", {}
            )
            linhas = [
                {"origem": origem, **linha}
                for origem, chave in (("linha", "lines"), ("linha_extra", "extra_lines"))
                for linha in (detalhe.get(chave) or [])
            ]
            em_os_abertas.append({
                "numero": os_resumo.get("number"),
                "document_number": os_resumo.get("document_number"),
                "status": os_resumo.get("status"),
                "date": os_resumo.get("date"),
                "linhas": linhas,
            })
        # "os_abertas_omitidas" primeiro: se a resposta for cortada, o aviso fica.
        return {
            "os_abertas_omitidas": bool(
                lista.get("meta", {}).get("next") or lista.get("meta", {}).get("has_more")
            ),
            "faturados": faturados,
            "em_os_abertas": em_os_abertas,
        }
