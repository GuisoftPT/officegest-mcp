"""Ajudas comuns aos relatórios de totais por grupo de vendas e de compras:
filtros por marca, família e tipo de artigo, junção das páginas, ordenação,
totais e período usado.
"""

from __future__ import annotations

import datetime
from collections.abc import Awaitable, Callable
from typing import Any

from ..client import OfficegestClient

MAX_ARTIGOS_FILTRO = 50  # a API recusa mais valores num filtro de lista
MAX_PAGINAS_GRUPOS = 20
MAX_ARTIGOS_MARCA_OU_TIPO = 1000
CAMPOS_SOMA = ("quantity", "total_without_vat", "vat_value", "total")


def numero(valor: Any) -> float:
    try:
        return float(valor)
    except (TypeError, ValueError):
        return 0.0


def meta(response: Any) -> dict[str, Any]:
    dados = response.get("meta") if isinstance(response, dict) else None
    return dados if isinstance(dados, dict) else {}


def periodo(data_inicio: str | None, data_fim: str | None) -> dict[str, str | None]:
    """Período que a API aplica: sem datas, o mês corrente até hoje; com
    uma só data, o outro lado fica sem limite (`None`)."""
    if data_inicio is None and data_fim is None:
        hoje = datetime.date.today()
        return {"inicio": hoje.replace(day=1).isoformat(), "fim": hoje.isoformat()}
    return {"inicio": data_inicio, "fim": data_fim}


async def _lista_completa(client: OfficegestClient, endpoint: str, params: dict[str, Any]) -> list[Any]:
    """Todas as páginas de uma listagem, por cursor ou por página."""
    params = dict(params)
    itens: list[Any] = []
    for _ in range(100):
        response = await client.get(endpoint, params=params)
        dados = response.get("data", []) if isinstance(response, dict) else []
        itens += dados if isinstance(dados, list) else []
        info = meta(response)
        if not info.get("has_more") or not dados:
            break
        if info.get("next"):
            params["cursor"] = info["next"]
        else:
            params["page"] = int(params.get("page", 1)) + 1
        if len(itens) > MAX_ARTIGOS_MARCA_OU_TIPO and endpoint.endswith("/articles"):
            break
    return itens


def _escolher(pedido: str, opcoes: list[dict[str, Any]], tipo: str, tool: str) -> dict[str, Any]:
    """A opção cujo código ou nome corresponde ao pedido: código exato,
    nome exato e, por fim, um único nome que contenha o texto."""
    texto = pedido.strip()
    alvo = texto.casefold()
    for criterio in (
        lambda o: str(o.get("id", "")) == texto,
        lambda o: str(o.get("id", "")).casefold() == alvo,
        lambda o: str(o.get("name", "")).strip().casefold() == alvo,
    ):
        iguais = [o for o in opcoes if criterio(o)]
        if len(iguais) == 1:
            return iguais[0]
    parecidas = [o for o in opcoes if alvo and alvo in str(o.get("name", "")).casefold()]
    if len(parecidas) == 1:
        return parecidas[0]
    if not parecidas:
        raise ValueError(f"Não existe nenhuma {tipo} chamada '{texto}' (ver {tool}).")
    nomes = ", ".join(f"{o.get('id')} - {o.get('name')}" for o in parecidas[:10])
    raise ValueError(f"Há várias {tipo}s parecidas com '{texto}': {nomes}. Indica o código.")


async def codigos_familias(client: OfficegestClient, familias: list[str] | None) -> list[str] | None:
    """Códigos das famílias pedidas, aceitando o código ou o nome."""
    if not familias:
        return None
    opcoes = [f for f in await _lista_completa(client, "/stocks/families", {"limit": 250}) if isinstance(f, dict)]
    return [str(_escolher(f, opcoes, "família", "listar_familias")["id"]) for f in familias]


async def id_marca(client: OfficegestClient, marca: str) -> int:
    """ID de uma marca de artigo a partir do ID ou do nome."""
    texto = marca.strip()
    if texto.isdigit():
        return int(texto)
    # Pesquisa pelo nome (todas as páginas); se a pesquisa não devolver nada,
    # percorre a lista completa antes de concluir que a marca não existe.
    opcoes = [
        m for m in await _lista_completa(client, "/stocks/brands", {"search": texto, "limit": 250})
        if isinstance(m, dict)
    ]
    if not opcoes:
        opcoes = [
            m for m in await _lista_completa(client, "/stocks/brands", {"limit": 250})
            if isinstance(m, dict)
        ]
    return int(_escolher(texto, opcoes, "marca", "listar_marcas_artigo")["id"])


async def artigos_a_filtrar(
    client: OfficegestClient,
    artigos: list[str] | None,
    marca: str | None,
    tipo_artigo: str | None,
) -> list[str] | None:
    """Códigos de artigo a usar no filtro: os indicados e/ou os da marca e do
    tipo pedidos. `None` = sem filtro de artigos."""
    if marca is None and tipo_artigo is None:
        return list(artigos) if artigos else None
    params: dict[str, Any] = {"limit": 250}
    if marca is not None:
        params["brand_id"] = await id_marca(client, marca)
    tipo = {"servicos": "S", "produtos": "N"}.get(tipo_artigo or "")
    if tipo is not None:
        params["article_type"] = tipo
    codigos = [
        str(a["id"]) for a in await _lista_completa(client, "/stocks/articles", params)
        if isinstance(a, dict) and a.get("id") is not None
        and (tipo is None or a.get("article_type") in (None, tipo))
        # Códigos só com pontuação (".", "-") são linhas de texto livre.
        and any(ch.isalnum() for ch in str(a["id"]))
    ]
    if len(codigos) > MAX_ARTIGOS_MARCA_OU_TIPO:
        raise ValueError(
            f"Mais de {MAX_ARTIGOS_MARCA_OU_TIPO} artigos com esta marca/tipo: agrupa por "
            "\"brand\" ou filtra por familias em vez disso."
        )
    if artigos:
        pedidos = set(artigos)
        codigos = [c for c in codigos if c in pedidos]
    return codigos


def _somar_grupo(juntos: dict[Any, dict[str, Any]], grupo: Any) -> None:
    if not isinstance(grupo, dict):
        return
    chave = grupo.get("name")
    if chave not in juntos:
        juntos[chave] = dict(grupo)
        return
    atual = juntos[chave]
    for campo in CAMPOS_SOMA:
        atual[campo] = round(numero(atual.get(campo)) + numero(grupo.get(campo)), 4)


async def juntar_grupos(
    obter: Callable[[dict[str, Any]], Awaitable[Any]],
    params: dict[str, Any],
    codigos: list[str] | None,
) -> list[dict[str, Any]]:
    """Lê todas as páginas (e os lotes de 50 artigos, quando há filtro de
    artigos) e soma os grupos com o mesmo nome."""
    lotes: list[list[str] | None] = (
        [None] if codigos is None
        else [codigos[i:i + MAX_ARTIGOS_FILTRO] for i in range(0, len(codigos), MAX_ARTIGOS_FILTRO)]
    )
    juntos: dict[Any, dict[str, Any]] = {}
    for lote in lotes:
        base = dict(params, limit=250)
        if lote:
            base["filter[articles][]"] = lote
        for pagina in range(1, MAX_PAGINAS_GRUPOS + 1):
            response = await obter(dict(base, page=pagina))
            dados = response.get("data", []) if isinstance(response, dict) else (response or [])
            for grupo in dados:
                _somar_grupo(juntos, grupo)
            if not meta(response).get("has_more") or len(dados) < 250:
                break
        else:
            raise ValueError(
                f"Mais de {MAX_PAGINAS_GRUPOS * 250} grupos: reduz o período ou filtra mais."
            )
    return list(juntos.values())


def ordenar_e_paginar(
    grupos: list[dict[str, Any]],
    ordenar_por: str,
    limit: int | None,
    page: int | None,
) -> tuple[list[dict[str, Any]], dict[str, float], bool]:
    """Ordena do maior para o menor, soma os totais de todos os grupos e
    devolve a página pedida, os totais e se há mais grupos."""
    campo = "quantity" if ordenar_por == "quantidade" else "total_without_vat"
    grupos = sorted(grupos, key=lambda g: numero(g.get(campo)), reverse=True)
    totais = {c: round(sum(numero(g.get(c)) for g in grupos), 2) for c in CAMPOS_SOMA}
    por_pagina = limit or 50
    inicio = ((page or 1) - 1) * por_pagina
    return grupos[inicio:inicio + por_pagina], totais, inicio + por_pagina < len(grupos)
