"""Utilitários partilhados entre os módulos de tools."""

from __future__ import annotations

import base64
import datetime
import itertools
import json
import re
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from .. import audit
from ..errors import OfficegestNotFoundError

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

    from ..client import OfficegestClient

_HORA_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def validar_data_iso(valor: str, nome_campo: str) -> None:
    """Valida que `valor` é uma data real no formato "YYYY-MM-DD".

    Tanto `POST /crm/appointments` (`criar_marcacao`) como o `POST` de tempos
    de Ordem de Serviço aceitam datas sintaticamente inválidas
    (mês 13, dia 32/45) sem as rejeitar — a API do CRM chega a gravar
    a data como "0000-00-00" com HTTP 201 (sucesso aparente, dado
    corrompido), e a de tempos de OS devolve um 500 genérico em vez de
    um 422 claro. Esta validação client-side apanha o erro antes de
    chamar a API.
    """
    try:
        datetime.date.fromisoformat(valor)
    except ValueError as exc:
        raise ValueError(
            f"{nome_campo} deve ser uma data real no formato 'YYYY-MM-DD' "
            f"(ano-mês-dia); recebido: {valor!r}. A API não valida "
            "isto de forma fiável: datas como mês 13 ou dia 32 podem ficar "
            "gravadas como '0000-00-00' ou causar um erro interno."
        ) from exc


def validar_hora_hhmm(valor: str, nome_campo: str) -> None:
    """Valida que `valor` está no formato "HH:MM" (00-23:00-59).

    Mesmo racional de `validar_data_iso` — confirmado que horas
    sintaticamente inválidas (ex. "25:99") não são rejeitadas de forma
    fiável pela API (podem corromper silenciosamente um registo do CRM
    ou causar um 500 genérico ao registar tempos de Ordem de Serviço).
    """
    if not _HORA_RE.match(valor):
        raise ValueError(
            f"{nome_campo} deve estar no formato 'HH:MM', com HH entre "
            f"00-23 e MM entre 00-59 (ex. '09:30'); recebido: {valor!r}."
        )


def mesclar_extra(dados: dict[str, Any], extra: dict[str, Any] | None) -> None:
    """Mescla `extra` em `dados`, in-place, rejeitando colisões com campos explícitos.

    Sem esta proteção, `dados.update(extra)`
    permitia que uma chave em `extra` (ex. "id", "name", "description")
    sobrepusesse silenciosamente o valor de um argumento nomeado explícito da
    tool, sem qualquer erro ou aviso — ex. `criar_artigo(id_artigo="A",
    extra={"id": "B"})` criava de facto o artigo "B", não "A". Um agente que
    meta por engano (ou por alucinação) uma chave duplicada em `extra` acaba
    a criar/atualizar um registo diferente do que pensa, com resposta de
    sucesso.

    Levanta `ValueError` em vez de deixar a colisão passar em silêncio.
    """
    if not extra:
        return
    colisoes = sorted(set(extra) & set(dados))
    if colisoes:
        raise ValueError(
            f"extra contém a(s) chave(s) {colisoes} que já correspondem a "
            "argumentos explícitos desta tool. Usa o argumento nomeado "
            "correspondente em vez de o repetires dentro de extra."
        )
    dados.update(extra)


def registar_tools_eliminacao(
    mcp: FastMCP,
    client: OfficegestClient,
    *funcoes: Callable[..., Awaitable[dict[str, Any]]],
) -> None:
    """Regista as tools de eliminação real só se `OFFICEGEST_ALLOW_DELETE`
    não estiver desativado — mesmo mecanismo de `OFFICEGEST_ALLOW_EMIT`
    em `tools/vendas.py`: quando desativado, as tools nem aparecem no
    `list_tools()` do agente."""
    if client.config.allow_delete:
        for funcao in funcoes:
            mcp.tool()(funcao)


def nao_encontrado(exc: OfficegestNotFoundError, mensagem: str) -> OfficegestNotFoundError:
    """Mesmo 404, com uma mensagem legível para o agente."""
    return OfficegestNotFoundError(
        status_code=exc.status_code,
        message=mensagem,
        endpoint=exc.endpoint,
        body=exc.body,
    )


async def obter_ou_404(client: OfficegestClient, endpoint: str, mensagem: str) -> Any:
    """`GET` a um registo único, devolvendo `data`; 404 com `mensagem`
    legível. Usado pelas tools de eliminação para mostrar o registo
    antes de o apagar (e falhar cedo se não existir)."""
    try:
        response = await client.get(endpoint)
    except OfficegestNotFoundError as exc:
        raise nao_encontrado(exc, mensagem) from exc
    return response.get("data", {}) if isinstance(response, dict) else response


async def obter_rota_recente(client: OfficegestClient, endpoint: str, params: dict[str, Any]) -> Any:
    """`GET` a uma rota publicada há pouco, que pode ainda não existir na
    versão da API de algumas empresas: o 404 de rota inexistente passa a
    dizê-lo. Só para rotas que respondem `200` com lista vazia quando não
    há resultados."""
    try:
        response = await client.get(endpoint, params=params)
    except OfficegestNotFoundError as exc:
        raise nao_encontrado(
            exc,
            "Este relatório ainda não está disponível na versão da API desta empresa.",
        ) from exc
    return response.get("data", []) if isinstance(response, dict) else response


async def obter_rota_recente_completa(
    client: OfficegestClient, endpoint: str, params: dict[str, Any]
) -> dict[str, Any]:
    """Como `obter_rota_recente`, mas devolve a resposta inteira (`data` e
    `meta`), para as listagens paginadas."""
    try:
        response = await client.get(endpoint, params=params)
    except OfficegestNotFoundError as exc:
        raise nao_encontrado(
            exc,
            "Este relatório ainda não está disponível na versão da API desta empresa.",
        ) from exc
    return response if isinstance(response, dict) else {"data": response or []}

async def executar_eliminacao(
    client: OfficegestClient,
    *,
    acao: str,
    endpoint: str,
    descricao: str,
    confirm: bool,
    registo_atual: Any = None,
    corpo: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fluxo comum das tools de eliminação real: simula por omissão,
    elimina só com `confirm=True`, e regista no audit log local.

    Sem `confirm`, devolve `{"simulacao": True, "aviso", "pedido",
    "registo_atual"}` sem chamar `DELETE` — mesmo contrato das tools de
    anulação fiscais (`anular_documento_venda`). Com `confirm`, chama
    `DELETE` e devolve `{"eliminado": True}`, mais `"resposta_api"`
    quando a API devolve corpo (algumas rotas devolvem a lista restante
    ou uma mensagem em vez de `204`)."""
    if not confirm:
        pedido: dict[str, Any] = {"metodo": "DELETE", "endpoint": endpoint}
        if corpo:
            pedido["corpo"] = corpo
        simulacao: dict[str, Any] = {
            "simulacao": True,
            "aviso": (
                f"Nenhuma alteração foi feita. Isto é uma simulação de: {descricao}. "
                "A eliminação é permanente — passa confirm=True para executar a sério."
            ),
            "pedido": pedido,
        }
        if registo_atual is not None:
            simulacao["registo_atual"] = registo_atual
        return simulacao

    resposta = await client.delete(endpoint, json=corpo)
    audit.registar(
        acao,
        utilizador_id=await client.ensure_user_id(),
        detalhe={"endpoint": endpoint, **({"corpo": corpo} if corpo else {})},
    )
    resultado: dict[str, Any] = {"eliminado": True}
    dados = resposta.get("data") if isinstance(resposta, dict) else None
    if dados:
        resultado["resposta_api"] = dados
    return resultado


def simular_escrita(
    descricao: str, metodo: str, endpoint: str, corpo: dict[str, Any], **extra: Any
) -> dict[str, Any]:
    """Resposta de `confirm=False` das escritas sem forma de desfazer pela
    API (registar viaturas, abrir OS, marcações, email/SMS): mesmo
    contrato das eliminações e das escritas fiscais."""
    return {
        "simulacao": True,
        "aviso": (
            f"Nenhuma alteração foi feita. Isto é uma simulação de: {descricao}. "
            "Mostra-a ao utilizador e só depois repete com confirm=True."
        ),
        "pedido": {"metodo": metodo, "endpoint": endpoint, "corpo": corpo},
        **extra,
    }


async def _resolver_numero(
    client: OfficegestClient,
    numero: int | str,
    endpoint: str,
    rotulo: str,
    exemplo: str,
    pesquisa: str = "document_number",
) -> int:
    if isinstance(numero, int):
        return numero
    texto = numero.strip()
    if texto.isdigit():
        return int(texto)
    procurado = " ".join(texto.split()).upper()
    encontrados: list[Any] = []
    # A pesquisa pode devolver também números que contêm o procurado (ex.
    # "OSV 1/70" para "OSV 1/7"): fica só a correspondência exata.
    params: dict[str, Any] = {pesquisa: texto, "limit": 250}
    for _ in range(_MAX_PAGINAS_RESOLVER):
        response = await client.get(endpoint, params=params)
        dados = response.get("data", []) if isinstance(response, dict) else []
        encontrados += [
            d for d in dados
            if isinstance(d, dict)
            and " ".join(str(d.get("document_number", "")).split()).upper() == procurado
        ]
        # Estas listas paginam por cursor (`meta.next`).
        meta = response.get("meta", {}) if isinstance(response, dict) else {}
        seguinte = meta.get("next") if isinstance(meta, dict) else None
        if not seguinte:
            break
        params = {pesquisa: texto, "limit": 250, "cursor": seguinte}
    if not encontrados:
        raise OfficegestNotFoundError(
            status_code=404,
            message=(
                f"Não existe {rotulo} com o número '{texto}'. Usa o número tal como aparece "
                f"na aplicação (ex. \"{exemplo}\") ou o número interno."
            ),
            endpoint=endpoint,
        )
    if len(encontrados) > 1:
        raise ValueError(f"O número '{texto}' corresponde a mais do que um(a) {rotulo}.")
    return int(encontrados[0]["number"])


_MAX_PAGINAS_RESOLVER = 5


async def resolver_numero_os(client: OfficegestClient, numero: int | str) -> int:
    """Aceita o número interno de uma Ordem de Serviço (ex. 100007) ou o
    número legível (`document_number`, ex. "OSV 1/7") e devolve o
    interno. A API não filtra as OS por `document_number`: pesquisa por
    texto e fica com a correspondência exata."""
    return await _resolver_numero(
        client, numero, "/workshop/service-orders", "Ordem de Serviço", "OSV 1/7",
        pesquisa="search",
    )


async def resolver_numero_documento(client: OfficegestClient, tipo: str, numero: int | str) -> int:
    """Mesmo princípio de `resolver_numero_os` para documentos de venda:
    aceita o `number` interno ou o número legível (ex. "FT 1/3")."""
    return await _resolver_numero(
        client, numero, f"/sales/documents/{tipo}", f"documento '{tipo}'", f"{tipo} 1/3"
    )


def dias_atraso(data_vencimento: Any, hoje: datetime.date | None = None) -> int | None:
    """Dias desde o vencimento: positivo = vencida há N dias; 0 = vence hoje;
    negativo = faltam N dias. `None` sem data de vencimento válida."""
    if not data_vencimento:
        return None
    try:
        vencimento = datetime.date.fromisoformat(str(data_vencimento)[:10])
    except ValueError:
        return None
    return ((hoje or datetime.date.today()) - vencimento).days


def acrescentar_dias_atraso(linhas: Any, hoje: datetime.date | None = None) -> Any:
    """Acrescenta "dias_atraso" (a partir de "due_date") a cada linha."""
    for linha in linhas if isinstance(linhas, list) else []:
        if isinstance(linha, dict):
            linha["dias_atraso"] = dias_atraso(linha.get("due_date"), hoje)
    return linhas


def ordenacao_por_vencimento(
    ordenar_por: str | None, sentido: str | None
) -> tuple[str | None, str | None]:
    """Traduz `ordenar_por="dias_atraso"` para a ordenação da API por
    vencimento (mais dias de atraso = vencimento mais antigo), para a ordem
    valer para todas as linhas e não só para as devolvidas. Devolve
    (order, sorder) prontos para a query."""
    if ordenar_por == "dias_atraso":
        mais_atrasadas_primeiro = (sentido or "desc") == "desc"
        return "due_date", "ASC" if mais_atrasadas_primeiro else "DESC"
    return ordenar_por, None if sentido is None else sentido.upper()


# Nomes que um agente usa para os números de série e o lote de uma linha.
# Cada rota da API aceita só um deles (compras e vendas: "serialnumbers" e
# "lote"; movimentos de stock: "serial" e "lot") e ignora os outros sem
# erro, por isso as tools convertem para o nome da rota.
def segmento_artigo(codigo: Any) -> str:
    """Código de artigo pronto para o caminho de `/stocks/articles/{article}`,
    `/wmso/articles/{article}` e afins: em base64.

    A API descodifica este segmento quando ele é base64 válido; um código
    enviado em claro que por acaso o seja ("REF1", "A001", "CAFE") seria
    descodificado para outro valor e dava 404 (ou, numa escrita, outro
    artigo). Em base64 chega sempre intacto. Se a codificação tiver `/`
    (mudaria o caminho; só com "?" no código), segue em claro.
    """
    texto = str(codigo)
    codificado = base64.b64encode(texto.encode("utf-8")).decode("ascii")
    return texto if "/" in codificado else codificado


NOMES_SERIES_LINHA = ("serialnumbers", "serial_numbers", "serial", "numeros_serie")
NOMES_LOTE_LINHA = ("lote", "lot", "lot_id")


def _quantidade_inteira(valor: Any) -> int | None:
    try:
        numero = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    return int(numero) if numero == numero.to_integral_value() else None


def normalizar_series_lote(
    linhas: list[Any], chave_series: str, chave_lote: str
) -> list[Any]:
    """Devolve as linhas com os números de série em `chave_series` (lista,
    um por unidade da quantidade) e o lote em `chave_lote` (texto),
    aceitando qualquer dos nomes de `NOMES_SERIES_LINHA`/`NOMES_LOTE_LINHA`.
    Texto "SN1;SN2" passa a lista. Recusa nomes em conflito e uma contagem
    de séries diferente da quantidade (a API recusa-a ou, com outro nome,
    ignora as séries)."""
    resultado: list[Any] = []
    for indice, original in enumerate(linhas):
        if not isinstance(original, dict):
            resultado.append(original)
            continue
        linha = dict(original)
        for nomes, alvo in ((NOMES_SERIES_LINHA, chave_series), (NOMES_LOTE_LINHA, chave_lote)):
            presentes = [n for n in nomes if n in linha]
            if not presentes:
                continue
            valores = [linha.pop(n) for n in presentes]
            if any(v != valores[0] for v in valores[1:]):
                raise ValueError(
                    f"linhas[{indice}] tem {' e '.join(presentes)} com valores "
                    f"diferentes; indica só \"{alvo}\"."
                )
            linha[alvo] = valores[0]
        if chave_series in linha:
            series = linha[chave_series]
            if isinstance(series, str):
                series = [s.strip() for s in series.split(";") if s.strip()]
            if not isinstance(series, list) or not series:
                raise ValueError(
                    f"linhas[{indice}].{chave_series} tem de ser uma lista com um "
                    'número de série por unidade, ex. ["SN1", "SN2"] para quantidade 2.'
                )
            series = [str(s).strip() for s in series]
            quantidade = _quantidade_inteira(linha.get("quantity"))
            if quantidade is not None and len(series) != quantidade:
                raise ValueError(
                    f"linhas[{indice}] tem {len(series)} número(s) de série para a "
                    f"quantidade {linha.get('quantity')}; é preciso um por unidade."
                )
            linha[chave_series] = series
        if chave_lote in linha and linha[chave_lote] is not None:
            linha[chave_lote] = str(linha[chave_lote]).strip()
        resultado.append(linha)
    return resultado


# Campos de linha que, com valor 0, não mudam o documento: servem para
# distinguir linhas repetidas (ver `distinguir_linhas_repetidas`).
CHAVES_NEUTRAS_LINHA = ("discount", "discount2")


def _valor_solto(valor: Any) -> Any:
    """Forma de comparar valores como a API: 1, 1.0 e "1" contam como iguais."""
    if isinstance(valor, bool) or valor is None:
        return valor
    try:
        return format(Decimal(str(valor).strip().replace(",", ".")).normalize(), "f")
    except (InvalidOperation, ValueError):
        return str(valor)


def _identidade_linha(linha: dict[str, Any]) -> str:
    return json.dumps(
        {k: _valor_solto(v) if not isinstance(v, (list, dict)) else v for k, v in linha.items()},
        sort_keys=True,
        default=str,
    )


def distinguir_linhas_repetidas(
    linhas: list[dict[str, Any]],
    chaves_neutras: tuple[str, ...] = CHAVES_NEUTRAS_LINHA,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Mantém as linhas repetidas de um documento, pela mesma ordem.

    A API descarta em silêncio as linhas iguais a outra do mesmo pedido
    (comparação solta: 1 e "1" são iguais), mas não as que têm um campo a
    mais. Cada repetição segue com uma chave neutra a 0 explícita (por
    omissão `discount`, `discount2` ou as duas), que não muda o documento.
    Quando já não há forma de a distinguir (sem chaves neutras livres),
    junta-se à primeira, com a quantidade somada; se a soma der uma linha
    igual a outra, junta-se também a essa.

    Devolve as linhas e um aviso para a resposta (vazio se não houve
    repetições)."""
    resultado: list[dict[str, Any] | None] = []
    enviadas: dict[str, int] = {}
    distinguidas = juntas = 0
    for original in linhas:
        linha = dict(original)
        chave = _identidade_linha(linha)
        if chave not in enviadas:
            enviadas[chave] = len(resultado)
            resultado.append(linha)
            continue
        livres = [k for k in chaves_neutras if k not in linha]
        variantes = [
            dict.fromkeys(combinacao, 0)
            for tamanho in range(1, len(livres) + 1)
            for combinacao in itertools.combinations(livres, tamanho)
        ]
        for variante in variantes:
            candidata = {**linha, **variante}
            chave_candidata = _identidade_linha(candidata)
            if chave_candidata not in enviadas:
                enviadas[chave_candidata] = len(resultado)
                resultado.append(candidata)
                distinguidas += 1
                break
        else:
            indice = enviadas[chave]
            alvo = resultado[indice]
            assert alvo is not None
            if linha.get("quantity") is None or alvo.get("quantity") is None:
                # Sem quantidade não há o que somar; a API recusa-a com 422.
                resultado.append(linha)
                continue
            del enviadas[chave]
            _somar_quantidade(alvo, linha)
            juntas += 1
            # A soma pode dar uma linha igual a outra já enviada: junta-as
            # também, até não haver iguais.
            nova = _identidade_linha(alvo)
            while nova in enviadas:
                outro_indice = enviadas.pop(nova)
                outro = resultado[outro_indice]
                assert outro is not None
                _somar_quantidade(outro, alvo)
                resultado[indice] = None
                alvo, indice = outro, outro_indice
                nova = _identidade_linha(alvo)
            enviadas[nova] = indice
    finais = [linha for linha in resultado if linha is not None]
    if not (distinguidas or juntas):
        return finais, {}
    partes = []
    if distinguidas:
        partes.append(
            f"{distinguidas} linha(s) igual(is) a outra seguiram com desconto 0 "
            "explícito, para a API não as descartar (o documento não muda)"
        )
    if juntas:
        partes.append(
            f"{juntas} linha(s) igual(is) a outra foram juntas a ela, com a "
            "quantidade somada, por não haver forma de as manter separadas"
        )
    return finais, {"linhas_repetidas": "; ".join(partes) + "."}


# Campos de linha das rotas simplificadas ("drafts-lite") de vendas e compras;
# a API descarta os restantes sem erro.
_CAMPOS_LINHA_SIMPLIFICADA = {
    "article_id": "article_id",
    "idarticle": "article_id",
    "quantity": "quantity",
    "selling_price": "selling_price",
    "sellingprice": "selling_price",
}


def linhas_simplificadas(
    linhas: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Linhas de um documento simplificado com os nomes atuais da API
    ("article_id", "quantity", "selling_price"); aceita também "idarticle" e
    "sellingprice". Recusa campos que a API não guarda e valores inválidos.
    Linhas iguais juntam-se, com a quantidade somada: a API descartava-as.

    Devolve as linhas e um aviso para a resposta (vazio se nada se juntou)."""
    if not linhas:
        raise ValueError("Indica pelo menos uma linha.")
    convertidas: list[dict[str, Any]] = []
    for indice, original in enumerate(linhas, start=1):
        if not isinstance(original, dict):
            raise ValueError(
                f'Linha {indice}: tem de ser um objeto, ex. {{"article_id": "REF-001", "quantity": 2}}.'
            )
        ignorados = sorted(set(original) - set(_CAMPOS_LINHA_SIMPLIFICADA))
        if ignorados:
            raise ValueError(
                f"Linha {indice}: {ignorados} não se guarda num documento simplificado. Só "
                '"article_id", "quantity" e "selling_price"; para descontos, IVA, séries ou '
                "lotes usa a tool de criação normal."
            )
        linha: dict[str, Any] = {}
        for nome, valor in original.items():
            atual = _CAMPOS_LINHA_SIMPLIFICADA[nome]
            if valor is None:
                continue
            if atual in linha and linha[atual] != valor:
                raise ValueError(f"Linha {indice}: '{atual}' indicado duas vezes com valores diferentes.")
            linha[atual] = valor
        artigo = str(linha.get("article_id") or "").strip()
        if not artigo:
            raise ValueError(f'Linha {indice}: falta "article_id" (referência do artigo).')
        linha["article_id"] = artigo
        # Sem quantidade a API assume 1: explícita, para se poder somar.
        linha.setdefault("quantity", 1)
        for campo in ("quantity", "selling_price"):
            if campo not in linha:
                continue
            valor = linha[campo]
            try:
                numero = Decimal(str(valor).strip().replace(",", "."))
            except InvalidOperation:
                numero = Decimal("NaN")
            if isinstance(valor, bool) or not numero.is_finite():
                raise ValueError(f"Linha {indice}: '{campo}' tem de ser um número (ex. 2.5), não {valor!r}.")
            if numero < 0 or (campo == "quantity" and numero == 0):
                minimo = "maior que 0" if campo == "quantity" else "0 ou mais (não negativo)"
                raise ValueError(f"Linha {indice}: '{campo}' tem de ser {minimo}.")
            linha[campo] = int(numero) if numero == numero.to_integral_value() else float(numero)
        convertidas.append(linha)
    return distinguir_linhas_repetidas(convertidas, chaves_neutras=())


def _somar_quantidade(alvo: dict[str, Any], linha: dict[str, Any]) -> None:
    soma = Decimal(str(alvo["quantity"])) + Decimal(str(linha["quantity"]))
    alvo["quantity"] = int(soma) if soma == soma.to_integral_value() else float(soma)


def aviso_linhas_criadas(enviadas: int, criadas: Any) -> dict[str, Any]:
    """Aviso quando a API criou menos linhas do que as enviadas."""
    if isinstance(criadas, list) and len(criadas) < enviadas:
        return {
            "aviso_linhas": (
                f"Foram enviadas {enviadas} linhas e a API criou {len(criadas)}: "
                "confirma o documento antes de o usar."
            )
        }
    return {}


def acrescentar_filtros(
    params: dict[str, Any],
    filtros: dict[str, dict[str, Any]] | None,
    prefixo: str = "filter",
) -> None:
    """Acrescenta a `params` os filtros {campo: {operador: valor}} como
    `prefixo[campo][operador]=valor`: listas viram valores separados por
    vírgulas e booleanos 0/1. Recusa filtros mal formados e filtros que
    repetem um parâmetro já definido pelos argumentos da tool."""
    for campo, operadores in (filtros or {}).items():
        if not isinstance(operadores, dict) or not operadores:
            raise ValueError(
                f"O filtro '{campo}' tem de ser {{operador: valor}}, ex. "
                '{"ct": "Silva"}.'
            )
        for operador, valor in operadores.items():
            if isinstance(valor, bool):
                valor = int(valor)
            elif isinstance(valor, (list, tuple)):
                valor = ",".join(str(v) for v in valor)
            chave = f"{prefixo}[{campo}][{operador}]"
            if chave in params:
                raise ValueError(
                    f"O filtro {chave} repete um argumento da tool; indica-o só uma vez."
                )
            params[chave] = valor


def parametros_pagina(limit: int | None, page: int | None) -> dict[str, Any]:
    """Parâmetros `limit`/`page` indicados, para as listas paginadas."""
    params: dict[str, Any] = {}
    if limit is not None:
        params["limit"] = limit
    if page is not None:
        params["page"] = page
    return params
