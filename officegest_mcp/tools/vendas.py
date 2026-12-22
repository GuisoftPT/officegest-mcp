"""Tools MCP para os documentos de venda (`sales`): pesquisa, detalhe,
criação de rascunhos, emissão, notas de crédito, anulação, envio por email
e PDF. A emissão e a anulação só se registam com `OFFICEGEST_ALLOW_EMIT`.
"""

from __future__ import annotations

import base64
import datetime
import logging
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from .. import audit
from ..client import OfficegestClient
from ._shared import (
    aviso_linhas_criadas,
    distinguir_linhas_repetidas,
    linhas_simplificadas,
    executar_eliminacao,
    mesclar_extra,
    nao_encontrado,
    normalizar_series_lote,
    obter_ou_404,
    registar_tools_eliminacao,
    resolver_numero_documento,
    segmento_artigo,
    simular_escrita,
    validar_data_iso,
)
from ..errors import OfficegestAPIError, OfficegestNotFoundError

logger = logging.getLogger("officegest_mcp.tools.vendas")


def _numero(valor: Any) -> Decimal | None:
    """`valor` como `Decimal` finito, ou `None` se não for um número
    (texto não numérico, booleano, `None`, NaN/infinito)."""
    if valor is None or isinstance(valor, bool):
        return None
    try:
        numero = Decimal(str(valor))
    except InvalidOperation:
        return None
    return numero if numero.is_finite() else None


def _estimar_total_sem_iva(linhas: list[dict[str, Any]]) -> float | None:
    """Estimativa best-effort do total SEM IVA de uma lista de linhas —
    usada só no modo `confirm=False` (simulação), nunca no resultado
    real (esse vem sempre da API). Assume descontos em cascata
    (`preco * (1-d1%) * (1-d2%) * ... * (1-d5%)`) — convenção comercial
    comum, mas NUNCA confirmada contra a API para o caso de vários
    descontos simultaneamente não-zero (todos os exemplos reais vistos
    neste projeto só tinham `discount` preenchido, os outros 4 a
    zero). Documentado como estimativa aproximada, não um valor
    oficial.

    `None` quando alguma linha não tem preço sem IVA ("sellingprice")
    ou quantidade numéricos (ex. linha só com "sellingpricewithvat"):
    contá-la como 0 daria um total errado com aspeto de certo."""
    # Em Decimal (a partir do texto dos números) e arredondado "half up", como
    # na faturação: 3 x 118,965 = 356,895 → 356,90 (em float daria 356,89).
    total = Decimal(0)
    for linha in linhas:
        quantidade = _numero(linha.get("quantity"))
        preco = _numero(linha.get("sellingprice"))
        if quantidade is None or preco is None:
            return None
        fator = Decimal(1)
        for campo in _CAMPOS_DESCONTO:
            fator *= 1 - (_numero(linha.get(campo)) or Decimal(0)) / 100
        total += quantidade * preco * fator
    return float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _estimativa_simulacao(
    linhas: list[dict[str, Any]], extra: dict[str, Any] | None
) -> dict[str, Any]:
    """Total estimado da simulação ("total_estimado_sem_iva") e, quando a
    estimativa não é completa, "nota_estimativa" a dizer porquê. O desconto do
    cabeçalho (em `extra`) não entra: o seu efeito nos totais nunca foi
    confirmado contra a API."""
    total = _estimar_total_sem_iva(linhas)
    resultado: dict[str, Any] = {"total_estimado_sem_iva": total}
    if total is None:
        resultado["nota_estimativa"] = (
            "Sem estimativa: há linhas sem \"sellingprice\" (preço sem IVA) "
            "numérico, ex. só com \"sellingpricewithvat\". O total real vem "
            "da API ao emitir."
        )
        return resultado
    descontos_cabecalho = sorted(k for k in (extra or {}) if "discount" in str(k).lower())
    if descontos_cabecalho:
        resultado["nota_estimativa"] = (
            f"A estimativa não inclui o desconto do cabeçalho {descontos_cabecalho} "
            "indicado em extra; o total real vem da API ao emitir."
        )
    return resultado


# Nomes de campo de `POST /sales/documents/{tipo}`: a API aceita os antigos
# só até 2027-02-28. O MCP trabalha com os antigos (os mesmos dos rascunhos e
# recibos, que não mudaram), aceita os novos do agente, e envia os novos.
_NOMES_NOVOS_DOCUMENTO = {
    "idcustomer": "customer_id",
    "customertaxid": "customer_tax_id",
    "paymentmethod": "payment_method",
    "documentnumber": "document_number",
}
_NOMES_NOVOS_LINHA = {
    "idarticle": "article_id",
    "sellingprice": "selling_price",
    "sellingpricewithvat": "selling_price_with_vat",
    "vatid": "vat_id",
}


def _renomear(dados: dict[str, Any], nomes: dict[str, str]) -> dict[str, Any]:
    novo = dict(dados)
    for antigo, atual in nomes.items():
        if antigo in novo:
            valor = novo.pop(antigo)
            novo.setdefault(atual, valor)
    return novo


# Nomes das linhas na versão anterior da criação simplificada.
_NOMES_LINHA_SIMPLIFICADA_ANTIGOS = {"article_id": "idarticle", "selling_price": "sellingprice"}


def _linhas_nomes_internos(linhas: list[Any]) -> list[Any]:
    """Aceita linhas com os nomes novos da API ("article_id",
    "selling_price"...) e devolve-as com os nomes que o MCP usa."""
    inverso = {atual: antigo for antigo, atual in _NOMES_NOVOS_LINHA.items()}
    return [_renomear(linha, inverso) if isinstance(linha, dict) else linha for linha in linhas]


def _corpo_documento_venda(dados: dict[str, Any]) -> dict[str, Any]:
    """Corpo de `POST /sales/documents/{tipo}` com os nomes de campo atuais."""
    corpo = _renomear(dados, _NOMES_NOVOS_DOCUMENTO)
    if isinstance(corpo.get("lines"), list):
        corpo["lines"] = [
            _renomear(linha, _NOMES_NOVOS_LINHA) if isinstance(linha, dict) else linha
            for linha in corpo["lines"]
        ]
    return corpo


def _texto_quantidade(quantidade: float) -> str:
    """Quantidade em texto sem ".0" nos inteiros (2.0 → "2"), como a API a
    espera em "qty"."""
    if isinstance(quantidade, float) and quantidade.is_integer():
        return str(int(quantidade))
    return str(quantidade)


def _validar_linhas_venda(linhas: list[dict[str, Any]]) -> None:
    """Recusa, antes de qualquer pedido, linhas que a API aceitaria mal:
    quantidade em texto ou negativa (a API dá um 422 genérico sem indicar
    o campo) e preços negativos (um crédito emite-se como Nota de
    Crédito, não com valores negativos)."""
    for indice, linha in enumerate(linhas):
        if not isinstance(linha, dict):
            raise ValueError(
                f"linhas[{indice}] tem de ser um objeto, ex. "
                '{"idarticle": "REF-001", "quantity": 2}.'
            )
        quantidade = linha.get("quantity")
        if quantidade is not None and (
            isinstance(quantidade, bool) or not isinstance(quantidade, (int, float))
        ):
            raise ValueError(
                f"linhas[{indice}].quantity={quantidade!r} tem de ser um número "
                "(ex. 2 ou 1.5), não texto."
            )
        if quantidade is not None and quantidade < 0:
            raise ValueError(
                f"linhas[{indice}].quantity={quantidade!r} é "
                "negativa — a API rejeita isto com um 422 genérico "
                "('Error creating document') sem indicar o campo. Usa um "
                "valor positivo."
            )
        for campo in ("sellingprice", "sellingpricewithvat"):
            if campo not in linha:
                continue
            preco = _numero(linha[campo])
            if preco is None:
                raise ValueError(
                    f"linhas[{indice}].{campo}={linha[campo]!r} tem de ser um "
                    "número (ex. 10 ou 12.5)."
                )
            if preco < 0:
                raise ValueError(
                    f"linhas[{indice}].{campo}={linha[campo]!r} é negativo. Para "
                    "creditar valores emite uma Nota de Crédito "
                    "(criar_nota_credito), não preços negativos."
                )


def _preparar_series_isencao(linhas: list[Any], chave_isencao: str = "re") -> list[Any]:
    """Séries e lote com os nomes que a API de vendas aceita
    ("serialnumbers", "lote") e o motivo de isenção de IVA em texto (a API
    recusa-o como número), aceitando "re" ou "vat_exemption_code"."""
    linhas = normalizar_series_lote(linhas, "serialnumbers", "lote")
    outra = "vat_exemption_code" if chave_isencao == "re" else "re"
    resultado: list[Any] = []
    for linha in linhas:
        if isinstance(linha, dict) and (outra in linha or chave_isencao in linha):
            linha = dict(linha)
            valor = linha.pop(outra, None)
            if linha.get(chave_isencao) is None:
                linha[chave_isencao] = valor
            if linha[chave_isencao] is not None:
                linha[chave_isencao] = str(linha[chave_isencao]).strip()
        resultado.append(linha)
    return resultado


_MAX_ARTIGOS_DIAGNOSTICO = 20


async def _series_fora_de_stock(client: OfficegestClient, artigo: str, series: list[Any]) -> list[str]:
    """Números de série do artigo que a API diz não estarem em stock."""
    fora: list[str] = []
    for serie in series[:_MAX_ARTIGOS_DIAGNOSTICO]:
        try:
            resposta = await client.get(
                f"/stocks/articles/{segmento_artigo(artigo)}/serial-numbers", params={"serial_number": str(serie)}
            )
        except (OfficegestAPIError, ValueError):
            continue
        registos = resposta.get("data") or []
        if registos and not any(r.get("in_stock") for r in registos):
            fora.append(str(serie))
    return fora


async def _diagnosticar_erro_linhas(
    client: OfficegestClient, linhas: list[Any], erro: OfficegestAPIError
) -> OfficegestAPIError:
    """Perante o 422 genérico ("Error creating document"), consulta os
    artigos das linhas e diz o que falta: números de série, lote ou motivo
    de isenção. Sem nada a apontar, devolve o erro original."""
    if erro.status_code != 422 or "Error creating document" not in str(erro):
        return erro
    em_falta: list[str] = []
    vistos: set[str] = set()
    for linha in linhas:
        if not isinstance(linha, dict):
            continue
        artigo = str(linha.get("idarticle") or linha.get("article_id") or "")
        if not artigo or artigo == "." or artigo in vistos or len(vistos) >= _MAX_ARTIGOS_DIAGNOSTICO:
            continue
        vistos.add(artigo)
        try:
            dados = (await client.get(f"/stocks/articles/{segmento_artigo(artigo)}")).get("data", {})
        except (OfficegestAPIError, ValueError):
            continue
        do_artigo = [
            x for x in linhas
            if isinstance(x, dict) and str(x.get("idarticle") or x.get("article_id")) == artigo
        ]
        if dados.get("use_serial_numbers") and any(not x.get("serialnumbers") for x in do_artigo):
            em_falta.append(f"'{artigo}' usa números de série: cada linha leva \"serialnumbers\", um por unidade")
        elif dados.get("use_serial_numbers"):
            fora = await _series_fora_de_stock(
                client, artigo, [s for x in do_artigo for s in x.get("serialnumbers") or []]
            )
            if fora:
                em_falta.append(
                    f"os números de série {', '.join(fora)} de '{artigo}' não estão em stock, e a "
                    "API só os aceita em stock, mesmo numa devolução (uma NC de um artigo "
                    "vendido com número de série tem de ser feita na aplicação)"
                )
        if dados.get("use_lots") and any(not x.get("lote") for x in do_artigo):
            em_falta.append(f"'{artigo}' usa lotes: cada linha leva \"lote\" (ver listar_lotes_artigo)")
    if not em_falta:
        return erro
    return OfficegestAPIError(
        status_code=erro.status_code,
        message=f"{erro} — provável causa: " + "; ".join(em_falta) + ".",
        endpoint=erro.endpoint,
        body=erro.body,
    )


def _resposta_simulacao(
    descricao_acao: str, payload: dict[str, Any], **extra: Any
) -> dict[str, Any]:
    """Resposta padrão de `confirm=False` (simulação) nas 6 tools de
    emissão/anulação de documentos fiscais. Simula por omissão (em vez
    de recusar): dá ao agente informação
    suficiente para decidir se deve repetir a chamada com
    `confirm=True`, em vez de um erro sem contexto."""
    return {
        "simulacao": True,
        "aviso": (
            f"Nenhuma alteração foi feita. Isto é uma simulação de: {descricao_acao}. "
            "Passa confirm=True para executar a sério."
        ),
        "payload_que_seria_enviado": payload,
        **extra,
    }

# Limite de páginas de 250 que `listar_pagamentos_pendentes` junta (25 000
# documentos), para um tenant enorme não prender a tool.
_MAX_PAGINAS_PENDENTES = 100

# Formato do PDF pedido a `GET /sales/{documents,drafts,receipts}/{tipo}/{n}`
# (parâmetro `print`).
_CODIGOS_PDF = {"A4": "A", "talao": "T", "original": "O"}


# 5 campos de desconto por linha (confirmado no tenant de testes). Usado por `criar_nota_credito` e `clonar_documento_venda` —
# extraído aqui para os dois nunca divergirem.
_CAMPOS_DESCONTO = ("discount", "discount2", "discount3", "discount4", "discount5")


def _copiar_linha(
    linha_original: dict[str, Any],
    *,
    quantidade: Any = None,
    preco_unitario: Any = None,
    incluir_referencia_origem: bool = False,
) -> dict[str, Any]:
    """Constrói uma linha nova a partir de uma linha original, copiando
    sempre `idarticle` e os 5 campos de desconto — nunca ao preço de
    tabela sem desconto.

    `incluir_referencia_origem=True` carrega `number_ori`/`type_ori`/
    `line_ori` da linha original, SE tiverem um valor real (não `None`)
    — usado por `clonar_documento_venda` para preservar a cadeia de
    origem ao clonar uma Nota de Crédito que já credita outra coisa;
    nunca envia estes campos como `null` explícito (a maioria dos tipos
    de documento não os espera de todo)."""
    if quantidade is not None and quantidade < 0:
        raise ValueError(
            f"quantidade={quantidade!r} é negativa — a API rejeita isto "
            "com um 422 genérico ('Error creating document') sem indicar o "
            "campo. Usa um valor positivo."
        )
    if preco_unitario is not None:
        preco = _numero(preco_unitario)
        if preco is None or preco < 0:
            raise ValueError(
                f"preco_unitario={preco_unitario!r} tem de ser um número não "
                "negativo (preço sem IVA). Para creditar valores emite uma Nota "
                "de Crédito (criar_nota_credito), não preços negativos."
            )
    (linha_original,) = _linhas_nomes_internos([linha_original])
    linha = {
        "idarticle": linha_original["idarticle"],
        "quantity": quantidade if quantidade is not None else linha_original["quantity"],
        "sellingprice": (
            preco_unitario if preco_unitario is not None else linha_original["sellingprice"]
        ),
    }
    for campo in _CAMPOS_DESCONTO:
        if campo in linha_original:
            linha[campo] = linha_original[campo]
    if incluir_referencia_origem:
        for campo in ("number_ori", "type_ori", "line_ori"):
            if linha_original.get(campo) is not None:
                linha[campo] = linha_original[campo]
    return linha


async def _mapa_taxas_iva(
    client: OfficegestClient, linhas_originais: dict[Any, dict[str, Any]]
) -> dict[Decimal, list[str]]:
    """Códigos de IVA por taxa (`GET /tables/vats`). As linhas de um
    documento trazem só a taxa ("vat"); sem o código, a linha copiada sairia
    com o IVA da ficha do artigo. Vazio se nenhuma linha tiver taxa."""
    if not any(linha.get("vat") is not None for linha in linhas_originais.values()):
        return {}
    try:
        resposta = await client.get("/tables/vats", params={"limit": 250})
    except OfficegestAPIError:
        return {}
    mapa: dict[Decimal, list[str]] = {}
    for taxa in resposta.get("data") or []:
        valor = _numero(taxa.get("value"))
        if valor is not None and taxa.get("id") is not None:
            mapa.setdefault(valor, []).append(str(taxa["id"]))
    return mapa


def _series_da_linha(linhas_originais: dict[Any, dict[str, Any]], numero_linha: Any) -> list[str]:
    """Números de série de uma linha do original: a API acrescenta-os na
    linha informativa seguinte ("NS: SN1;SN2")."""
    try:
        seguinte = linhas_originais.get(int(numero_linha) + 1)
    except (TypeError, ValueError):
        return []
    descricao = str((seguinte or {}).get("description") or "")
    if (seguinte or {}).get("idarticle") != "." or not descricao.startswith("NS:"):
        return []
    return [s.strip() for s in descricao[3:].split(";") if s.strip()]


def _completar_linha_copiada(
    linha: dict[str, Any],
    pedido: dict[str, Any],
    linha_original: dict[str, Any],
    linhas_originais: dict[Any, dict[str, Any]],
    mapa_iva: dict[Decimal, list[str]],
    *,
    series_do_original: bool,
) -> dict[str, Any]:
    """Acrescenta a uma linha copiada o IVA e o motivo de isenção do
    original, e os números de série e o lote (do pedido ou, numa NC da
    quantidade toda, os do original)."""
    taxa = _numero(linha_original.get("vat"))
    codigos = mapa_iva.get(taxa, []) if taxa is not None else []
    if len(codigos) == 1:
        linha["vatid"] = codigos[0]
    if linha_original.get("re") not in (None, ""):
        linha["re"] = str(linha_original["re"])
    if pedido.get("lote") is not None:
        linha["lote"] = pedido["lote"]
    if pedido.get("numeros_serie") is not None:
        linha["serialnumbers"] = pedido["numeros_serie"]
    elif series_do_original:
        series = _series_da_linha(linhas_originais, pedido["linha_original"])
        if series:
            if _numero(linha["quantity"]) != _numero(linha_original.get("quantity")):
                raise ValueError(
                    f"A linha_original {pedido['linha_original']!r} tem números de série "
                    f"({', '.join(series)}): indica em \"numeros_serie\" os da quantidade "
                    "a creditar."
                )
            linha["serialnumbers"] = series
    return linha


def _pedidos_de_linhas(
    linhas: list[dict[str, Any]] | None,
    linhas_originais: dict[Any, dict[str, Any]],
    verbo: str,
) -> list[dict[str, Any]]:
    """Pedidos de linha de `criar_nota_credito`/`clonar_documento_venda`:
    sem `linhas`, todas as linhas do original exceto as informativas
    (idarticle "."), com quantidade 0 ou com total sem IVA 0; com
    `linhas`, valida que cada uma traz "linha_original"."""
    if linhas is None:
        return [
            {"linha_original": numero}
            for numero, linha in linhas_originais.items()
            if linha.get("idarticle") != "."
            and linha.get("quantity") != 0
            and linha.get("totalwithoutvat") != 0
        ]
    if not linhas:
        raise ValueError(
            f"linhas=[] não indica nenhuma linha. Omite `linhas` para {verbo} "
            "todas as linhas do original, ou passa pelo menos uma "
            '{"linha_original": N}.'
        )
    for indice, pedido in enumerate(linhas):
        if not isinstance(pedido, dict) or "linha_original" not in pedido:
            raise ValueError(
                f'linhas[{indice}] não tem "linha_original" (o "linenumber" da '
                "linha em obter_documento_venda; a primeira é 1). Ex. "
                '{"linha_original": 1, "quantidade": 2}.'
            )
    return linhas


# Cabeçalho de `POST /sales/drafts/{tipo}`: só estes campos chegam ao
# rascunho (nomes atuais e os antigos que a API ainda converte); os outros
# perdem-se sem erro, por isso a tool recusa-os.
_EXTRA_RASCUNHO_VENDA = frozenset({
    "payment_method", "paymentmethod", "paymenttype", "delivery_mode", "deliverymode",
    "commission_type", "comissiontype", "campaign_code", "campaigncode",
    "business_opportunity", "businessopportunity", "current_km", "currentkm",
    "discount", "discount_2", "discount2", "date", "serie", "currency", "observations",
    "internal_observations", "address_invoice_id", "address_delivery_id", "address_ent_id",
    "address_shipping_id", "invoice_address", "invoice_city", "invoice_zipcode",
    "invoice_country", "delivery_address", "delivery_city", "delivery_zipcode",
    "delivery_country", "load_address", "load_city", "load_zipcode", "load_country",
    "plate", "vehicle", "reference", "relation", "entry_store_id", "pwm_process_id",
    "mms_occurrence", "number_on_supplier", "origin", "id_web", "cash_register",
    "cashregister", "payment_term", "vendor_code", "vendorcode", "document_number",
    "documentnumber", "hash_control", "hashcontrol", "num_serie_ext", "serie_ext",
    "type_serie_ext", "systemdate", "hash",
})
# Nas linhas dos rascunhos os descontos 2 a 5 chamam-se "discount_2".."discount_5"
# (nos documentos finais, "discount2".."discount5"); o outro nome perde-se.
_DESCONTOS_LINHA_RASCUNHO = {f"discount{n}": f"discount_{n}" for n in range(2, 6)}


def _recusar_email_ou_extra_rascunho(
    enviar_por_email: bool | None, email_destino: str | None, extra: dict[str, Any] | None
) -> None:
    """Os rascunhos de venda não são enviados por email pela API, e os campos
    de cabeçalho fora da lista perdem-se: recusa em vez de fingir que fez."""
    pede_email = bool(enviar_por_email) or email_destino is not None or any(
        chave in (extra or {}) for chave in ("sendemail", "email")
    )
    if pede_email:
        raise ValueError(
            "A API não envia rascunhos de venda por email (o pedido de envio seria "
            "ignorado). Cria o rascunho sem email; para enviar, emite o documento com "
            "criar_documento_venda (enviar_por_email), ou envia o link do PDF "
            "com enviar_email."
        )
    cliente = sorted(set(extra or {}) & {"customer_id", "customer_tax_id", "customertaxid"})
    if cliente:
        raise ValueError(
            f"extra tem {cliente}, que substituiria o cliente: indica-o só em id_cliente."
        )
    ignoradas = sorted(set(extra or {}) - _EXTRA_RASCUNHO_VENDA)
    if ignoradas:
        raise ValueError(
            f"extra tem {ignoradas}, que a API não guarda num rascunho de venda (perdia-se "
            "sem erro). Exemplos aceites: observations, internal_observations, date, serie, "
            "discount, discount_2, payment_method, delivery_mode, reference, relation, "
            "plate, address_invoice_id, address_delivery_id."
        )


def _descontos_linha_rascunho(linhas: list[Any]) -> list[Any]:
    """Converte "discount2".."discount5" das linhas nos nomes dos rascunhos
    ("discount_2".."discount_5"); recusa os dois nomes com valores diferentes."""
    resultado: list[Any] = []
    for indice, linha in enumerate(linhas):
        if isinstance(linha, dict) and any(k in linha for k in _DESCONTOS_LINHA_RASCUNHO):
            linha = dict(linha)
            for antigo, atual in _DESCONTOS_LINHA_RASCUNHO.items():
                if antigo not in linha:
                    continue
                valor = linha.pop(antigo)
                if atual in linha and _numero(linha[atual]) != _numero(valor):
                    raise ValueError(
                        f"linhas[{indice}]: '{antigo}' e '{atual}' têm valores diferentes; "
                        f"indica só '{atual}'."
                    )
                linha.setdefault(atual, valor)
        resultado.append(linha)
    return resultado


# Páginas de 250 que `listar_recibos` lê de um cliente para filtrar estado e
# datas do lado do MCP (10 000 recibos).
_MAX_PAGINAS_RECIBOS_CLIENTE = 40


def _recibo_corresponde(
    recibo: dict[str, Any],
    id_cliente: int,
    estado: str | None,
    data_inicio: str | None,
    data_fim: str | None,
) -> bool:
    """Se o recibo é do cliente e cumpre o estado e as datas pedidos."""
    if not isinstance(recibo, dict) or str(recibo.get("customer_id")) != str(id_cliente):
        return False
    if estado and str(recibo.get("state") or "").strip().upper() != estado.strip().upper():
        return False
    data = str(recibo.get("date") or "")[:10]
    if data_inicio and data < data_inicio:
        return False
    return not (data_fim and data > data_fim)


def _recusar_linhas_repetidas(pedidos: list[dict[str, Any]]) -> None:
    """Numa NC, duas entradas com a mesma "linha_original" levariam o mesmo
    `line_ori` e a API descartaria uma em silêncio: recusa e pede uma só
    entrada com a quantidade junta."""
    por_linha: dict[Any, list[Any]] = {}
    for pedido in pedidos:
        por_linha.setdefault(pedido["linha_original"], []).append(pedido.get("quantidade"))
    for numero_linha, quantidades in por_linha.items():
        if len(quantidades) < 2:
            continue
        sugestao = ""
        numeros = [_numero(q) for q in quantidades]
        if all(n is not None for n in numeros):
            soma = sum((n for n in numeros if n is not None), Decimal(0))
            sugestao = f' (ex. {{"linha_original": {numero_linha!r}, "quantidade": {soma}}})'
        raise ValueError(
            f"A linha_original {numero_linha!r} aparece {len(quantidades)} vezes em "
            f"`linhas` (quantidades {quantidades}). Junta-as numa só entrada com a "
            f"quantidade total{sugestao}: a API descartaria uma delas em silêncio."
        )


def _recusar_acima_do_original(pedido: dict[str, Any], linha_original: dict[str, Any]) -> None:
    """Uma NC não credita mais do que a linha original faturou: quantidade
    ou preço unitário acima do original são recusados antes de emitir."""
    for chave, campo, nome in (
        ("quantidade", "quantity", "quantidade"),
        ("preco_unitario", "sellingprice", "preço unitário sem IVA"),
    ):
        pedido_valor = _numero(pedido.get(chave))
        original = _numero(linha_original.get(campo))
        if pedido_valor is not None and original is not None and pedido_valor > original:
            raise ValueError(
                f"linha_original {pedido['linha_original']!r}: {chave}="
                f"{pedido.get(chave)!r} é maior do que o {nome} da linha original "
                f"({linha_original.get(campo)!r}). Uma Nota de Crédito não credita "
                "mais do que foi faturado."
            )


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    _CHAVES_DESCONTO = ("discount", "discount2", "discount3", "discount4", "discount5")

    async def _preencher_precos(
        id_cliente: int, linhas: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Preenche "sellingprice" (e os descontos do cliente) nas linhas que
        não o trazem, com o preço deste cliente sem IVA (`GET
        /stocks/pricesbycustomer/{id}`) — a API rejeita linhas sem preço."""
        em_falta = [
            i for i, linha in enumerate(linhas)
            if "sellingprice" not in linha and "sellingpricewithvat" not in linha
        ]
        if not em_falta:
            return linhas, []
        artigos = sorted({str(linhas[i].get("idarticle")) for i in em_falta})
        response = await client.get(
            f"/stocks/pricesbycustomer/{id_cliente}", params={"articles[]": artigos}
        )
        # Um artigo inexistente vem na mesma, com "origin"/"description" a null
        # e "price" 0 — tratado como sem preço, para nunca criar linhas a 0 em
        # silêncio (um preço 0 intencional passa-se explicitamente).
        precos = {
            str(a.get("article_id")): a
            for a in (response.get("data") or {}).get("articles", [])
            if isinstance(a, dict) and a.get("origin") and a.get("price")
        }
        sem_preco = [a for a in artigos if a not in precos]
        if sem_preco:
            raise ValueError(
                f"Não foi possível obter o preço de {sem_preco} para o cliente "
                f"{id_cliente} (artigo inexistente ou sem preço). Indica \"sellingprice\" "
                "nessas linhas ou confirma o código com procurar_artigos."
            )
        novas = [dict(linha) for linha in linhas]
        preenchidos = []
        for i in em_falta:
            info = precos[str(novas[i].get("idarticle"))]
            novas[i]["sellingprice"] = info.get("price")
            descontos = info.get("discounts") or []
            if not any(k in novas[i] for k in (*_CHAVES_DESCONTO, *_DESCONTOS_LINHA_RASCUNHO.values())):
                for chave, valor in zip(_CHAVES_DESCONTO, descontos, strict=False):
                    if valor:
                        novas[i][chave] = valor
            preenchidos.append({
                "linha": i,
                "idarticle": novas[i].get("idarticle"),
                "sellingprice": info.get("price"),
                "descontos_cliente": [d for d in descontos if d],
                "origem": info.get("origin"),
            })
        return novas, preenchidos

    @mcp.tool()
    async def listar_tipos_documento() -> dict[str, Any]:
        """Lista os códigos de tipo de documento de venda deste tenant
        (`GET /sales/documents`) — o campo "type" é o `tipo` das restantes
        tools de Vendas. A lista varia por tenant: consulta-a em vez de
        assumir um código. Para as flags de cada tipo (stock, conta
        corrente, SAF-T), usa `listar_configuracao_tipos_documento`.

        Na emissão: "FT", "ORC", "D1", "GTP", "GT", "ENC", "FR", "FS",
        "GR" aceitam linhas simples; "NC" exige referências à origem (usa
        `criar_nota_credito`); "CI", "FP", "ND", "NV" podem dar 403 "Not
        authorized" como documento final (cria-os como rascunho com
        `criar_rascunho_venda`). Um código inexistente devolve o mesmo
        403, por isso valida o `tipo` aqui antes de emitir.

        Returns:
            Objeto com "tipos": lista de {"type", "description",
            "paymentdocument"}.
        """
        response = await client.get("/sales/documents")
        return {"tipos": response.get("data", [])}

    @mcp.tool()
    async def listar_documentos_venda(
        tipo: str,
        id_cliente: int | None = None,
        estado: str | None = None,
        numero_documento: str | None = None,
        serie: str | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        matricula: str | None = None,
        referencia: str | None = None,
        mais_recentes_primeiro: bool = False,
        limit: int | None = None,
        cursor: str | None = None,
        alterado_desde: str | None = None,
        vencimento_desde: str | None = None,
        vencimento_ate: str | None = None,
    ) -> dict[str, Any]:
        """Lista documentos de venda de UM tipo, com filtro por cliente,
        estado, número legível, série, datas, vencimento, data de alteração,
        matrícula ou referência (`GET
        /sales/documents/{tipo}`). Para todos os tipos de uma vez, usa
        `relatorio_documentos_venda`; para os últimos N dias,
        `relatorio_documentos_venda_recentes`; para a conta corrente de um
        cliente, `listar_historico_documentos_cliente`. O "number" de cada
        documento é o `numero` interno a passar às outras tools de Vendas
        (não o "document_number" legível, ex. "FT 2026/15").

        Pagina por cursor: com "tem_mais" true, repete com `cursor` =
        "cursor_seguinte". Por omissão vem do mais antigo para o mais recente.

        Args:
            tipo: código do tipo de documento (ex. "FT"; ver
                `listar_tipos_documento`).
            id_cliente: ID interno do cliente (ver `procurar_clientes`).
            estado: código de estado (ex. "ABR" aberto, "ANU" anulado); os
                códigos variam por tipo — ver `listar_estados_documento`.
            numero_documento: número legível tal como aparece na aplicação
                (campo "document_number", ex. "FT 1/3"); correspondência exata.
            serie: código da série (campo "serie", ex. "2026").
            data_inicio: data mínima do documento, "AAAA-MM-DD".
            data_fim: data máxima do documento, "AAAA-MM-DD".
            matricula: só documentos desta viatura (exige o módulo de oficina).
            referencia: texto contido na referência livre ("relation").
            mais_recentes_primeiro: `True` ordena por data descendente.
            limit: máximo de resultados por página (omissão 50, máximo 250).
            cursor: "cursor_seguinte" da página anterior; omite na primeira.
            alterado_desde: só documentos alterados nesta data ou depois
                ("updated_at"), "AAAA-MM-DD"; útil para sincronizar.
            vencimento_desde: vencimento ("due_date") nesta data ou depois,
                "AAAA-MM-DD".
            vencimento_ate: vencimento nesta data ou antes, "AAAA-MM-DD";
                com `estado`, ajuda a achar documentos vencidos.

        Returns:
            Objeto com "documentos": lista de {"number", "document_number",
            "serie", "customer_id", "customer_name", "total", "paid_value",
            "state", "date", "due_date", "plate", "relation" (referência livre
            gravada na criação do documento; `None` se não foi indicada)};
            "cursor_seguinte", "por_pagina", "tem_mais". Detalhe e linhas
            com `obter_documento_venda`.

        Erros:
            `ValueError` se uma data não for "AAAA-MM-DD" válida.
        """
        if data_inicio is not None:
            validar_data_iso(data_inicio, "data_inicio")
        if data_fim is not None:
            validar_data_iso(data_fim, "data_fim")
        for valor, nome in (
            (alterado_desde, "alterado_desde"),
            (vencimento_desde, "vencimento_desde"),
            (vencimento_ate, "vencimento_ate"),
        ):
            if valor is not None:
                validar_data_iso(valor, nome)
        filtros = {
            "customer_id": id_cliente,
            "state": estado,
            # `document_number` sem operador é "contém" ("FT 1/1" apanha "FT 1/10").
            "filter[document_number][eq]": numero_documento,
            "serie": serie,
            "filter[date][gte]": data_inicio,
            "filter[date][lte]": data_fim,
            "plate": matricula,
            "filter[relation][ct]": referencia,
            "filter[updated_at][gte]": alterado_desde,
            "filter[due_date][gte]": vencimento_desde,
            "filter[due_date][lte]": vencimento_ate,
            "sort": "-date" if mais_recentes_primeiro else None,
            "limit": limit,
            "cursor": cursor,
        }
        params = {k: v for k, v in filtros.items() if v is not None}

        response = await client.get(f"/sales/documents/{tipo}", params=params)
        meta = response.get("meta", {})
        return {
            "documentos": response.get("data", []),
            "cursor_seguinte": meta.get("next"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_documento_venda(
        tipo: str,
        numero: int | str,
        pdf: Literal["A4", "talao", "original"] | None = None,
        modelo_impressao: str | None = None,
        sem_valores: bool = False,
        incluir_encomenda_origem: bool = False,
    ) -> dict[str, Any]:
        """Obtém um documento de venda completo — cabeçalho, estado atual
        e linhas (`GET /sales/documents/{tipo}/{numero}`) — e, a pedido, o
        link do PDF. É aqui que se vê o estado atual ("state") e o
        "linenumber" de cada linha, usado em `criar_nota_credito` e
        `clonar_documento_venda`. Para enviar o documento por email, pede o
        link do PDF e usa `enviar_email`.

        Args:
            tipo: código do tipo de documento (ex. "FT").
            numero: número do documento: o interno (campo "number", ex. 100003) ou o legível
                tal como aparece na aplicação (ex. "FT 1/3"), convertido automaticamente.
            pdf: pede o link do PDF em "pdf": "A4" (impressão normal),
                "talao" (formato de talão) ou "original" (cópia arquivada na
                emissão, sem marca de 2.ª via).
            modelo_impressao: nome de um modelo de impressão da empresa para o
                PDF; omissão: o modelo do tipo de documento.
            sem_valores: `True` imprime sem valores (só guias de transporte e
                tipos configurados para isso).
            incluir_encomenda_origem: `True` acrescenta a cada linha
                "order_documentnumber" (a encomenda de origem).

        Returns:
            Cabeçalho (customer_id, state, is_canceled, date, total,
            total_without_vat, vat_value, observations, moradas), "lines"
            (cada uma com "linenumber", "idarticle", "quantity",
            "sellingprice" sem IVA e descontos) e, com `pdf`, "pdf" (link
            de download do PDF).

        Erros:
            404 se não existir documento com esse tipo e número.
        """
        numero = await resolver_numero_documento(client, tipo, numero)
        opcoes = {
            "print": _CODIGOS_PDF[pdf] if pdf is not None else None,
            "layout_venda": modelo_impressao if pdf is not None else None,
            "print_with_values": "F" if pdf is not None and sem_valores else None,
            "getoriginalorder": "T" if incluir_encomenda_origem else None,
        }
        params = {k: v for k, v in opcoes.items() if v is not None}
        try:
            response = await client.get(f"/sales/documents/{tipo}/{numero}", params=params or None)
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe documento '{tipo}' com o número {numero} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    async def criar_documento_venda(
        tipo: str,
        id_cliente: int,
        linhas: list[dict[str, Any]],
        enviar_por_email: bool | None = None,
        email_destino: str | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Emite um documento de venda final — fatura, orçamento,
        encomenda, guia, etc. (`POST /sales/documents/{tipo}`). Para creditar,
        usa `criar_nota_credito`; para copiar um existente,
        `clonar_documento_venda`; para gravar sem emitir, `criar_rascunho_venda`.

        Por omissão (`confirm=False`) só simula (payload e total estimado sem
        IVA); `confirm=True` emite um documento fiscal real.

        Linhas repetidas mantêm-se (seguem com desconto 0). Ao replicar linhas
        já faturadas, envia os descontos (sem eles sai ao preço de tabela).
        Preços negativos são recusados.

        Nos documentos que movimentam stock (ex. FT, FR, GR), artigos com
        números de série ou lotes (ver `obter_artigo`) levam "serialnumbers",
        um por unidade, e/ou "lote"; IVA a 0% sem motivo na ficha do artigo
        exige "re" (o "id" de `listar_tabela_apoio("razoes_isencao_iva")`).

        Args:
            tipo: código do tipo (ex. "FT", "ORC"; ver
                `listar_tipos_documento`).
            id_cliente: ID interno do cliente (ver `procurar_clientes`).
            linhas: lista de dicts com "idarticle" e "quantity" (> 0);
                opcionais "sellingprice" (preço SEM IVA; omitido = preço e
                descontos do cliente), "discount" a "discount5" (%), "vatid",
                "re", "serialnumbers" e "lote". Ex. [{"idarticle": "REF-001",
                "quantity": 2}]. Aceita "article_id" e "selling_price". Em
                "NC", também "number_ori", "type_ori" e "line_ori"
                ("linenumber" da linha original).
            enviar_por_email: `True` pede ao Officegest que envie o
                documento por email logo após a criação — envio real e
                irreversível. Confirma "emailsent" (0/1) em "documento"
                antes de dizer que foi enviado.
            email_destino: destinatário do email (422 se o formato for
                inválido). Opcional com `enviar_por_email`; sem ele, o
                envio depende de o cliente ter email por omissão.
            extra: campos opcionais do cabeçalho (ex. {"observations":
                "...", "discount": 5}); o desconto do cabeçalho não entra
                no total estimado da simulação.
            confirm: `False` (omissão) só simula; `True` emite a sério.

        Returns:
            Simulação: "simulacao", "aviso", "payload_que_seria_enviado",
            "total_estimado_sem_iva" (aproximado), "nota_estimativa",
            "precos_preenchidos". Com
            `confirm=True`: "numero_documento" (o `numero` interno),
            "documento" (totais, "emailsent") e "linhas". Nos dois,
            "linhas_repetidas"; com `confirm=True`, "aviso_linhas" se faltarem
            linhas.

        Erros:
            422 se faltar um campo nas linhas (no 422 genérico, a tool indica
            os artigos sem séries ou lote) ou o email for inválido; 403 se o tipo não for autorizado; `ValueError` se
            uma quantidade ou preço for negativo, sem preço, ou as séries não
            baterem com a quantidade.
        """
        linhas = _preparar_series_isencao(_linhas_nomes_internos(linhas))
        _validar_linhas_venda(linhas)
        linhas, precos_preenchidos = await _preencher_precos(id_cliente, linhas)
        linhas, juntas = distinguir_linhas_repetidas(linhas)
        dados: dict[str, Any] = {
            "idcustomer": id_cliente,
            "lines": linhas,
        }
        if enviar_por_email is not None:
            dados["sendemail"] = "T" if enviar_por_email else "F"
        if email_destino is not None:
            dados["email"] = email_destino
        mesclar_extra(dados, extra)

        if not confirm:
            return _resposta_simulacao(
                f"criar um documento de venda '{tipo}' para o cliente {id_cliente}",
                _corpo_documento_venda(dados),
                **_estimativa_simulacao(linhas, extra),
                precos_preenchidos=precos_preenchidos,
                **juntas,
            )

        try:
            response = await client.post(f"/sales/documents/{tipo}", json=_corpo_documento_venda(dados))
        except OfficegestAPIError as exc:
            diagnostico = await _diagnosticar_erro_linhas(client, dados["lines"], exc)
            if diagnostico is exc:
                raise
            raise diagnostico from exc
        data = response.get("data", {})
        resultado = {
            "numero_documento": data.get("document_number"),
            "documento": data.get("document"),
            "linhas": data.get("lines"),
            **juntas,
            **aviso_linhas_criadas(len(linhas), data.get("lines")),
        }
        audit.registar(
            "criar_documento_venda",
            utilizador_id=await client.ensure_user_id(),
            detalhe={
                "tipo": tipo,
                "id_cliente": id_cliente,
                "numero_linhas": len(linhas),
                "numero_documento": resultado["numero_documento"],
            },
        )
        return resultado

    @mcp.tool()
    async def atualizar_documento_venda(
        tipo: str,
        numero: int | str,
        integrado: bool,
    ) -> dict[str, Any]:
        """Marca um documento de venda como integrado, ou não, num sistema
        externo (ex. contabilidade) (`PATCH /sales/documents/{tipo}/{numero}`),
        e devolve o documento. É o único campo que a API deixa alterar num
        documento emitido: observações, datas ou linhas não se alteram. Para
        mudar o estado (aprovar, fechar), usa `atualizar_estado_documento_venda`;
        para anular, `anular_documento_venda`.

        Args:
            tipo: código do tipo de documento (ex. "FT").
            numero: número do documento: o interno (campo "number", ex. 100003) ou o legível
                tal como aparece na aplicação (ex. "FT 1/3"), convertido automaticamente.
            integrado: `True` marca como integrado; `False` retira a marca.

        Returns:
            O documento, no formato de `obter_documento_venda`.

        Erros:
            404 se não existir documento com esse tipo e número.
        """
        numero = await resolver_numero_documento(client, tipo, numero)
        try:
            await client.patch(f"/sales/documents/{tipo}/{numero}", json={"integrated": integrado})
            response = await client.get(f"/sales/documents/{tipo}/{numero}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe documento '{tipo}' com o número {numero} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_proximos_estados_documento_venda(tipo: str, numero: int | str) -> dict[str, Any]:
        """NÃO devolve o estado atual: lista as transições de estado
        possíveis a partir do estado em que o documento está (`GET
        /sales/documents/{tipo}/{numero}/status`) — ex. para um orçamento
        em aberto: aprovar, fechar, recusar. Para o estado atual, usa
        `obter_documento_venda` (campo "state"); para traduzir códigos de
        estado, `listar_estados_documento`. Chama-a antes de
        `atualizar_estado_documento_venda`. Lista vazia significa que não há
        transições possíveis (ex. fatura emitida).

        Args:
            tipo: código do tipo de documento (ex. "ORC").
            numero: número do documento: o interno (campo "number", ex. 100003) ou o legível
                tal como aparece na aplicação (ex. "FT 1/3"), convertido automaticamente.

        Returns:
            Objeto com "transicoes_disponiveis": lista de {"status"
            (código para `atualizar_estado_documento_venda`), "description"}.
        """
        numero = await resolver_numero_documento(client, tipo, numero)
        response = await client.get(f"/sales/documents/{tipo}/{numero}/status")
        return {"transicoes_disponiveis": response.get("data", [])}

    @mcp.tool()
    async def atualizar_estado_documento_venda(
        tipo: str,
        numero: int | str,
        estado: str,
        observacoes: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Muda o estado de um documento de venda, ex. aprovar ou recusar
        um orçamento (`PATCH /sales/documents/{tipo}/{numero}/status`), e
        devolve o documento atualizado. Os códigos válidos dependem do
        estado atual: obtém-nos primeiro com `listar_proximos_estados_documento_venda`.
        Por omissão (`confirm=False`) só simula: mostra o estado atual e as
        transições permitidas, como em `atualizar_estado_ordem_servico`.
        Para anular, usa `anular_documento_venda`.

        Args:
            tipo: código do tipo de documento (ex. "ORC").
            numero: número do documento: o interno (campo "number", ex. 100003) ou o legível
                tal como aparece na aplicação (ex. "FT 1/3"), convertido automaticamente.
            estado: código do novo estado (campo "status" de
                `listar_proximos_estados_documento_venda`).
            observacoes: nota registada com a mudança de estado.
            confirm: `False` (omissão) só simula; `True` muda o estado.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "estado_atual" e
            "transicoes_permitidas". Com `confirm=True`: o documento
            atualizado, no formato de `obter_documento_venda`.

        Erros:
            422 se `estado` não for uma transição válida a partir do
            estado atual. 404 se o documento não existir.
        """
        numero = await resolver_numero_documento(client, tipo, numero)
        endpoint = f"/sales/documents/{tipo}/{numero}/status"
        corpo: dict[str, Any] = {"status": estado}
        if observacoes is not None:
            corpo["observations"] = observacoes
        if not confirm:
            documento = await obter_ou_404(
                client,
                f"/sales/documents/{tipo}/{numero}",
                f"Não existe documento '{tipo}' com o número {numero} no Officegest.",
            )
            transicoes = (await client.get(endpoint) or {}).get("data", [])
            return simular_escrita(
                f"mudar o estado do documento {tipo} {numero} para '{estado}'",
                "PATCH", endpoint, corpo,
                estado_atual=documento.get("state") if isinstance(documento, dict) else None,
                transicoes_permitidas=transicoes,
            )
        try:
            await client.patch(endpoint, json=corpo)
            response = await client.get(f"/sales/documents/{tipo}/{numero}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe documento '{tipo}' com o número {numero} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    async def anular_documento_venda(
        tipo: str,
        numero: int | str,
        motivo: str | None = None,
        motivo_id: int | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Anula um documento de venda inteiro (`PATCH
        /sales/documents/{tipo}/{numero}/delete`): fica com "state" "ANU"
        e "is_canceled" true, mas o registo mantém-se (trilho de
        auditoria). Não há tool para desfazer a anulação. Para creditar
        só parte (linhas ou quantidades) ou emitir um documento de
        crédito sobre o original, usa `criar_nota_credito`. Para anular
        um recibo, `anular_recibo`.

        Por omissão (`confirm=False`) só simula: devolve o documento
        atual, sem alterar nada. Passa `confirm=True` para anular.

        Prefere `motivo_id` a `motivo`: cada texto livre novo fica
        registado como entrada permanente no catálogo partilhado de
        motivos.

        Args:
            tipo: código do tipo de documento (ex. "FT").
            numero: número do documento: o interno (campo "number", ex. 100003) ou o legível
                tal como aparece na aplicação (ex. "FT 1/3"), convertido automaticamente.
            motivo: justificação em texto livre. Passa exatamente um de
                `motivo` ou `motivo_id`.
            motivo_id: ID de um motivo existente (ver
                `listar_motivos_documento(para_anulacao=True)`);
                preferível a `motivo`.
            confirm: `False` (omissão) só simula; `True` anula a sério.

        Returns:
            Simulação: "simulacao", "aviso", "documento_atual". Com
            `confirm=True`: "mensagem" (da API) e "documento" atualizado.

        Erros:
            `ValueError` se passares os dois ou nenhum de
            `motivo`/`motivo_id`. 404 se o documento não existir.
        """
        numero = await resolver_numero_documento(client, tipo, numero)
        if (motivo is None) == (motivo_id is None):
            raise ValueError(
                "Passa exatamente um de 'motivo' (texto livre) ou 'motivo_id' "
                "(ver listar_motivos_documento) — nunca os dois, nem nenhum."
            )
        dados = {"reason": motivo} if motivo is not None else {"reason_id": motivo_id}

        try:
            documento_atual = await client.get(f"/sales/documents/{tipo}/{numero}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe documento '{tipo}' com o número {numero} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        if not confirm:
            return {
                "simulacao": True,
                "aviso": (
                    f"Nenhuma alteração foi feita. Isto é uma simulação de: anular o "
                    f"documento '{tipo}' {numero}. Passa confirm=True para executar a sério."
                ),
                "documento_atual": documento_atual.get("data", {}),
            }

        resposta = await client.patch(f"/sales/documents/{tipo}/{numero}/delete", json=dados)
        response = await client.get(f"/sales/documents/{tipo}/{numero}")
        resultado = {
            "mensagem": (resposta or {}).get("data", {}).get("message"),
            "documento": response.get("data", {}),
        }
        audit.registar(
            "anular_documento_venda",
            utilizador_id=await client.ensure_user_id(),
            detalhe={"tipo": tipo, "numero": numero, "mensagem": resultado["mensagem"]},
        )
        return resultado

    @mcp.tool()
    async def listar_pagamentos_pendentes(
        id_cliente: int | None = None, data_ate: str | None = None
    ) -> dict[str, Any]:
        """Lista os documentos de venda por liquidar (faturas, notas de
        crédito/débito) com o saldo pendente somado por moeda (`GET
        /sales/pending-payment`). A tool junta todas as páginas da API, por
        isso o saldo cobre todos os pendentes do filtro. Para um só cliente
        com dias de atraso, usa `listar_dividas_cliente`; para o saldo de
        conta corrente, `obter_saldo_cliente`; ranking de devedores,
        `relatorio_maiores_devedores`; faturas por vencimento,
        `relatorio_faturas_clientes_por_liquidar`. O "number" e o
        "document_type" daqui servem para `criar_recibo`.

        Args:
            id_cliente: ID interno do cliente (ver `procurar_clientes`);
                omite para todos os pendentes do tenant.
            data_ate: só documentos com data até este dia, "AAAA-MM-DD";
                omissão: hoje.

        Returns:
            Objeto com "pendentes": lista de {"number", "document_type",
            "date", "customer_id", "total", "amount_paid", "currency",
            "canceled", "debit_credit", "retention"}; "saldo_por_moeda":
            {moeda: soma de total - amount_paid dos não cancelados}, ex.
            {"EUR": 1234.56}; "total_documentos".

        Erros:
            422 se o cliente não existir. `ValueError` se `data_ate` não for
            "AAAA-MM-DD" válida.
        """
        params: dict[str, Any] = {"limit": 250}
        if id_cliente is not None:
            params["filter[customer_id][eq]"] = str(id_cliente)
        if data_ate is not None:
            validar_data_iso(data_ate, "data_ate")
            params["filter[date][lte]"] = data_ate
        pendentes: list[Any] = []
        for pagina in range(1, _MAX_PAGINAS_PENDENTES + 1):
            response = await client.get("/sales/pending-payment", params={**params, "page": pagina})
            pendentes.extend(response.get("data") or [])
            if not (response.get("meta") or {}).get("has_more"):
                break

        saldo_por_moeda: dict[str, float] = {}
        for doc in pendentes:
            if doc.get("canceled"):
                continue
            moeda = doc.get("currency") or "?"
            saldo = float(doc.get("total") or 0) - float(doc.get("amount_paid") or 0)
            saldo_por_moeda[moeda] = saldo_por_moeda.get(moeda, 0) + saldo

        return {
            "pendentes": pendentes,
            "saldo_por_moeda": saldo_por_moeda,
            "total_documentos": len(pendentes),
        }

    async def criar_nota_credito(
        tipo_original: str,
        numero_original: int | str,
        linhas: list[dict[str, Any]] | None = None,
        id_cliente: int | None = None,
        tipo_nota_credito: str = "NC",
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Emite uma Nota de Crédito sobre um documento de venda existente,
        no todo ou em parte (`POST /sales/documents/{tipo_nota_credito}`):
        lê o original e constrói por ti as referências `number_ori`/
        `type_ori`/`line_ori` de cada linha. Usa
        `criar_documento_venda(tipo="NC")` só para alterar descontos ou
        creditar linhas que não vêm de um documento existente; para
        anular o documento inteiro sem emitir crédito,
        `anular_documento_venda`.

        Por omissão (`confirm=False`) só simula: devolve o payload e um
        total estimado sem IVA, sem emitir. Com `confirm=True` emite um
        documento fiscal real.

        Sem `linhas`, credita todas as linhas do original na íntegra,
        exceto as informativas (idarticle "."), com quantidade 0 ou com
        total sem IVA 0. Os descontos ("discount" a "discount5") são
        sempre copiados da linha original.

        Args:
            tipo_original: código do tipo do documento a creditar (ex.
                "FT").
            numero_original: número do documento: o interno (campo "number", ex. 100003) ou o legível
                tal como aparece na aplicação (ex. "FT 1/3"), convertido automaticamente.
            linhas: opcional, para creditar só parte: dicts com
                "linha_original" ("linenumber" de `obter_documento_venda`,
                uma vez cada) e, opcionais, "quantidade" (positiva, não acima
                da original) e "preco_unitario" (sem IVA, não acima do
                original); nos artigos com séries ou lotes, "numeros_serie"
                (os da quantidade creditada; numa linha inteira vêm do
                original) e "lote". IVA e isenção seguem o original. Omite
                para creditar tudo; `[]` é recusado.
            id_cliente: ID interno do cliente da NC; por omissão o do
                documento original. Só muda em casos invulgares.
            tipo_nota_credito: código do tipo a emitir; omissão "NC". Só
                muda se `listar_tipos_documento` mostrar outro código.
            extra: campos opcionais do cabeçalho da NC (ex.
                {"observations": "..."}).
            confirm: `False` (omissão) só simula; `True` emite a sério.

        Returns:
            Simulação: "simulacao", "aviso", "payload_que_seria_enviado",
            "total_estimado_sem_iva", "documento_original" ("state",
            "is_canceled", totais) e "aviso_documento_original" se
            anulado. Com `confirm=True`: "numero_documento" (número
            interno da NC), "documento", "linhas" (com linhas
            informativas "Com origem em: ...") e "documento_creditado"
            ({"tipo", "numero"}).

        Erros:
            404 se o documento original não existir. `ValueError`, antes
            de emitir, se uma "linha_original" faltar, se repetir ou não
            existir, ou uma "quantidade"/"preco_unitario" for negativa ou
            acima da linha original.
        """
        numero_original = await resolver_numero_documento(client, tipo_original, numero_original)
        try:
            resposta_original = await client.get(
                f"/sales/documents/{tipo_original}/{numero_original}"
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe documento '{tipo_original}' com o número "
                    f"{numero_original} no Officegest — não há nada para creditar."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        documento_original = resposta_original.get("data", {})
        linhas_originais = {
            linha["linenumber"]: linha for linha in documento_original.get("lines", [])
        }

        pedidos = _pedidos_de_linhas(linhas, linhas_originais, "creditar")
        _recusar_linhas_repetidas(pedidos)
        mapa_iva = await _mapa_taxas_iva(client, linhas_originais)

        linhas_nc: list[dict[str, Any]] = []
        for pedido in pedidos:
            numero_linha = pedido["linha_original"]
            linha_original = linhas_originais.get(numero_linha)
            if linha_original is None:
                raise ValueError(
                    f"O documento '{tipo_original}' {numero_original} não tem "
                    f"nenhuma linha número {numero_linha} — as linhas existentes "
                    f"são: {sorted(linhas_originais)}."
                )
            _recusar_acima_do_original(pedido, linha_original)

            linha_nc = _copiar_linha(
                linha_original,
                quantidade=pedido.get("quantidade"),
                preco_unitario=pedido.get("preco_unitario"),
            )
            _completar_linha_copiada(
                linha_nc, pedido, linha_original, linhas_originais, mapa_iva,
                series_do_original=True,
            )
            linha_nc["number_ori"] = numero_original
            linha_nc["type_ori"] = tipo_original
            linha_nc["line_ori"] = numero_linha
            linhas_nc.append(linha_nc)
        linhas_nc = normalizar_series_lote(linhas_nc, "serialnumbers", "lote")

        dados: dict[str, Any] = {
            "idcustomer": id_cliente
            if id_cliente is not None
            else documento_original.get("customer_id"),
            "lines": linhas_nc,
        }
        mesclar_extra(dados, extra)

        if not confirm:
            avisos_original: dict[str, Any] = {}
            if documento_original.get("is_canceled") or documento_original.get("state") == "ANU":
                avisos_original["aviso_documento_original"] = (
                    f"O documento '{tipo_original}' {numero_original} está anulado: "
                    "creditá-lo devolveria um valor que já não está faturado."
                )
            return _resposta_simulacao(
                f"creditar o documento '{tipo_original}' {numero_original} com uma NC",
                _corpo_documento_venda(dados),
                **_estimativa_simulacao(linhas_nc, extra),
                documento_original={
                    "document_number": documento_original.get("document_number"),
                    "state": documento_original.get("state"),
                    "is_canceled": documento_original.get("is_canceled"),
                    "total": documento_original.get("total"),
                    "total_without_vat": documento_original.get("total_without_vat"),
                },
                **avisos_original,
            )

        try:
            response = await client.post(f"/sales/documents/{tipo_nota_credito}", json=_corpo_documento_venda(dados))
        except OfficegestAPIError as exc:
            diagnostico = await _diagnosticar_erro_linhas(client, dados["lines"], exc)
            if diagnostico is exc:
                raise
            raise diagnostico from exc
        data = response.get("data", {})
        resultado = {
            "numero_documento": data.get("document_number"),
            "documento": data.get("document"),
            "linhas": data.get("lines"),
            "documento_creditado": {"tipo": tipo_original, "numero": numero_original},
        }
        audit.registar(
            "criar_nota_credito",
            utilizador_id=await client.ensure_user_id(),
            detalhe={
                "documento_creditado": resultado["documento_creditado"],
                "numero_documento": resultado["numero_documento"],
            },
        )
        return resultado

    async def clonar_documento_venda(
        tipo_original: str,
        numero_original: int | str,
        tipo_destino: str | None = None,
        serie_destino: int | None = None,
        id_cliente: int | None = None,
        linhas: list[dict[str, Any]] | None = None,
        manter_referencia_origem: bool = False,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Emite um documento de venda NOVO e independente com as linhas
        (e descontos) de um existente, opcionalmente noutra série, tipo
        ou cliente (`POST /sales/documents/{tipo}`) — ex. reemitir uma
        fatura numa série nova. Não anula nem credita o original (usa
        `anular_documento_venda` ou `criar_nota_credito`). Refaturação
        típica: `anular_recibo` nos recibos do original,
        `criar_nota_credito` sobre ele e reemissão com esta tool.

        Por omissão (`confirm=False`) só simula: devolve o payload e um
        total estimado sem IVA, sem emitir. Com `confirm=True` emite um
        documento fiscal real.

        Sem `linhas`, copia todas as linhas do original exceto as
        informativas (idarticle "."), com quantidade 0 ou com total sem
        IVA 0. As linhas repetidas mantêm-se, como em
        `criar_documento_venda`.

        Args:
            tipo_original: código do tipo do documento a clonar (ex.
                "FT").
            numero_original: número do documento: o interno (campo "number", ex. 100003) ou o legível
                tal como aparece na aplicação (ex. "FT 1/3"), convertido automaticamente.
            tipo_destino: código do tipo do documento novo; omite para
                usar o mesmo tipo do original.
            serie_destino: ID da série do documento novo (campo "id" de
                `listar_series_documento`); omite para a série por
                omissão do tenant.
            id_cliente: ID interno do cliente do documento novo; por
                omissão o do original.
            linhas: opcional, mesmo formato de `criar_nota_credito`:
                dicts com "linha_original" (obrigatório, "linenumber" de
                `obter_documento_venda`), "quantidade" e "preco_unitario"
                (opcionais, não negativos) e, nos artigos com séries ou
                lotes, "numeros_serie" e "lote" (as séries não se copiam do
                original). IVA e isenção seguem o original. Omite para
                copiar todas; `[]` é recusado.
            manter_referencia_origem: `True` preserva
                `number_ori`/`type_ori`/`line_ori` das linhas do original
                quando existem (ex. clonar uma NC mantendo a origem).
                Omissão `False`.
            extra: campos opcionais do cabeçalho do documento novo.
            confirm: `False` (omissão) só simula; `True` emite a sério.

        Returns:
            Simulação: "simulacao", "aviso", "payload_que_seria_enviado",
            "total_estimado_sem_iva". Com `confirm=True`:
            "numero_documento" (número interno do documento novo),
            "documento", "linhas" e "documento_original" ({"tipo",
            "numero"}).

        Erros:
            404 se o documento original não existir. `ValueError`, antes
            de qualquer escrita, se `linhas` for `[]`, uma entrada não
            tiver "linha_original", uma "linha_original" não existir no
            original ou uma "quantidade"/"preco_unitario" for negativa.
        """
        numero_original = await resolver_numero_documento(client, tipo_original, numero_original)
        try:
            resposta_original = await client.get(
                f"/sales/documents/{tipo_original}/{numero_original}"
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe documento '{tipo_original}' com o número "
                    f"{numero_original} no Officegest — não há nada para clonar."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        documento_original = resposta_original.get("data", {})
        linhas_originais = {
            linha["linenumber"]: linha for linha in documento_original.get("lines", [])
        }

        pedidos = _pedidos_de_linhas(linhas, linhas_originais, "copiar")
        mapa_iva = await _mapa_taxas_iva(client, linhas_originais)

        linhas_clone: list[dict[str, Any]] = []
        for pedido in pedidos:
            numero_linha = pedido["linha_original"]
            linha_original = linhas_originais.get(numero_linha)
            if linha_original is None:
                raise ValueError(
                    f"O documento '{tipo_original}' {numero_original} não tem "
                    f"nenhuma linha número {numero_linha} — as linhas existentes "
                    f"são: {sorted(linhas_originais)}."
                )

            linhas_clone.append(
                _completar_linha_copiada(
                    _copiar_linha(
                        linha_original,
                        quantidade=pedido.get("quantidade"),
                        preco_unitario=pedido.get("preco_unitario"),
                        incluir_referencia_origem=manter_referencia_origem,
                    ),
                    pedido, linha_original, linhas_originais, mapa_iva,
                    series_do_original=False,
                )
            )

        dados: dict[str, Any] = {
            "idcustomer": id_cliente
            if id_cliente is not None
            else documento_original.get("customer_id"),
            "lines": linhas_clone,
        }
        linhas_clone = normalizar_series_lote(linhas_clone, "serialnumbers", "lote")
        dados["lines"], repetidas = distinguir_linhas_repetidas(linhas_clone)
        if serie_destino is not None:
            dados["serie"] = serie_destino
        mesclar_extra(dados, extra)

        tipo_final = tipo_destino if tipo_destino is not None else tipo_original

        if not confirm:
            return _resposta_simulacao(
                f"clonar o documento '{tipo_original}' {numero_original} para '{tipo_final}'",
                _corpo_documento_venda(dados),
                **_estimativa_simulacao(dados["lines"], extra),
                **repetidas,
            )

        try:
            response = await client.post(f"/sales/documents/{tipo_final}", json=_corpo_documento_venda(dados))
        except OfficegestAPIError as exc:
            diagnostico = await _diagnosticar_erro_linhas(client, dados["lines"], exc)
            if diagnostico is exc:
                raise
            raise diagnostico from exc
        data = response.get("data", {})
        resultado = {
            "numero_documento": data.get("document_number"),
            "documento": data.get("document"),
            "linhas": data.get("lines"),
            "documento_original": {"tipo": tipo_original, "numero": numero_original},
            **repetidas,
            **aviso_linhas_criadas(len(dados["lines"]), data.get("lines")),
        }
        audit.registar(
            "clonar_documento_venda",
            utilizador_id=await client.ensure_user_id(),
            detalhe={
                "documento_original": resultado["documento_original"],
                "tipo_destino": tipo_final,
                "serie_destino": serie_destino,
                "numero_documento": resultado["numero_documento"],
            },
        )
        return resultado

    @mcp.tool()
    async def listar_tipos_rascunho_venda() -> dict[str, Any]:
        """Lista os tipos de documento aceites para rascunhos de venda
        (`GET /sales/drafts`). Inclui tipos que podem dar 403 como
        documento final em `criar_documento_venda` (ex. "CI", "FP", "ND",
        "NV"), mas que se criam como rascunho com `criar_rascunho_venda`.
        Para os tipos de documento final, usa `listar_tipos_documento`.

        Returns:
            Objeto com "tipos": lista de {"type", "description"}.
        """
        response = await client.get("/sales/drafts")
        return {"tipos": response.get("data", [])}

    @mcp.tool()
    async def criar_rascunho_venda(
        tipo: str,
        id_cliente: int,
        linhas: list[dict[str, Any]],
        enviar_por_email: bool | None = None,
        email_destino: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um rascunho de documento de venda (`POST
        /sales/drafts/{tipo}`) — sem efeito fiscal nem número de série
        oficial, e eliminável com `eliminar_rascunho_venda`. Cria logo, sem
        simulação. Para emitir o documento final, usa
        `criar_documento_venda`. Aceita tipos que podem estar bloqueados
        como documento final (ex. "FP", pró-forma); ver
        `listar_tipos_rascunho_venda`.

        A API não envia rascunhos por email: pedir o envio dá erro, e nada
        é criado.

        As linhas seguem tal como vêm, mesmo as repetidas (nos rascunhos de
        venda a API mantém-nas). Preços negativos são recusados. Os rascunhos
        não guardam números de série: indica-os ao emitir o documento.

        Numa série manual ou duplicada, `extra` leva "serie_ext" e
        "num_serie_ext" (série e número do documento externo; na duplicada
        também "type_serie_ext"); numa de importação, também
        "document_number", "systemdate", "hash" e "hash_control".

        Args:
            tipo: código do tipo de rascunho (ver
                `listar_tipos_rascunho_venda`).
            id_cliente: ID interno do cliente (ver `procurar_clientes`).
            linhas: ex. [{"idarticle": "REF-001", "quantity": 2}]; sem
                "sellingprice", usa o preço e os descontos deste cliente
                (sem IVA). Descontos: "discount" e "discount_2" a
                "discount_5" ("discount2" a "discount5" também servem). Por
                linha aceita ainda "vatid", "re", "store" (armazém), "lote",
                "plate", "cod_centrocusto" e "extradescription".
            enviar_por_email: não suportado nos rascunhos: `True` dá erro.
                Para enviar, emite com `criar_documento_venda`.
            email_destino: não suportado nos rascunhos (dá erro).
            extra: campos do cabeçalho (ex. {"observations": "...",
                "internal_observations": "...", "date": "AAAA-MM-DD",
                "serie": "...", "discount": 5}); um campo que a API não
                guarda é recusado.

        Returns:
            Objeto com "numero_rascunho" (o `numero` para
            `obter_rascunho_venda`/`eliminar_rascunho_venda`), "rascunho"
            (cabeçalho completo, já com as moradas do cliente), "linhas" e
            "precos_preenchidos" (linhas a que a tool juntou o preço do
            cliente).

        Erros:
            422 se faltar um campo obrigatório em `linhas`; `ValueError` se
            uma "quantity" ou um preço for negativo ou não numérico, se for
            pedido email ou se `extra` tiver um campo que a API não guarda.
        """
        _recusar_email_ou_extra_rascunho(enviar_por_email, email_destino, extra)
        linhas = _preparar_series_isencao(_linhas_nomes_internos(linhas), "vat_exemption_code")
        _validar_linhas_venda(linhas)
        linhas, precos_preenchidos = await _preencher_precos(id_cliente, linhas)
        dados: dict[str, Any] = {
            "idcustomer": id_cliente,
            "lines": _descontos_linha_rascunho(linhas),
        }
        mesclar_extra(dados, extra)

        response = await client.post(f"/sales/drafts/{tipo}", json=dados)
        data = response.get("data", {})
        return {
            "numero_rascunho": data.get("number"),
            "rascunho": data,
            "linhas": data.get("lines"),
            "precos_preenchidos": precos_preenchidos,
        }

    @mcp.tool()
    async def listar_rascunhos_venda(
        tipo: str,
        id_cliente: int | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        matricula: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista rascunhos de venda de um tipo, com filtro por cliente,
        datas ou matrícula (`GET /sales/drafts/{tipo}`). Para documentos
        finais, usa `listar_documentos_venda`.

        Args:
            tipo: código do tipo de rascunho (ver
                `listar_tipos_rascunho_venda`).
            id_cliente: ID interno do cliente (ver `procurar_clientes`).
            data_inicio: data mínima do rascunho, "AAAA-MM-DD".
            data_fim: data máxima do rascunho, "AAAA-MM-DD".
            matricula: só rascunhos desta viatura (exige o módulo de oficina).
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            Objeto com "rascunhos": lista de {"number" (o `numero` para
            `obter_rascunho_venda`), "serie", "customer_id", "vat_number",
            "date", "total", "plate"}; "pagina", "por_pagina", "tem_mais".

        Erros:
            `ValueError` se uma data não for "AAAA-MM-DD" válida.
        """
        if data_inicio is not None:
            validar_data_iso(data_inicio, "data_inicio")
        if data_fim is not None:
            validar_data_iso(data_fim, "data_fim")
        filtros = {
            "customer_id": id_cliente,
            "filter[date][gte]": data_inicio,
            "filter[date][lte]": data_fim,
            "plate": matricula,
            "limit": limit,
            "page": page,
        }
        params = {k: v for k, v in filtros.items() if v is not None}

        response = await client.get(f"/sales/drafts/{tipo}", params=params)
        meta = response.get("meta", {})
        return {
            "rascunhos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_rascunho_venda(
        tipo: str, numero: int, pdf: Literal["A4", "talao"] | None = None
    ) -> dict[str, Any]:
        """Obtém um rascunho de venda completo, com cabeçalho e linhas
        (`GET /sales/drafts/{tipo}/{numero}`), e, a pedido, o link do PDF.
        Para documentos finais, usa `obter_documento_venda`.

        Args:
            tipo: código do tipo de rascunho (ex. "FP").
            numero: número do rascunho (campo "number" de
                `listar_rascunhos_venda` ou "numero_rascunho" de
                `criar_rascunho_venda`).
            pdf: pede o link do PDF em "pdf": "A4" ou "talao".

        Returns:
            O rascunho: cabeçalho (moradas, totais com/sem IVA), "lines" e,
            com `pdf`, "pdf" (link de download).

        Erros:
            404 se não existir rascunho com esse tipo e número.
        """
        try:
            response = await client.get(
                f"/sales/drafts/{tipo}/{numero}",
                params={"print": _CODIGOS_PDF[pdf]} if pdf is not None else None,
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe rascunho '{tipo}' com o número {numero} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_tipos_recibo() -> dict[str, Any]:
        """Lista os tipos de recibo (`GET /sales/receipts`), normalmente
        "R" (recibo) e "RE" (Receipt Reversal). Um recibo regista o
        pagamento de documentos de venda existentes, não fatura nada de
        novo. O "type" é o `tipo` de `listar_recibos`, `criar_recibo` e
        `anular_recibo` (que anula recibos de qualquer tipo).

        Returns:
            Objeto com "tipos": lista de {"type", "description"}.
        """
        response = await client.get("/sales/receipts")
        return {"tipos": response.get("data", [])}

    @mcp.tool()
    async def listar_recibos(
        tipo: str,
        id_cliente: int | None = None,
        estado: str | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista recibos de um tipo, com filtro por cliente, estado ou datas
        (`GET /sales/receipts/{tipo}`). Para os documentos que cada recibo
        pagou, usa `obter_recibo`; para a conta corrente de um cliente,
        `listar_historico_documentos_cliente`.

        A API não junta o filtro por cliente a outros filtros: com
        `id_cliente` e estado ou datas, a tool lê os recibos do cliente
        (até 10 000) e filtra-os ela própria ("filtro_local": true).

        Args:
            tipo: código do tipo de recibo (ver `listar_tipos_recibo`;
                normalmente "R").
            id_cliente: ID interno do cliente (ver `procurar_clientes`).
            estado: código de estado (ex. "ABR", "ANU" anulado).
            data_inicio: data mínima do recibo, "AAAA-MM-DD".
            data_fim: data máxima do recibo, "AAAA-MM-DD".
            limit: máximo de resultados por página (até 250).
            page: número da página, a partir de 1.

        Returns:
            Objeto com "recibos": lista de {"number" (o `numero` para
            `obter_recibo`/`anular_recibo`), "document_number", "serie",
            "customer_id", "total", "paid_value", "state", "date"};
            "pagina", "por_pagina", "tem_mais", "filtro_local" e
            "aviso_filtro_local" (texto se a leitura ficou incompleta).

        Erros:
            `ValueError` se uma data não for "AAAA-MM-DD" válida.
        """
        if data_inicio is not None:
            validar_data_iso(data_inicio, "data_inicio")
        if data_fim is not None:
            validar_data_iso(data_fim, "data_fim")
        endpoint = f"/sales/receipts/{tipo}"

        if id_cliente is not None and (estado or data_inicio or data_fim):
            # O filtro por cliente só funciona sozinho: lê os recibos do
            # cliente e aplica estado e datas aqui.
            recibos: list[dict[str, Any]] = []
            pagina_api, incompleto = 1, False
            while True:
                resposta = await client.get(
                    endpoint,
                    params={"customer_id": id_cliente, "limit": 250, "page": pagina_api},
                )
                recibos.extend(r for r in resposta.get("data") or [] if isinstance(r, dict))
                if not (resposta.get("meta") or {}).get("has_more"):
                    break
                if pagina_api >= _MAX_PAGINAS_RECIBOS_CLIENTE:
                    incompleto = True
                    break
                pagina_api += 1
            selecionados = [
                r for r in recibos
                if _recibo_corresponde(r, id_cliente, estado, data_inicio, data_fim)
            ]
            por_pagina = min(limit or 50, 250)
            pagina = page or 1
            inicio = (pagina - 1) * por_pagina
            return {
                "recibos": selecionados[inicio:inicio + por_pagina],
                "pagina": pagina,
                "por_pagina": por_pagina,
                "tem_mais": len(selecionados) > inicio + por_pagina,
                "filtro_local": True,
                "aviso_filtro_local": (
                    f"Só foram lidos os primeiros {len(recibos)} recibos do cliente; "
                    "pode haver mais que correspondam."
                ) if incompleto else None,
            }

        filtros = {
            "customer_id": id_cliente,
            "filter[state][eq]": estado,
            "filter[date][gte]": data_inicio,
            "filter[date][lte]": data_fim,
            "limit": limit,
            "page": page,
        }
        params = {k: v for k, v in filtros.items() if v is not None}

        response = await client.get(endpoint, params=params)
        meta = response.get("meta", {})
        recibos = response.get("data") or []
        if id_cliente is not None:
            # Defesa: nunca devolver recibos de outro cliente.
            recibos = [r for r in recibos if _recibo_corresponde(r, id_cliente, None, None, None)]
        return {
            "recibos": recibos,
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
            "filtro_local": False,
            "aviso_filtro_local": None,
        }

    @mcp.tool()
    async def obter_recibo(
        tipo: str, numero: int, pdf: Literal["A4", "talao", "original"] | None = None
    ) -> dict[str, Any]:
        """Obtém um recibo completo, incluindo os documentos que pagou
        (`GET /sales/receipts/{tipo}/{numero}`), e, a pedido, o link do PDF.
        Para o enviar por email, pede o link do PDF e usa
        `enviar_email`.

        Args:
            tipo: código do tipo de recibo (ex. "R").
            numero: número do recibo (campo "number" de `listar_recibos`
                ou "numero_recibo" de `criar_recibo`).
            pdf: pede o link do PDF em "pdf": "A4", "talao" ou "original"
                (cópia arquivada na emissão).

        Returns:
            Os campos de `listar_recibos` mais "lines": documentos pagos,
            cada um com "document_number", "document_type" e
            "paid_value"; com `pdf`, "pdf" (link de download).

        Erros:
            404 se não existir recibo com esse tipo e número.
        """
        try:
            response = await client.get(
                f"/sales/receipts/{tipo}/{numero}",
                params={"print": _CODIGOS_PDF[pdf]} if pdf is not None else None,
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe recibo '{tipo}' com o número {numero} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    async def criar_recibo(
        tipo: str,
        id_cliente: int,
        linhas: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista o pagamento de um ou mais documentos de venda emitindo
        um recibo (`POST /sales/receipts/{tipo}`). Sem "valor", cada
        documento é liquidado pelo saldo em dívida; com "valor", só essa
        parte (pagamento parcial). Encontra os documentos a pagar em
        `listar_pagamentos_pendentes` ("number" e "document_type").

        Por omissão (`confirm=False`) só simula: devolve o payload, sem
        registar nada. Com `confirm=True` regista o pagamento; para o
        reverter, usa `anular_recibo`.

        Args:
            tipo: código do tipo de recibo (ver `listar_tipos_recibo`;
                normalmente "R").
            id_cliente: ID interno do cliente; tem de ser o
                "customer_id" de todos os documentos a pagar.
            linhas: pelo menos uma; dicts com "numero_documento" (número
                interno do documento: campo "number" de
                `listar_pagamentos_pendentes`), "tipo_documento" (ex. "FT") e,
                opcional, "valor" (a pagar, > 0, até ao saldo pendente). Ex.
                [{"numero_documento": 999900297, "tipo_documento": "FT"}].
            extra: campos opcionais do cabeçalho do recibo.
            confirm: `False` (omissão) só simula; `True` regista o
                pagamento a sério.

        Returns:
            Simulação: "simulacao", "aviso", "payload_que_seria_enviado".
            Com `confirm=True`: "numero_recibo" (o `numero` para
            `obter_recibo`/`anular_recibo`) e "recibo" (com "lines" e o
            "paid_value" aplicado a cada documento).

        Erros:
            422 com a linha e a causa (documento inexistente, de outro
            cliente, anulado, já pago, ou "valor" acima do pendente).
            `ValueError` se "valor" não for um número positivo.
        """
        if not linhas:
            raise ValueError("linhas tem de ter pelo menos um documento a liquidar.")
        for indice, linha in enumerate(linhas):
            em_falta = [k for k in ("numero_documento", "tipo_documento") if k not in linha]
            if em_falta:
                raise ValueError(
                    f"linhas[{indice}] não tem {em_falta} — cada linha precisa de "
                    '"numero_documento" (campo "number" de listar_pagamentos_pendentes) e '
                    '"tipo_documento" (ex. "FT").'
                )
            if "valor" in linha:
                valor = _numero(linha["valor"])
                if valor is None or valor <= 0:
                    raise ValueError(
                        f"linhas[{indice}].valor={linha['valor']!r} tem de ser um número "
                        "positivo; omite-o para liquidar o saldo pendente todo."
                    )
        linhas_api: list[dict[str, Any]] = []
        for linha in linhas:
            linha_api = {
                "documentnumber": linha["numero_documento"],
                "documenttype": linha["tipo_documento"],
            }
            if "valor" in linha:
                linha_api["valuetopay"] = linha["valor"]
            linhas_api.append(linha_api)
        dados: dict[str, Any] = {"idcustomer": id_cliente, "lines": linhas_api}
        mesclar_extra(dados, extra)

        if not confirm:
            return _resposta_simulacao(
                f"registar um recibo '{tipo}' para o cliente {id_cliente}", dados
            )

        response = await client.post(f"/sales/receipts/{tipo}", json=dados)
        data = response.get("data", {})
        resultado = {
            "numero_recibo": data.get("document_number"),
            "recibo": data,
        }
        audit.registar(
            "criar_recibo",
            utilizador_id=await client.ensure_user_id(),
            detalhe={
                "tipo": tipo,
                "id_cliente": id_cliente,
                "numero_recibo": resultado["numero_recibo"],
            },
        )
        return resultado

    async def anular_recibo(
        tipo: str,
        numero: int,
        motivo: str | None = None,
        motivo_id: int | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Anula um recibo e reverte o pagamento que registou (`PATCH
        /sales/receipts/{tipo}/{numero}/cancel`): o recibo fica com
        "state" "ANU" e "canceled" true, e os documentos que pagou voltam
        a `listar_pagamentos_pendentes` com "amount_paid" 0. O registo mantém-se
        (trilho de auditoria) e não há tool para desfazer a anulação.
        Para anular uma fatura, usa `anular_documento_venda`.

        Por omissão (`confirm=False`) só simula: devolve o recibo atual,
        sem alterar nada. Passa `confirm=True` para anular.

        Prefere `motivo_id` a `motivo`: cada texto livre novo fica
        registado como entrada permanente no catálogo partilhado de
        motivos.

        Args:
            tipo: código do tipo de recibo (ex. "R").
            numero: número do recibo (campo "number" de `listar_recibos`
                ou "numero_recibo" de `criar_recibo`).
            motivo: justificação em texto livre. Passa exatamente um de
                `motivo` ou `motivo_id`.
            motivo_id: ID de um motivo existente (ver
                `listar_motivos_documento(para_anulacao=True)`);
                preferível a `motivo`.
            confirm: `False` (omissão) só simula; `True` anula a sério.

        Returns:
            Simulação: "simulacao", "aviso", "recibo_atual". Com
            `confirm=True`: "mensagem" (da API) e "recibo" atualizado.

        Erros:
            `ValueError` se passares os dois ou nenhum de
            `motivo`/`motivo_id`. 404 se o recibo não existir.
        """
        if (motivo is None) == (motivo_id is None):
            raise ValueError(
                "Passa exatamente um de 'motivo' (texto livre) ou 'motivo_id' "
                "(ver listar_motivos_documento) — nunca os dois, nem nenhum."
            )
        dados = {"reason": motivo} if motivo is not None else {"reason_id": motivo_id}

        try:
            recibo_atual = await client.get(f"/sales/receipts/{tipo}/{numero}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe recibo '{tipo}' com o número {numero} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        if not confirm:
            return {
                "simulacao": True,
                "aviso": (
                    f"Nenhuma alteração foi feita. Isto é uma simulação de: anular o "
                    f"recibo '{tipo}' {numero}. Passa confirm=True para executar a sério."
                ),
                "recibo_atual": recibo_atual.get("data", {}),
            }

        resposta = await client.patch(f"/sales/receipts/{tipo}/{numero}/cancel", json=dados)
        response = await client.get(f"/sales/receipts/{tipo}/{numero}")
        resultado = {
            "mensagem": (resposta or {}).get("data", {}).get("message"),
            "recibo": response.get("data", {}),
        }
        audit.registar(
            "anular_recibo",
            utilizador_id=await client.ensure_user_id(),
            detalhe={"tipo": tipo, "numero": numero, "mensagem": resultado["mensagem"]},
        )
        return resultado

    @mcp.tool()
    async def relatorio_documentos_venda(
        limit: int | None = None,
        page: int | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        tipos_documento: list[str] | None = None,
        id_cliente: int | None = None,
        nif_cliente: str | None = None,
        nome_cliente: str | None = None,
        serie: str | None = None,
        numero_documento: str | None = None,
        anulados: bool | None = None,
        so_conta_corrente: bool = False,
        vencimento_antes_de: str | None = None,
        id_comercial: int | None = None,
        id_colaborador: int | None = None,
    ) -> dict[str, Any]:
        """Lista documentos de venda de TODOS os tipos, incluindo Ordens
        de Serviço ("OS"), com filtros por datas, tipos, cliente, série,
        anulação, vencimento, comercial e colaborador, paginado, do mais
        recente para o mais antigo (`GET /sales/reports/documents`). Sem
        datas, cobre o mês corrente até hoje. Para um só tipo com filtro por
        estado, usa `listar_documentos_venda`; para os últimos N dias,
        `relatorio_documentos_venda_recentes`; para a conta corrente de um
        cliente, `listar_historico_documentos_cliente`.

        Args:
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.
            data_inicio: início do intervalo, "AAAA-MM-DD".
            data_fim: fim do intervalo, "AAAA-MM-DD".
            tipos_documento: lista de códigos de tipo a incluir (ex.
                ["FT", "FR"]); omite para todos os tipos.
            id_cliente: ID interno do cliente (ver `procurar_clientes`).
            nif_cliente: NIF do cliente no documento.
            nome_cliente: texto contido no nome do cliente no documento.
            serie: código da série (ex. "2026").
            numero_documento: número legível exato (ex. "FT 1/3").
            anulados: `True` só anulados; `False` só não anulados; omissão:
                todos.
            so_conta_corrente: `True` só documentos que atualizam a conta
                corrente (faturas, faturas-recibo, notas de crédito/débito).
            vencimento_antes_de: só documentos com vencimento anterior a este
                dia, "AAAA-MM-DD" (ex. hoje, para os vencidos).
            id_comercial: código do comercial/vendedor (ver
                `procurar_comerciais`).
            id_colaborador: ID do colaborador que emitiu (ver
                `procurar_colaboradores`).

        Returns:
            Objeto com "documentos": lista de {"document_type",
            "document_number", "number" (o `numero` interno), "date",
            "due_date", "customer_id", "customer_name", "total",
            "total_without_vat", "paid_value", "canceled", "serie"};
            "pagina", "por_pagina", "tem_mais". Sem documentos que
            correspondam aos filtros, "documentos" vem vazio.

        Erros:
            `ValueError` se uma data não for "AAAA-MM-DD" válida.
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        if data_inicio is not None:
            validar_data_iso(data_inicio, "data_inicio")
            params["start_date"] = data_inicio
        if data_fim is not None:
            validar_data_iso(data_fim, "data_fim")
            params["end_date"] = data_fim
        if tipos_documento is not None:
            params["filter[document_types][]"] = tipos_documento
        if vencimento_antes_de is not None:
            validar_data_iso(vencimento_antes_de, "vencimento_antes_de")
        filtros = {
            "customer_id": id_cliente,
            "customer_tax_id": nif_cliente,
            "customer_name": nome_cliente,
            "serie": serie,
            "document_number": numero_documento,
            "canceled": None if anulados is None else ("T" if anulados else "F"),
            "updated_current_account": "T" if so_conta_corrente else None,
            "due_date_lt": vencimento_antes_de,
            "vendor_code": id_comercial,
            "employee_code": id_colaborador,
        }
        params.update({k: v for k, v in filtros.items() if v is not None})

        try:
            response = await client.get("/sales/reports/documents", params=params)
        except OfficegestAPIError as exc:
            # Sem resultados, a API responde 404/422 com esta mensagem em vez
            # de uma lista vazia; outros 404/422 seguem como erro.
            sem_resultados = "no sales documents found" in f"{exc} {exc.body}".lower()
            if exc.status_code in (404, 422) and sem_resultados:
                return {
                    "documentos": [],
                    "pagina": page or 1,
                    "por_pagina": limit,
                    "tem_mais": False,
                }
            raise
        meta = response.get("meta", {})
        return {
            "documentos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    async def eliminar_rascunho_venda(
        tipo: str, numero: int, confirm: bool = False
    ) -> dict[str, Any]:
        """ELIMINA PERMANENTEMENTE um rascunho de venda (`DELETE
        /sales/drafts/{tipo}/{numero}`). Por omissão (`confirm=False`) só simula
        e mostra o rascunho; passa `confirm=True` para apagar. Só serve para
        rascunhos, que não têm efeito fiscal; um documento final não se
        elimina, anula-se com `anular_documento_venda`.

        Args:
            tipo: código do tipo de rascunho (ver
                `listar_tipos_rascunho_venda`).
            numero: número do rascunho (campo "number" de
                `listar_rascunhos_venda` ou "numero_rascunho" de
                `criar_rascunho_venda`).
            confirm: `False` (omissão) só simula; `True` elimina a sério.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "registo_atual". Com
            `confirm=True`: {"eliminado": True}.

        Erros:
            404 se não existir rascunho com esse tipo e número.
        """
        endpoint = f"/sales/drafts/{tipo}/{numero}"
        atual = await obter_ou_404(
            client, endpoint, f"Não existe rascunho '{tipo}' com o número {numero} no Officegest."
        )
        return await executar_eliminacao(
            client,
            acao="eliminar_rascunho_venda",
            endpoint=endpoint,
            descricao=f"eliminar o rascunho '{tipo}' {numero}",
            confirm=confirm,
            registo_atual=atual,
        )

    @mcp.tool()
    async def listar_validacoes_documentos(
        tipos: list[str],
        id_cliente: int | None = None,
        pesquisa: str | None = None,
        incluir_validados: bool = False,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista documentos de venda em aberto com o resumo da validação de
        picking/expedição — quanto da mercadoria faturada já foi
        fisicamente separada/lida (`GET /sales/document-validations`). Por
        omissão só os que ainda têm quantidades por validar. Para o detalhe
        por linha, usa `listar_linhas_validacao_documento`.

        Args:
            tipos: lista de códigos de tipo a incluir, pelo menos um (ex.
                ["FT"] ou ["FA", "FT"]; ver `listar_tipos_documento`).
            id_cliente: ID interno do cliente (ver `procurar_clientes`).
            pesquisa: texto contido no nome do cliente ou no número legível
                do documento, ou o NIF exato.
            incluir_validados: `True` inclui também os documentos já
                totalmente validados.
            limit: máximo de documentos por página (omissão 500, máximo 1000).
            page: número da página, a partir de 1.

        Returns:
            Objeto com "documentos": lista de {"number" (número interno,
            para `listar_linhas_validacao_documento`), "document_number"
            (legível, ex. "FT 2026/15"), "type", "serie", "customer_id",
            "customer_name", "total", "date", "purchase", "missing"/
            "excess" (quantidades por validar/a mais), "validated" (1
            assim que pelo menos uma linha tem quantidade validada)};
            "pagina", "por_pagina", "tem_mais".
        """
        filtros = {
            "types": ",".join(tipos),
            "filter[id]": None if id_cliente is None else str(id_cliente),
            # A API espera o texto em base64.
            "search[txt]": (
                None if not pesquisa else base64.b64encode(pesquisa.encode("utf-8")).decode("ascii")
            ),
            "only_missing": "false" if incluir_validados else None,
            "limit": limit,
            "page": page,
        }
        params = {k: v for k, v in filtros.items() if v is not None}
        response = await client.get("/sales/document-validations", params=params)
        meta = response.get("meta") or {}
        return {
            "documentos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_linhas_validacao_documento(
        numero: int,
        tipo: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as linhas de um documento de venda com a quantidade
        faturada, já validada e pendente de picking/expedição (`GET
        /sales/document-validations/{numero}/lines`). Para validar uma
        linha, usa `validar_linha_documento`.

        Args:
            numero: número interno do documento (campo "number" de
                `listar_validacoes_documentos`), não o "document_number"
                legível (ex. "FT 2026/15").
            tipo: código do tipo do documento (campo "type" de
                `listar_validacoes_documentos`, ex. "FT").
            limit: máximo de linhas por página (omissão 100, máximo 500).
            page: número da página, a partir de 1.

        Returns:
            Objeto com "linhas": lista de {"id" (id do artigo),
            "description", "qty"/"qty_doc" (quantidade no documento),
            "qty_read"/"qty_real_read" (quantidade já validada),
            "qty_diff", "qty_fact", "qty_pend", "stock", "barcodes",
            "has_lot"/"lot"}; "documento": o mesmo resumo devolvido por
            listar_validacoes_documentos, para este documento; "total_linhas",
            "pagina", "por_pagina", "tem_mais".
        """
        filtros = {"types": tipo, "limit": limit, "page": page}
        response = await client.get(
            f"/sales/document-validations/{numero}/lines",
            params={k: v for k, v in filtros.items() if v is not None},
        )
        dados = response.get("data") or {}
        meta = response.get("meta") or {}
        return {
            "linhas": dados.get("lines", []),
            "documento": dados.get("document") or {},
            "total_linhas": dados.get("total"),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def validar_linha_documento(
        numero: int,
        tipo: str,
        id_artigo: str,
        quantidade: float,
        somar: bool = False,
        lote: str | None = None,
        linha: int | None = None,
    ) -> dict[str, Any]:
        """Regista a quantidade validada (fisicamente separada/lida) de
        uma linha de um documento de venda (`POST
        /sales/document-validations/{numero}/lines`). Por omissão
        `quantidade` substitui o valor anterior, por isso repetir a chamada
        não duplica; com `somar=True` soma-a (ex. cada leitura de código de
        barras). Atualiza "qty_read" da linha e "missing"/"validated" do
        documento. Desfaz-se com `remover_validacao_linha_documento`.

        Args:
            numero: número interno do documento (campo "number" de
                `listar_validacoes_documentos`).
            tipo: código do tipo de documento (ex. "FT").
            id_artigo: código do artigo (campo "id" da linha em
                `listar_linhas_validacao_documento`).
            quantidade: quantidade validada total desta linha (ou, com
                `somar`, a acrescentar; negativa retira).
            somar: `True` soma `quantidade` à já validada em vez de a
                substituir.
            lote: lote do artigo (campo "lot" da linha), para artigos com lote.
            linha: número da linha no documento, quando o mesmo artigo
                aparece em várias linhas.

        Returns:
            Objeto com "linhas" e "documento", mesmo formato de
            listar_linhas_validacao_documento, já atualizado.

        Erros:
            `ValueError` se `quantidade` for negativa sem `somar`. 422 se o
            artigo não estiver no documento.
        """
        if quantidade < 0 and not somar:
            raise ValueError(
                f"quantidade={quantidade!r} é negativa; para retirar a uma validação "
                "existente usa somar=True, para limpar usa remover_validacao_linha_documento."
            )
        texto = _texto_quantidade(quantidade)
        corpo: dict[str, Any] = {
            "type": tipo,
            "id": id_artigo,
            "qty": f"+{texto}" if somar and quantidade >= 0 else texto,
        }
        if lote is not None:
            corpo["lot"] = lote
        if linha is not None:
            corpo["line"] = linha
        response = await client.post(
            f"/sales/document-validations/{numero}/lines",
            params={"types": tipo},
            json=corpo,
        )
        dados = (response or {}).get("data", {})
        return {"linhas": dados.get("lines", []), "documento": dados.get("document", {})}

    @mcp.tool()
    async def remover_validacao_linha_documento(
        numero: int,
        tipo: str,
        id_artigo: str | None = None,
        lote: str | None = None,
        linha: int | None = None,
    ) -> dict[str, Any]:
        """Limpa a validação de picking de uma linha de um documento de
        venda, voltando "qty_read"/"qty_real_read" a 0 (`DELETE
        /sales/document-validations/{numero}/lines`). Não apaga nenhum
        registo de negócio: é reversível com `validar_linha_documento`.

        Args:
            numero: número interno do documento (campo "number" de
                `listar_validacoes_documentos`).
            tipo: código do tipo de documento (ex. "FT").
            id_artigo: código do artigo cuja validação queres limpar
                (campo "id" da linha em
                `listar_linhas_validacao_documento`); obrigatório sem `linha`.
            lote: lote do artigo (campo "lot" da linha), para artigos com lote.
            linha: número da linha no documento; alternativa a `id_artigo`.

        Returns:
            Objeto com "linhas" e "documento", mesmo formato de
            listar_linhas_validacao_documento, já atualizado.

        Erros:
            `ValueError` sem `id_artigo` nem `linha`.
        """
        if id_artigo is None and linha is None:
            raise ValueError("Indica id_artigo ou linha da validação a limpar.")
        opcionais = {"id": id_artigo, "lot": lote, "line": linha}
        corpo: dict[str, Any] = {"type": tipo, **{k: v for k, v in opcionais.items() if v is not None}}
        response = await client.delete(
            f"/sales/document-validations/{numero}/lines",
            params={"types": tipo},
            json=corpo,
        )
        dados = (response or {}).get("data", {})
        return {"linhas": dados.get("lines", []), "documento": dados.get("document", {})}

    @mcp.tool()
    async def listar_registo_acoes_documento(
        tipo: str,
        numero: int | str,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista o registo de ações (log) de um documento de venda: quem fez o quê e
        quando, do mais recente para o mais antigo (`GET /sales/action-log`). Exige
        o privilégio de consulta do registo de ações de vendas; sem ele a API
        responde 403, mesmo a administradores. Para registar uma ação usa
        `adicionar_registo_acao_documento`.

        Args:
            tipo: código do tipo de documento (ex. "FT"; ver
                `listar_tipos_documento`).
            numero: número do documento: o interno (campo "number", ex. 100003) ou o
                legível (ex. "FT 1/3"), convertido automaticamente.
            data_inicio: só ações a partir desta data, "AAAA-MM-DD".
            data_fim: só ações até esta data, "AAAA-MM-DD".
            limit: máximo de registos por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "registos": lista das ações do documento. "pagina", "por_pagina",
            "tem_mais".

        Erros:
            403 sem o privilégio de consulta do registo de ações. 404 se o número
            legível não corresponder a nenhum documento.
        """
        numero = await resolver_numero_documento(client, tipo, numero)
        filtros = {
            "document_type": tipo,
            "document_number": numero,
            "start": data_inicio,
            "end": data_fim,
            "limit": limit,
            "page": page,
        }
        params = {k: v for k, v in filtros.items() if v is not None}
        response = await client.get("/sales/action-log", params=params)
        meta = response.get("meta", {})
        return {
            "registos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def adicionar_registo_acao_documento(
        tipo: str,
        numero: int | str,
        acao: str,
        data_hora: str | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Acrescenta uma entrada ao registo de ações (log) de um documento de venda
        (`POST /sales/action-log`), ex. para registar uma operação feita fora do
        Officegest. Não altera o documento, mas a entrada fica permanente (a API
        não a apaga), por isso por omissão (`confirm=False`) só simula; mostra a
        simulação ao utilizador e só depois repete com `confirm=True`. Para
        consultar o registo usa `listar_registo_acoes_documento`.

        Args:
            tipo: código do tipo de documento (ex. "FT").
            numero: número do documento: o interno (campo "number", ex. 100003) ou o
                legível (ex. "FT 1/3"), convertido automaticamente.
            acao: descrição curta da ação (campo "action"), ex. "Enviado ao
                cliente por correio".
            data_hora: momento da ação, "AAAA-MM-DD HH:MM:SS"; omissão: agora.
            extra: campos opcionais da API: "ip", "user_agent", "session_id".
            confirm: False (omissão) só simula; True regista a entrada.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`:
            "registo" (a entrada criada).

        Erros:
            `ValueError` se `data_hora` não tiver o formato pedido. 404 se o número
            legível não corresponder a nenhum documento.
        """
        if data_hora is None:
            data_hora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        else:
            try:
                datetime.datetime.strptime(data_hora, "%Y-%m-%d %H:%M:%S")
            except ValueError as exc:
                raise ValueError(
                    f"data_hora tem de estar no formato 'AAAA-MM-DD HH:MM:SS'; recebido: "
                    f"{data_hora!r}."
                ) from exc
        numero = await resolver_numero_documento(client, tipo, numero)
        dados: dict[str, Any] = {
            "action": acao,
            "document_type": tipo,
            "document_number": numero,
            "action_date": data_hora,
        }
        mesclar_extra(dados, extra)
        if not confirm:
            return simular_escrita(
                f"registar a ação '{acao}' no documento {tipo} {numero}",
                "POST", "/sales/action-log", dados,
            )
        response = await client.post("/sales/action-log", json=dados)
        return {"registo": (response or {}).get("data")}

    @mcp.tool()
    async def listar_tipos_documento_simplificado() -> dict[str, Any]:
        """Lista os tipos de documento que o utilizador pode criar com
        `criar_documento_venda_simplificado` (`GET
        /sales/drafts-lite/allowed-types`): depende da configuração da empresa e
        das permissões dele. O "document_type" é o `tipo` dessa tool. Para os
        tipos da emissão normal usa `listar_tipos_documento`.

        Returns:
            "tipos": lista de {"document_type" (ex. "FT", "ENC"), "description"}.
        """
        try:
            response = await client.get("/sales/drafts-lite/allowed-types")
        except OfficegestNotFoundError:
            # Empresas com uma versão anterior da API: mesma lista, na rota antiga.
            response = await client.get("/sales/dtypes-lite")
        return {
            "tipos": [
                {
                    "document_type": tipo.get("document_type", tipo.get("dtype")),
                    "description": tipo.get("description"),
                }
                for tipo in response.get("data") or []
            ]
        }

    @mcp.tool()
    async def listar_lancamentos_diretos(
        tipo: Literal["dcc", "dcf"],
        id_cliente: int | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        debito_credito: Literal["D", "C"] | None = None,
        descricao: str | None = None,
        ordenar: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os lançamentos diretos de conta corrente de clientes, documentos
        "DCC" ou "DCF" (`GET /sales/direct-entry/{tipo}`), com total, valor pago e
        valor pendente. Cada lançamento traz o sentido em "debit_credit" ("D"
        débito, "C" crédito). Para a conta corrente completa de um cliente usa
        `listar_historico_documentos_cliente`; para faturas por pagar,
        `listar_pagamentos_pendentes`.

        Args:
            tipo: "dcc" ou "dcf" (tipo de lançamento direto).
            id_cliente: só lançamentos deste cliente (ID interno, de
                `procurar_clientes`).
            data_inicio: só lançamentos a partir desta data, "AAAA-MM-DD".
            data_fim: só lançamentos até esta data, "AAAA-MM-DD".
            debito_credito: "D" só débitos; "C" só créditos.
            descricao: texto contido na descrição do lançamento.
            ordenar: campo de ordenação, com "-" à frente para descendente (ex.
                "-date").
            limit: máximo de lançamentos por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "lancamentos": lista de {"number", "document_type", "customer_id",
            "date", "description", "total", "amount_paid", "pending_payment",
            "debit_credit"}. "pagina", "por_pagina", "tem_mais".

        Erros:
            403 sem o privilégio de consulta desse tipo de lançamento.
        """
        filtros = {
            "filter[customer_id][eq]": None if id_cliente is None else str(id_cliente),
            "filter[date][gte]": data_inicio,
            "filter[date][lte]": data_fim,
            "filter[debit_credit][eq]": debito_credito,
            "filter[description][ct]": descricao,
            "sort": ordenar,
            "limit": limit,
            "page": page,
        }
        params = {k: v for k, v in filtros.items() if v is not None}
        response = await client.get(f"/sales/direct-entry/{tipo}", params=params)
        meta = response.get("meta", {})
        return {
            "lancamentos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    async def criar_documento_venda_simplificado(
        tipo: str,
        linhas: list[dict[str, Any]],
        id_cliente: int | None = None,
        modo: Literal["rascunho", "documento"] = "rascunho",
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria um rascunho ou um documento de venda final só com os campos
        mínimos (`POST /sales/drafts-lite`): cliente, artigos, quantidades e, se
        quiseres, preços. A série e o resto saem dos parâmetros da empresa. `modo`
        escolhe o que se cria (por omissão, rascunho). Por omissão
        (`confirm=False`) só simula; o modo "documento" emite um documento
        fiscal real. Sem preço numa linha, a API usa o do cliente, com os
        descontos dele. Para descontos, observações, IVA, números de série ou
        lotes usa `criar_documento_venda` ou `criar_rascunho_venda`.

        Args:
            tipo: "document_type" de `listar_tipos_documento_simplificado`
                (ex. "FT").
            linhas: lista de {"article_id" (referência do artigo), "quantity"
                (> 0; omissão 1)} e, opcional, "selling_price" (preço unitário
                sem IVA, 0 ou mais); ex. [{"article_id": "REF-001", "quantity":
                2}]. Outros campos são recusados.
            id_cliente: ID interno do cliente (de `procurar_clientes`); omitido, a
                API usa o consumidor final da empresa.
            modo: "rascunho" (omissão) cria um rascunho; "documento" emite o
                documento final.
            extra: não usar: a API não guarda mais nenhum campo nesta rota e
                qualquer valor é recusado.
            confirm: False (omissão) só simula; True cria a sério.

        Returns:
            Simulação: "simulacao", "aviso", "payload_que_seria_enviado". Com
            `confirm=True`: "documento" ("type" diz se ficou rascunho ou
            documento, "document_type" e "number"). Nos dois,
            "linhas_repetidas" se linhas iguais foram juntas.

        Erros:
            422 se o tipo não for permitido ("ERROR_TIPOOP") ou o cliente ou um
            artigo não existirem. `ValueError` se uma linha tiver campos a mais,
            quantidade 0 ou negativa, ou preço negativo.
        """
        if extra:
            raise ValueError(
                f"extra tem {sorted(extra)}, que a API não guarda num documento "
                "simplificado (perdia-se sem erro). Para observações e outros campos do "
                "cabeçalho usa criar_documento_venda ou criar_rascunho_venda."
            )
        linhas_envio, repetidas = linhas_simplificadas(linhas)
        dados: dict[str, Any] = {
            "document_type": tipo,
            "type": "document" if modo == "documento" else "draft",
            "lines": linhas_envio,
        }
        if id_cliente is not None:
            dados["document"] = {"customer_id": str(id_cliente)}
        if not confirm:
            o_que = "emitir um documento de venda final" if modo == "documento" else (
                "criar um rascunho de venda"
            )
            return _resposta_simulacao(f"{o_que} simplificado '{tipo}'", dados, **repetidas)
        try:
            response = await client.post("/sales/drafts-lite", json=dados)
        except OfficegestNotFoundError:
            # A rota não existe (nada foi criado): empresas com uma versão
            # anterior da API têm-na noutro caminho e com os nomes antigos.
            antigo: dict[str, Any] = {
                "dtype": tipo,
                "type": dados["type"],
                "lines": [_renomear(linha, _NOMES_LINHA_SIMPLIFICADA_ANTIGOS) for linha in linhas_envio],
            }
            if id_cliente is not None:
                antigo["document"] = {"idcustomer": str(id_cliente)}
            response = await client.post("/sales/docs-drafts-lite", json=antigo)
        data = (response or {}).get("data")
        audit.registar(
            "criar_documento_venda_simplificado",
            utilizador_id=await client.ensure_user_id(),
            detalhe={
                "tipo": tipo, "modo": modo, "id_cliente": id_cliente,
                "numero_linhas": len(linhas_envio),
            },
        )
        return {"documento": data, **repetidas}

    async def enviar_documento_transporte_at(
        tipo: str,
        numero: int | str,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Comunica um documento de transporte (guia) à Autoridade Tributária
        (`POST /sales/documents/{tipo}/{numero}/at-stock-movement`); a API valida
        antes se o documento pode ser comunicado. A comunicação não se desfaz, por
        isso por omissão (`confirm=False`) só simula e mostra o documento atual;
        mostra-o ao utilizador e só depois repete com `confirm=True`. Exige os
        privilégios de edição desse tipo de documento e de movimentos de stock.

        Args:
            tipo: código do tipo de documento de transporte (ex. "GT", "GR"; ver
                `listar_tipos_documento`).
            numero: número do documento: o interno (campo "number", ex. 100003) ou o
                legível (ex. "GT 1/3"), convertido automaticamente.
            confirm: False (omissão) só simula; True comunica à AT.

        Returns:
            Simulação: "simulacao", "aviso", "payload_que_seria_enviado",
            "documento_atual". Com `confirm=True`: "resultado" (resposta da API).

        Erros:
            404 se o documento não existir. 422 se o documento não puder ser
            comunicado (tipo sem transporte, já comunicado, dados em falta).
        """
        numero = await resolver_numero_documento(client, tipo, numero)
        endpoint = f"/sales/documents/{tipo}/{numero}/at-stock-movement"
        if not confirm:
            documento = await obter_ou_404(
                client,
                f"/sales/documents/{tipo}/{numero}",
                f"Não existe documento '{tipo}' com o número {numero} no Officegest.",
            )
            return _resposta_simulacao(
                f"comunicar à AT o documento de transporte {tipo} {numero}",
                {"metodo": "POST", "endpoint": endpoint},
                documento_atual=documento,
            )
        response = await client.post(endpoint)
        audit.registar(
            "enviar_documento_transporte_at",
            utilizador_id=await client.ensure_user_id(),
            detalhe={"tipo": tipo, "numero": numero},
        )
        return {"resultado": (response or {}).get("data")}

    @mcp.tool()
    async def validar_orcamento(numero: int | str, confirm: bool = False) -> dict[str, Any]:
        """Aprova um orçamento de venda ("ORC"), que passa ao estado aprovado (`PUT
        /sales/budget/{numero}/approve`). Por omissão (`confirm=False`) só simula e
        mostra o estado atual e as transições permitidas; mostra a simulação ao
        utilizador e só depois repete com `confirm=True`. Exige um privilégio
        próprio de aprovação de orçamentos (sem ele, 403 mesmo a administradores)
        e que exista a transição do estado atual para aprovado. Alternativa com
        os privilégios normais: `atualizar_estado_documento_venda(tipo="ORC",
        estado=<código de aprovado de listar_proximos_estados_documento_venda>)`.

        Args:
            numero: número do orçamento: o interno (campo "number" de
                `listar_documentos_venda(tipo="ORC")`, ex. 100003) ou o legível (ex.
                "ORC 1/3"), convertido automaticamente.
            confirm: False (omissão) só simula; True aprova o orçamento.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "estado_atual",
            "transicoes_permitidas". Com `confirm=True`: "resultado" (resposta da
            API).

        Erros:
            403 sem o privilégio de aprovação. 404 se o orçamento não existir. 422
            se o estado atual não permitir a aprovação.
        """
        numero = await resolver_numero_documento(client, "ORC", numero)
        endpoint = f"/sales/budget/{numero}/approve"
        if not confirm:
            documento = await obter_ou_404(
                client,
                f"/sales/documents/ORC/{numero}",
                f"Não existe orçamento com o número {numero} no Officegest.",
            )
            transicoes = (await client.get(f"/sales/documents/ORC/{numero}/status") or {}).get(
                "data", []
            )
            return simular_escrita(
                f"aprovar o orçamento {numero}",
                "PUT", endpoint, {},
                estado_atual=documento.get("state") if isinstance(documento, dict) else None,
                transicoes_permitidas=transicoes,
            )
        try:
            response = await client.put(endpoint)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe orçamento com o número {numero} no Officegest."
            ) from exc
        audit.registar(
            "validar_orcamento",
            utilizador_id=await client.ensure_user_id(),
            detalhe={"numero": numero},
        )
        return {"resultado": (response or {}).get("data")}

    registar_tools_eliminacao(mcp, client, eliminar_rascunho_venda)

    # Registo condicional das 6 tools de emissão/anulação de documentos
    # fiscais (`OFFICEGEST_ALLOW_EMIT`). Definidas
    # como funções normais acima (sem `@mcp.tool()`) precisamente para
    # poderem ser registadas — ou não — aqui, em vez de sempre. Quando
    # `OFFICEGEST_ALLOW_EMIT=false`, estas 6 tools nem aparecem no
    # `list_tools()` do agente — mesmo princípio de
    # `OFFICEGEST_CAPABILITY_GATING` (server.py/capabilities.py), só que
    # aqui não depende de um módulo do tenant, é uma opção de operação.
    if client.config.allow_emit:
        mcp.tool()(criar_documento_venda)
        mcp.tool()(criar_nota_credito)
        mcp.tool()(clonar_documento_venda)
        mcp.tool()(criar_recibo)
        mcp.tool()(anular_documento_venda)
        mcp.tool()(anular_recibo)
        mcp.tool()(criar_documento_venda_simplificado)
        mcp.tool()(enviar_documento_transporte_at)
    else:
        logger.warning(
            "OFFICEGEST_ALLOW_EMIT=false — as tools de emissão/anulação de "
            "documentos fiscais (criar_documento_venda, criar_nota_credito, "
            "clonar_documento_venda, criar_recibo, anular_documento_venda, "
            "anular_recibo, criar_documento_venda_simplificado, "
            "enviar_documento_transporte_at) não foram registadas."
        )
