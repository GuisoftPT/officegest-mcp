from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Self

import httpx

from .auth import AuthManager
from .capabilities import Capabilities
from .config import Config
from .errors import (
    MENSAGEM_MUDAR_PASSWORD,
    OfficegestAPIError,
    OfficegestModuleUnavailableError,
    OfficegestNotFoundError,
    codigo_erro_api,
)

logger = logging.getLogger("officegest_mcp.client")

MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 0.5
# Teto da espera pedida por `Retry-After` num `429`: acima disto devolve-se o
# erro ao agente em vez de deixar a chamada da tool pendurada.
MAX_RETRY_AFTER_SECONDS = 20.0
# Só estes métodos se repetem depois de um timeout de leitura ou de um 5xx: num
# `POST`/`PATCH`/`DELETE` o servidor pode já ter feito a escrita, e repetir
# emitiria documentos fiscais em duplicado.
_METODOS_REPETIVEIS = frozenset({"GET", "HEAD", "OPTIONS"})
# Caracteres que nunca podem aparecer no caminho: `?` e `#` mudariam a rota
# (query/fragmento); a barra invertida e os caracteres de controlo não são
# caminhos válidos.
_CARACTERES_PROIBIDOS_CAMINHO = frozenset("?#" + chr(92)) | {chr(c) for c in range(32)} | {
    chr(127)
}
# Pontos e barras codificados: o servidor pode descodificá-los e mudar a rota.
_CODIFICADOS_PROIBIDOS = re.compile(r"%(2e|2f|5c)", re.IGNORECASE)


class CaminhoInvalidoError(ValueError):
    """Um parâmetro da tool produziu um caminho de API inválido (ex. com
    `..`, `?` ou `#`), que mudaria o recurso afetado pelo pedido."""


def validar_caminho(path: str) -> None:
    """Recusa caminhos que o httpx ou o servidor reescreveriam para outro
    recurso: segmentos `.`/`..` (normalizados do lado do cliente), segmentos
    vazios, `?`, `#`, barra invertida, pontos/barras codificados e caracteres
    de controlo. Os IDs vêm de parâmetros das tools, que um agente pode
    preencher com texto copiado de dados não confiáveis."""
    if any(c in _CARACTERES_PROIBIDOS_CAMINHO for c in path) or _CODIFICADOS_PROIBIDOS.search(
        path
    ):
        raise CaminhoInvalidoError(
            "Um dos identificadores contém caracteres não permitidos (?, #, barra "
            "invertida ou caracteres de controlo). Usa o identificador tal como aparece "
            "no Officegest."
        )
    segmentos = path.lstrip("/").split("/")
    if any(seg in ("", ".", "..") for seg in segmentos):
        raise CaminhoInvalidoError(
            "Um dos identificadores está vazio ou contém '/', '.' ou '..'. Usa o "
            "identificador tal como aparece no Officegest."
        )


class OfficegestClient:
    """Wrapper HTTP genérico para a API Officegest v2.

    Responsabilidades: valida o caminho (`validar_caminho`), injeta o header
    Authorization, repete os pedidos de leitura em erros de rede/5xx com
    backoff exponencial (as escritas só se repetem quando a ligação nem
    chegou a abrir, para não duplicar documentos), respeita `Retry-After`
    nos `429` (com `retry_writes=False`, as escritas recusadas com `401` ou
    `429` não se repetem), e traduz respostas de erro em exceções tipadas com contexto
    suficiente para a tool gerar uma mensagem útil ao agente.
    """

    def __init__(
        self,
        config: Config,
        *,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._config = config
        self._http = httpx.AsyncClient(
            base_url=config.base_url, timeout=timeout, transport=transport
        )
        self._auth = AuthManager(config, self._http)

    async def aclose(self) -> None:
        await self._http.aclose()

    @property
    def config(self) -> Config:
        """Exposto para as tools consultarem opções como `allow_emit`
        (ver `tools/vendas.py`) sem precisar de threading um parâmetro
        `config` extra em cada `register(mcp, client)` — todas as
        tools já recebem `client`."""
        return self._config

    @property
    def capabilities(self) -> Capabilities | None:
        return self._auth.capabilities

    async def ensure_capabilities(self) -> Capabilities | None:
        """Garante que já houve login (fazendo-o agora se necessário) e
        devolve as capacidades resultantes. Usado no arranque do servidor
        para decidir que tools registar (ver capabilities.py) — chamar
        pedidos de negócio não precisa disto, `ensure_token()` já trata do
        login lazy normal."""
        await self._auth.ensure_token()
        return self._auth.capabilities

    @property
    def user_id(self) -> int | None:
        return self._auth.user_id

    async def ensure_user_id(self) -> int | None:
        """Garante que já houve login e devolve o ID do utilizador destas
        credenciais. Usado por `verificar_permissoes_agente`
        (tools/permissoes.py), que precisa do ID para montar o path
        `/ai/users/{id}/permissions`."""
        await self._auth.ensure_token()
        return self._auth.user_id

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        _retried_after_401: bool = False,
    ) -> httpx.Response:
        validar_caminho(path)
        token = await self._auth.ensure_token()
        headers = {"Authorization": f"Bearer {token}"}
        repetivel = method.upper() in _METODOS_REPETIVEIS

        last_exc: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = await self._http.request(
                    method,
                    path,
                    params=params,
                    json=json,
                    data=data,
                    files=files,
                    headers=headers,
                )
            except httpx.TransportError as exc:
                last_exc = exc
                # Sem ligação estabelecida o pedido nunca chegou ao servidor:
                # repetir é seguro para qualquer método.
                nao_enviado = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))
                if not (repetivel or nao_enviado):
                    raise OfficegestAPIError(
                        status_code=0,
                        message=(
                            f"Sem resposta da API a {method} {path} ({type(exc).__name__}). "
                            "O pedido pode ter sido processado: confirma com a tool de "
                            "consulta correspondente antes de o repetir."
                        ),
                        endpoint=path,
                    ) from exc
                if attempt == MAX_RETRIES:
                    raise OfficegestAPIError(
                        status_code=0,
                        message=f"Falha de rede a chamar {method} {path}: {exc}",
                        endpoint=path,
                    ) from exc
                await asyncio.sleep(BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)))
                continue

            if response.status_code == 401 and not _retried_after_401:
                await self._auth.refresh(stale_token=token)
                if not (repetivel or self._config.retry_writes):
                    raise OfficegestAPIError(
                        status_code=401,
                        message=(
                            f"401 em {method} {path}: a sessão expirou e foi renovada, mas o "
                            "pedido não se repetiu (OFFICEGEST_RETRY_WRITES=false). A API "
                            "recusa-o antes de gravar: repete-o se for para fazer."
                        ),
                        endpoint=path,
                    )
                return await self.request(
                    method,
                    path,
                    params=params,
                    json=json,
                    data=data,
                    files=files,
                    _retried_after_401=True,
                )

            if response.status_code >= 500:
                if attempt == MAX_RETRIES or not repetivel:
                    _raise_for_response(response, path)
                await asyncio.sleep(BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)))
                continue

            if response.status_code == 429:
                if (
                    attempt == MAX_RETRIES
                    or _quota_mensal_esgotada(_corpo_json(response))
                    or not (repetivel or self._config.retry_writes)
                ):
                    _raise_for_response(response, path)
                espera = _parse_retry_after(response.headers.get("Retry-After"))
                if espera is None:
                    espera = BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))
                if espera > MAX_RETRY_AFTER_SECONDS:
                    _raise_for_response(response, path)
                logger.warning(
                    "429 (rate limit) em %s %s — a esperar %.1fs antes de repetir "
                    "(tentativa %d/%d).",
                    method,
                    path,
                    espera,
                    attempt,
                    MAX_RETRIES,
                )
                await asyncio.sleep(espera)
                continue

            if response.is_error:
                _raise_for_response(response, path)

            return response

        raise OfficegestAPIError(
            status_code=0,
            message=f"Retries esgotados em {method} {path}: {last_exc}",
            endpoint=path,
        )

    async def get(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        response = await self.request("GET", path, params=params)
        # Algumas listagens respondem 204 sem corpo quando não há registos
        # (ex. picagens de uma OS sem tempos): é uma lista vazia, não erro.
        dados = _parse_json_or_none(response)
        return {} if dados is None else dados

    async def post(
        self,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """`data`/`files` são para pedidos multipart (confirmado: `POST
        /attachments` exige upload de ficheiro, não JSON — ver
        docs/API_NOTES.md). Nunca passar `json` ao mesmo tempo que
        `data`/`files`. `params` (query string) é raro em `POST`, mas
        confirmado necessário em `POST /sales/document-validations/{numero}
        /lines` (exige `?types=...` mesmo sendo um `POST` — ver
        docs/API_NOTES.md)."""
        response = await self.request("POST", path, json=json, data=data, files=files, params=params)
        return _parse_json_or_none(response)

    async def patch(self, path: str, *, json: dict[str, Any] | None = None) -> Any:
        response = await self.request("PATCH", path, json=json)
        return _parse_json_or_none(response)

    async def put(self, path: str, *, json: dict[str, Any] | None = None) -> Any:
        response = await self.request("PUT", path, json=json)
        return _parse_json_or_none(response)

    async def delete(
        self,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Eliminação REAL (verbo HTTP DELETE). Na maioria dos casos não há
        registo nem forma de reverter depois disto — ver
        docs/API_NOTES.md, secção "DELETE real" para a lista completa e o
        critério de risco usado para decidir quais foram implementadas.
        EXCEÇÃO confirmada: `DELETE /sales/document-validations/{numero}
        /lines` não elimina um registo de negócio, só limpa uma marcação
        de validação — reversível de facto chamando o `POST` irmão outra
        vez (ida e volta confirmada no tenant de testes). `params` (query string) segue o mesmo motivo do `POST`
        acima."""
        response = await self.request("DELETE", path, json=json, params=params)
        return _parse_json_or_none(response)


def _parse_retry_after(valor: str | None) -> float | None:
    """Interpreta o header `Retry-After` de uma resposta `429` (RFC 7231
    — segundos, formato mais comum, ou uma data HTTP, mais rara).

    Segue a convenção HTTP standard. Devolve `None` (deixa o chamador cair
    no backoff exponencial já existente) se o header estiver ausente ou
    não for reconhecível."""
    if not valor:
        return None
    try:
        segundos = float(valor)
    except ValueError:
        try:
            data_retry = parsedate_to_datetime(valor)
        except (TypeError, ValueError):
            return None
        if data_retry is None:
            return None
        segundos = (data_retry - datetime.now(timezone.utc)).total_seconds()
    return max(segundos, 0.0)


def _parse_json_or_none(response: httpx.Response) -> Any:
    """Corpo JSON da resposta, ou `{}` quando vem vazio (ex. `204` de
    `PATCH /stocks/articles/{id}`): as tools fazem `response.get(...)` e uma
    escrita já feita não pode acabar num erro de Python, que levaria o agente
    a repeti-la."""
    if response.status_code == 204 or not response.content:
        return {}
    return response.json()


def _extract_api_detail(body: Any) -> str | None:
    """Extrai a mensagem/erros de campo da API Officegest, quando existem
    (forma confirmada: `{"data": {"message": "...", "errors": {...}}}`).

    Sem isto, um erro 422 chegava ao agente só como "Erro 422 em
    /sales/documents/NC", sem o detalhe da API ("number_ori, type_ori and
    line_ori are required") que lhe permite corrigir o pedido sozinho. `str(OfficegestAPIError)`
    é a única coisa que chega ao agente (FastMCP embrulha isto num
    ToolError usando `str(exc)`) — o atributo `body` fica disponível para
    quem apanhar a exceção em Python, mas nunca chega ao agente por si só.

    **Bug corrigido (2026-09-01)**: existe uma SEGUNDA forma de erro desta
    API, `{"data": {"message": "...", "error": {"message": "..."}}}` —
    "error" no SINGULAR, aninhado um nível a mais, visto pela primeira vez
    em `GET /sales/document-validations` sem `types`: o corpo real era
    `{"data": {"error": {"message": "missing_types"}, "message":
    "Unprocessable Content"}}`, mas esta função só via o "message" de topo
    ("Unprocessable Content", inútil) e nunca chegava a "missing_types" (o
    detalhe que de facto explicava o que fazer). Isto tinha levado a
    marcar esta rota como "422 indecifrável, não implementada" numa ronda
    anterior — só descoberto ao inspecionar a resposta em bruto, por fora
    deste cliente, depois de reabrir a investigação. Corrigido para também
    reconhecer esta forma."""
    if not isinstance(body, dict):
        return None
    data = body.get("data")
    if not isinstance(data, dict):
        return None

    partes: list[str] = []
    mensagem = data.get("message")
    if isinstance(mensagem, str) and mensagem:
        partes.append(mensagem)

    erro = data.get("error")
    if isinstance(erro, dict):
        erro_mensagem = erro.get("message")
        if isinstance(erro_mensagem, str) and erro_mensagem:
            partes.append(erro_mensagem)
    elif isinstance(erro, str) and erro:
        partes.append(erro)

    erros = data.get("errors")
    if isinstance(erros, dict) and erros:
        detalhes = "; ".join(f"{campo}: {msg}" for campo, msg in erros.items())
        partes.append(detalhes)

    return " — ".join(partes) if partes else None


def _corpo_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _quota_mensal_esgotada(body: Any) -> bool:
    """Um `429` do limite mensal traz `meta.monthly_remaining` a 0 (o do
    limite por minuto traz `meta.throttle_*`)."""
    meta = body.get("meta") if isinstance(body, dict) else None
    return isinstance(meta, dict) and meta.get("monthly_remaining") == 0


def _raise_for_response(response: httpx.Response, endpoint: str) -> None:
    try:
        body = response.json()
    except ValueError:
        body = response.text

    detalhe = _extract_api_detail(body)
    sufixo = f" ({detalhe})" if detalhe else ""

    if response.status_code == 403 and codigo_erro_api(body) == "PASSWORD_CHANGE_REQUIRED":
        raise OfficegestAPIError(
            status_code=403,
            message=f"403 em {endpoint} — {MENSAGEM_MUDAR_PASSWORD}",
            endpoint=endpoint,
            body=body,
        )

    if response.status_code == 403:
        raise OfficegestModuleUnavailableError(
            status_code=response.status_code,
            message=(
                f"403 em {endpoint} — este módulo pode não estar disponível "
                f"na tua conta Officegest (permissão ou licenciamento){sufixo}."
            ),
            endpoint=endpoint,
            body=body,
        )

    if response.status_code == 404:
        raise OfficegestNotFoundError(
            status_code=response.status_code,
            message=(
                f"404 em {endpoint} — não existe nenhum registo com o "
                f"identificador pedido{sufixo}."
            ),
            endpoint=endpoint,
            body=body,
        )

    if response.status_code == 429 and _quota_mensal_esgotada(body):
        raise OfficegestAPIError(
            status_code=429,
            message=(
                f"429 em {endpoint} — a quota mensal de pedidos à API desta empresa "
                "está esgotada. Não repitas o pedido: cada tentativa recusada também "
                "conta. A quota volta quando a janela mensal reiniciar (o limite "
                "contratado aparece em `obter_licenca`)."
            ),
            endpoint=endpoint,
            body=body,
        )

    if response.status_code == 429:
        espera = _parse_retry_after(response.headers.get("Retry-After"))
        quando = f"daqui a {int(espera) + 1} s" if espera is not None else "dentro de um minuto"
        raise OfficegestAPIError(
            status_code=429,
            message=(
                f"429 em {endpoint} — limite de pedidos da API atingido{sufixo}. Tenta "
                f"outra vez {quando}; entretanto evita chamadas em paralelo ou em ciclo."
            ),
            endpoint=endpoint,
            body=body,
        )

    raise OfficegestAPIError(
        status_code=response.status_code,
        message=f"Erro {response.status_code} em {endpoint}{sufixo}",
        endpoint=endpoint,
        body=body,
    )
