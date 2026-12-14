"""Tools MCP para os parâmetros de cada módulo (`GET`/`PATCH
/{módulo}/parameters`).

Confirmado no tenant de testes (2026-11-11): cada módulo devolve os
parâmetros agrupados por tema (`{"defaults": {"default_bank": ...}}`); o
`PATCH` recebe a mesma estrutura, só com o que muda, devolve os parâmetros
do módulo já atualizados e recusa com `422` ("Unknown parameter") nomes que
não conhece. Um módulo sem parâmetros devolve uma lista vazia.

O `PATCH` muda a configuração da empresa inteira, por isso simula por
omissão e mostra os valores atuais dos parâmetros pedidos.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import audit
from ..client import OfficegestClient
from ._shared import simular_escrita

# Nome no MCP → prefixo da rota na API.
_MODULOS = {
    "ams": "ams",
    "bancos": "banks",
    "compras": "purchases",
    "contabilidade": "accounting",
    "contratos": "contracts",
    "crm": "crm",
    "dms": "dms",
    "geral": "general",
    "hotelaria": "hotel",
    "manutencao": "mms",
    "marketplaces": "marketplaces",
    "oficina": "workshop",
    "pagamentos": "payments",
    "projetos": "pwm",
    "retalho": "retail",
    "rh": "hr",
    "social": "social",
    "stock": "stocks",
    "subscricoes": "subscriptions",
    "tickets": "tickets",
    "vendas": "sales",
    "verticais": "verticals",
    "wms": "wms",
}


def _endpoint(modulo: str) -> str:
    if modulo == "todos":
        return "/parameters"
    if modulo not in _MODULOS:
        raise ValueError(
            f"Módulo desconhecido: {modulo!r}. Usa um de: {', '.join(sorted(_MODULOS))}, "
            "ou \"todos\" para alterar parâmetros de vários módulos de uma vez."
        )
    return f"/{_MODULOS[modulo]}/parameters"


def _valores_atuais(atuais: Any, pedidos: dict[str, Any]) -> Any:
    """Os valores atuais só dos parâmetros pedidos, com a mesma estrutura."""
    if not isinstance(atuais, dict):
        return None
    resultado: dict[str, Any] = {}
    for chave, valor in pedidos.items():
        atual = atuais.get(chave)
        resultado[chave] = _valores_atuais(atual, valor) if isinstance(valor, dict) else atual
    return resultado


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def obter_parametros_modulo(modulo: str) -> dict[str, Any]:
        """Parâmetros de configuração de um módulo, agrupados por tema (`GET
        /{módulo}/parameters`), com os nomes que `atualizar_parametros_modulo`
        aceita. Para todos os módulos de uma vez, usa `obter_parametros`.

        Args:
            modulo: um de "ams", "bancos", "compras", "contabilidade",
                "contratos", "crm", "dms", "geral", "hotelaria", "manutencao",
                "marketplaces", "oficina", "pagamentos", "projetos", "retalho",
                "rh", "social", "stock", "subscricoes", "tickets", "vendas",
                "verticais", "wms".

        Returns:
            {"modulo", "parametros"}: "parametros" é um objeto por tema (ex.
            {"defaults": {"default_bank": "CXC"}}), ou lista vazia se o módulo
            não tiver parâmetros.

        Erros:
            Erro local se o módulo não existir. 403 se o módulo não estiver
            ativo ou o utilizador não puder ver a configuração.
        """
        if modulo == "todos":
            raise ValueError("Para todos os módulos de uma vez, usa `obter_parametros`.")
        response = await client.get(_endpoint(modulo))
        return {"modulo": modulo, "parametros": (response or {}).get("data")}

    @mcp.tool()
    async def atualizar_parametros_modulo(
        modulo: str,
        valores: dict[str, Any],
        substituir: bool = False,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Altera parâmetros de configuração de um módulo (`PATCH
        /{módulo}/parameters`; com `modulo="todos"`, `PATCH /parameters`). Muda
        a configuração da empresa inteira: por omissão (`confirm=False`) só
        simula e mostra os valores atuais dos parâmetros pedidos. Vê os nomes
        e a estrutura em `obter_parametros_modulo` antes.

        Args:
            modulo: módulo, com os nomes de `obter_parametros_modulo`, ou
                "todos" para mudar parâmetros de vários módulos de uma vez
                (estrutura de `obter_parametros`).
            valores: só os parâmetros a mudar, agrupados por tema como na
                leitura, ex. {"defaults": {"default_bank": "CXC"}}.
            substituir: só para "crm": `True` substitui a configuração toda
                (`PUT /crm/parameters`) em vez de mudar só o que vai em
                `valores`.
            confirm: `False` (omissão) só simula; `True` altera.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "valores_atuais".
            Com `confirm=True`: {"modulo", "parametros"} já atualizados.

        Erros:
            Erro local se o módulo não existir ou `valores` vier vazio. 422 se
            um nome não existir ("Unknown parameter") ou um valor for
            inválido. 403 sem o privilégio de configuração.
        """
        endpoint = _endpoint(modulo)
        if not valores:
            raise ValueError("`valores` não pode vir vazio: indica só os parâmetros a mudar.")
        if substituir and modulo != "crm":
            raise ValueError("`substituir=True` só existe para o módulo \"crm\".")
        metodo = "PUT" if substituir else "PATCH"
        if not confirm:
            atuais = (await client.get(endpoint) or {}).get("data")
            return simular_escrita(
                f"alterar parâmetros do módulo {modulo} (configuração da empresa inteira)",
                metodo,
                endpoint,
                valores,
                valores_atuais=_valores_atuais(atuais, valores),
            )
        if substituir:
            response = await client.put(endpoint, json=valores)
        else:
            response = await client.patch(endpoint, json=valores)
        audit.registar(
            "atualizar_parametros_modulo",
            utilizador_id=client.user_id,
            detalhe={"modulo": modulo, "temas": sorted(valores), "metodo": metodo},
        )
        return {"modulo": modulo, "parametros": (response or {}).get("data")}
