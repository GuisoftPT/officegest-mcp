"""Utilitários partilhados entre os módulos de tools."""

from __future__ import annotations

import datetime
import re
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
    client: OfficegestClient, numero: int | str, endpoint: str, rotulo: str, exemplo: str
) -> int:
    if isinstance(numero, int):
        return numero
    texto = numero.strip()
    if texto.isdigit():
        return int(texto)
    response = await client.get(endpoint, params={"document_number": texto, "limit": 2})
    encontrados = response.get("data", []) if isinstance(response, dict) else []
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


async def resolver_numero_os(client: OfficegestClient, numero: int | str) -> int:
    """Aceita o número interno de uma Ordem de Serviço (ex. 100007) ou o
    número legível (`document_number`, ex. "OSV 1/7") e devolve o
    interno — o filtro `document_number` da API é de correspondência
    exata."""
    return await _resolver_numero(
        client, numero, "/workshop/service-orders", "Ordem de Serviço", "OSV 1/7"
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
