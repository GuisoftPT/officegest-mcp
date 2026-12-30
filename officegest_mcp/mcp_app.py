"""`FastMCP` com as convenções deste servidor aplicadas no registo de
cada tool, em vez de repetidas à mão em ~345 decoradores:

- **Descrição dos parâmetros no schema**: a secção `Args:` do docstring
  (estilo Google) passa para `inputSchema.properties.<p>.description` e
  sai do texto da tool — o agente lê-a uma vez, junto do parâmetro, e o
  tool search do cliente consegue pesquisá-la.
- **Anotações MCP** (`readOnlyHint`, `destructiveHint`,
  `idempotentHint`, `openWorldHint`) derivadas do verbo do nome da tool.
  Um verbo desconhecido faz falhar o registo: nenhuma tool nova fica por
  classificar.
- **Limite de tamanho das respostas** (`OFFICEGEST_MAX_RESPONSE_CHARS`,
  omissão 40 000 caracteres): acima disso, a maior lista da resposta é
  cortada e a resposta ganha `truncado`/`aviso` com o que fazer.
- **Menos ruído no `tools/list`**: sem os `title` gerados pelo pydantic
  em cada propriedade.
- **`title` legível** em cada tool (`titulos.py`) e **`outputSchema`**
  derivado do código (`esquemas_saida.py`).
- **Modo só-leitura** (`somente_leitura=True`, de `OFFICEGEST_READ_ONLY`):
  as tools que não são de leitura nem chegam a ser registadas.
- **Matrículas normalizadas** (`matriculas.py`): "34FR71" ou "34 fr 71" passam
  a "34-FR-71" antes de chegar à tool.
- **Identificadores que entram no caminho da API validados**
  (`PARAMETROS_DE_CAMINHO`): sem `/`, `..`, `?`, `#`, `%` nem barra
  invertida, para um valor vindo de dados não confiáveis não redirecionar o
  pedido para outro recurso.
- **Segredos ocultados nas respostas** (`ocultar_segredos`): valores de
  campos como `password`, `token` ou `secret` passam a "***".
- **Auditoria de todas as chamadas** com identificador de correlação
  (`audit.registar_chamada`) e **alerta de conteúdo não confiável** nas
  respostas com texto com aspeto de instrução (`conteudo_nao_confiavel.py`).
"""

from __future__ import annotations

import functools
import inspect
import json
import logging
import os
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.lowlevel.server import NotificationOptions
from mcp.server.stdio import stdio_server
from mcp.types import ToolAnnotations

from . import __version__, audit, conteudo_nao_confiavel
from .client import CaminhoInvalidoError
from .esquemas_saida import esquema_para
from .matriculas import normalizar_matricula
from .titulos import titulo_para

logger = logging.getLogger("officegest_mcp.mcp_app")

# Verbo inicial do nome da tool → anotações. `openWorldHint` é False em
# todas exceto envio de email/SMS: as restantes só falam com o ERP do
# próprio tenant, não com o "mundo aberto".
_LEITURA = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
_CRIACAO = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False
)
_ALTERACAO = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
)
_ELIMINACAO = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
)
_ENVIO = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
)

ANOTACOES_POR_VERBO: dict[str, ToolAnnotations] = {
    **dict.fromkeys(
        ["listar", "obter", "procurar", "consultar", "relatorio", "resumo", "verificar"],
        _LEITURA,
    ),
    **dict.fromkeys(["criar", "adicionar", "clonar", "agendar", "gerar"], _CRIACAO),
    **dict.fromkeys(
        ["atualizar", "validar", "atribuir", "concluir", "reabrir", "associar", "converter"],
        _ALTERACAO,
    ),
    **dict.fromkeys(["eliminar", "apagar", "remover", "anular"], _ELIMINACAO),
    "enviar": _ENVIO,
}

_CRIACAO_SERVICO_EXTERNO = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
)

# Exceções por nome de tool, para quando o verbo não chega. `ativar_grupo_tools`
# só muda as tools da sessão, não os dados do ERP: conta como leitura.
# `identificar_viatura` consulta um serviço externo e regista a viatura quando a
# encontra; `ler_fatura_fornecedor` e `ler_matricula_imagem` não alteram o
# ERP, mas cada leitura gasta o serviço de OCR da empresa. `obter_definicoes_drive360` lê com um `PATCH` de
# corpo vazio (a API não tem `GET`), por isso fica fora do modo só-leitura.
# `gerar_codigo_barras_artigo` substitui o código atual com `aplicar=True` e
# `criar_campanha_preco` substitui a regra com a mesma classificação e condição
# de pagamento.
# `listar_documentos_guia_wmso` só lê, mas com um `POST` (filtros no corpo).
ANOTACOES_POR_TOOL: dict[str, ToolAnnotations] = {
    "ativar_grupo_tools": _LEITURA,
    "identificar_viatura": _CRIACAO_SERVICO_EXTERNO,
    "ler_fatura_fornecedor": _CRIACAO_SERVICO_EXTERNO,
    "ler_matricula_imagem": _CRIACAO_SERVICO_EXTERNO,
    "obter_definicoes_drive360": _ALTERACAO,
    "gerar_codigo_barras_artigo": _ALTERACAO,
    "criar_campanha_preco": _ALTERACAO,
    "listar_documentos_guia_wmso": _ALTERACAO,
    "ler_qr_code_ficheiro_dms": _ALTERACAO,
    "ler_zona_ficheiro_dms": _CRIACAO_SERVICO_EXTERNO,
}

# Parâmetros de texto que as tools metem no caminho da API (ex.
# `/stocks/articles/{id_artigo}`); os IDs numéricos já vêm validados pelo tipo
# `int`. Um valor com `/`, `..`, `?` ou `#` mudaria o recurso afetado.
PARAMETROS_DE_CAMINHO = frozenset(
    {
        "matricula",
        "codigo_barras",
        "tipo",
        "tipo_original",
        "tipo_nota_credito",
        "id_artigo",
        "id_familia",
        "id_subfamilia",
        "id_subsubfamilia",
        "id_unidade",
        "id_categoria",
        "id_tipo",
        "codigo",
        "ocr_id",
        "id_correspondencia",
    }
)
_PROIBIDOS_SEGMENTO = re.compile(r"[/\\?#%\x00-\x1f\x7f]")


def validar_parametro_de_caminho(nome: str, valor: str) -> None:
    """Recusa um identificador de texto que mudaria o caminho do pedido
    (vazio, `.`/`..`, `/`, `?`, `#`, `%` ou barra invertida)."""
    if not valor.strip() or valor.strip() in (".", "..") or _PROIBIDOS_SEGMENTO.search(valor):
        raise CaminhoInvalidoError(
            f"'{nome}' inválido ({valor!r}): não pode estar vazio nem conter '/', '?', '#', "
            "'%' ou barra invertida. Usa o código tal como aparece no Officegest; um código "
            "com um destes caracteres não pode ser usado por esta API."
        )


# Campos de resposta cujo valor nunca deve chegar ao agente (credenciais).
# Só se oculta texto: `has_password: true` continua visível.
_CHAVES_SEGREDO = re.compile(r"(password|passwd|senha|secret|api_?key|token|salt)", re.IGNORECASE)


def ocultar_segredos(valor: Any) -> Any:
    """Cópia de `valor` com o texto dos campos de credenciais trocado por "***"."""
    if isinstance(valor, dict):
        return {
            k: "***"
            if isinstance(k, str) and _CHAVES_SEGREDO.search(k) and isinstance(v, str) and v
            else ocultar_segredos(v)
            for k, v in valor.items()
        }
    if isinstance(valor, list):
        return [ocultar_segredos(v) for v in valor]
    return valor

_SECCAO_RE = re.compile(r"^(Args|Returns|Erros|Erro|Raises|Notas|Nota|Exemplo|Exemplos):\s*$")
_ARG_RE = re.compile(r"^    (\w+):\s?(.*)$")


def anotacoes_para(nome: str) -> ToolAnnotations:
    if nome in ANOTACOES_POR_TOOL:
        return ANOTACOES_POR_TOOL[nome]
    verbo = nome.split("_", 1)[0]
    try:
        return ANOTACOES_POR_VERBO[verbo]
    except KeyError:
        raise ValueError(
            f"Tool '{nome}': verbo '{verbo}' sem anotações MCP definidas — acrescenta-o a "
            "ANOTACOES_POR_VERBO ou a tool a ANOTACOES_POR_TOOL em officegest_mcp/mcp_app.py."
        ) from None


def separar_args(docstring: str) -> tuple[str, dict[str, str]]:
    """Divide um docstring estilo Google em (texto sem a secção `Args:`,
    {parâmetro: descrição}). As linhas de continuação de cada argumento
    (indentação maior que 4) são juntadas numa só frase."""
    linhas = inspect.cleandoc(docstring or "").splitlines()
    resto: list[str] = []
    args: dict[str, str] = {}
    atual: str | None = None
    em_args = False
    for linha in linhas:
        if _SECCAO_RE.match(linha):
            em_args = linha.startswith("Args")
            atual = None
            if not em_args:
                resto.append(linha)
            continue
        if not em_args:
            resto.append(linha)
            continue
        if not linha.strip():
            atual = None
            continue
        m = _ARG_RE.match(linha)
        if m:
            atual = m.group(1)
            args[atual] = m.group(2).strip()
        elif atual is not None:
            args[atual] = f"{args[atual]} {linha.strip()}".strip()
        else:
            # Linha fora do padrão dentro de Args — não perder o texto.
            resto.append(linha)
    texto = re.sub(r"\n{3,}", "\n\n", "\n".join(resto)).strip()
    return texto, args


LIMITE_RESPOSTA_OMISSAO = 40_000


def limite_resposta() -> int:
    """Máximo de caracteres (JSON) de uma resposta de tool —
    `OFFICEGEST_MAX_RESPONSE_CHARS`, omissão 40 000 (~11 mil tokens)."""
    try:
        return int(os.getenv("OFFICEGEST_MAX_RESPONSE_CHARS") or LIMITE_RESPOSTA_OMISSAO)
    except ValueError:
        return LIMITE_RESPOSTA_OMISSAO


def _tamanho(valor: Any) -> int:
    return len(json.dumps(valor, ensure_ascii=False, default=str))


def limitar_resposta(resultado: Any, limite: int | None = None) -> Any:
    """Se `resultado` (um dict) passar de `limite` caracteres em JSON,
    corta a maior lista de topo ao número de itens que cabe e acrescenta
    `truncado`/`aviso` a dizer como obter o resto. Sem listas para cortar,
    devolve o resultado tal como está."""
    limite = limite or limite_resposta()
    if not isinstance(resultado, dict) or _tamanho(resultado) <= limite:
        return resultado
    listas = [(k, v) for k, v in resultado.items() if isinstance(v, list) and v]
    if not listas:
        return _cortar_maior_texto(resultado, limite)
    chave, itens = max(listas, key=lambda kv: _tamanho(kv[1]))
    aviso_base = {"truncado": True, "aviso": ""}
    baixo, alto = 0, len(itens)
    while baixo < alto:  # maior n tal que a resposta com itens[:n] cabe no limite
        meio = (baixo + alto + 1) // 2
        if _tamanho({**resultado, chave: itens[:meio], **aviso_base}) + 300 <= limite:
            baixo = meio
        else:
            alto = meio - 1
    cortado = dict(resultado)
    cortado[chave] = itens[:baixo]
    cortado["truncado"] = True
    cortado["aviso"] = (
        f"Resposta truncada: '{chave}' mostra {baixo} de {len(itens)} itens (limite de "
        f"{limite} caracteres). Para o resto, usa filtros mais restritos, um intervalo de "
        "datas menor ou a paginação da tool (limit/page/cursor)."
    )
    return cortado


def _maior_texto(valor: Any, caminho: tuple[Any, ...] = ()) -> tuple[int, tuple[Any, ...]]:
    """(tamanho, caminho) do maior texto dentro de `valor`."""
    if isinstance(valor, str):
        return len(valor), caminho
    if isinstance(valor, dict):
        filhos: Any = valor.items()
    elif isinstance(valor, list):
        filhos = enumerate(valor)
    else:
        return 0, ()
    melhor: tuple[int, tuple[Any, ...]] = (0, ())
    for chave, filho in filhos:
        candidato = _maior_texto(filho, (*caminho, chave))
        if candidato[0] > melhor[0]:
            melhor = candidato
    return melhor


def _cortar_maior_texto(resultado: dict[str, Any], limite: int) -> dict[str, Any]:
    """Sem listas para cortar (ex. uma imagem em base64 num só campo): troca o
    maior texto por uma nota, quando é ele que faz passar o limite."""
    tamanho, caminho = _maior_texto(resultado)
    if not caminho or tamanho < limite // 2:
        return resultado
    cortado: Any = json.loads(json.dumps(resultado, ensure_ascii=False, default=str))
    alvo = cortado
    for chave in caminho[:-1]:
        alvo = alvo[chave]
    alvo[caminho[-1]] = f"[omitido: {tamanho} caracteres]"
    nome = ".".join(str(c) for c in caminho)
    cortado["truncado"] = True
    cortado["aviso"] = (
        f"Resposta truncada: o campo '{nome}' tinha {tamanho} caracteres (limite de "
        f"{limite} caracteres) e foi omitido."
    )
    return cortado


def _limpar_titulos(schema: Any) -> None:
    # Só remove `title` quando o valor é texto (título gerado pelo
    # pydantic) — um parâmetro chamado "title" teria um schema (dict).
    if isinstance(schema, dict):
        if isinstance(schema.get("title"), str):
            del schema["title"]
        for valor in schema.values():
            _limpar_titulos(valor)
    elif isinstance(schema, list):
        for valor in schema:
            _limpar_titulos(valor)


class OfficegestMCP(FastMCP):
    """`FastMCP` com as convenções descritas no docstring deste módulo."""

    def __init__(
        self,
        *args: Any,
        somente_leitura: bool = False,
        obter_utilizador: Callable[[], Awaitable[int | None]] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        # Sem isto, `serverInfo.version` seria a versão do SDK MCP.
        self._mcp_server.version = __version__
        self.somente_leitura = somente_leitura
        self.tools_omitidas: list[str] = []
        self._obter_utilizador = obter_utilizador

    async def run_stdio_async(self) -> None:
        """Como no `FastMCP`, mas a declarar `tools.listChanged`: a lista de
        tools muda quando o agente ativa um grupo (`ativar_grupo_tools`)."""
        async with stdio_server() as (leitura, escrita):
            await self._mcp_server.run(
                leitura,
                escrita,
                self._mcp_server.create_initialization_options(
                    NotificationOptions(tools_changed=True)
                ),
            )

    async def _registar_chamada(
        self, nome: str, argumentos: dict[str, Any], ok: bool, inicio: float, erro: str | None
    ) -> None:
        if not audit.chamadas_ativas():
            return
        utilizador = None
        if self._obter_utilizador is not None:
            try:
                utilizador = await self._obter_utilizador()
            except Exception:
                utilizador = None
        audit.registar_chamada(
            nome,
            argumentos=argumentos,
            ok=ok,
            segundos=time.monotonic() - inicio,
            erro=erro,
            utilizador_id=utilizador,
        )

    def _envolver(self, fn: Any, nome: str) -> Any:
        @functools.wraps(fn)
        async def envolvida(*args: Any, **kwargs: Any) -> Any:
            if isinstance(kwargs.get("matricula"), str):
                kwargs["matricula"] = normalizar_matricula(kwargs["matricula"])
            marca = audit.id_correlacao.set(uuid.uuid4().hex[:12])
            inicio = time.monotonic()
            try:
                try:
                    for parametro in PARAMETROS_DE_CAMINHO.intersection(kwargs):
                        if isinstance(kwargs[parametro], str):
                            validar_parametro_de_caminho(parametro, kwargs[parametro])
                    resultado = await fn(*args, **kwargs)
                except Exception as exc:
                    await self._registar_chamada(nome, kwargs, False, inicio, str(exc))
                    raise
                resultado = limitar_resposta(
                    conteudo_nao_confiavel.anotar(ocultar_segredos(resultado))
                )
                await self._registar_chamada(nome, kwargs, True, inicio, None)
                return resultado
            finally:
                audit.id_correlacao.reset(marca)

        return envolvida

    def add_tool(  # type: ignore[override]
        self,
        fn: Any,
        name: str | None = None,
        title: str | None = None,
        description: str | None = None,
        annotations: ToolAnnotations | None = None,
        **kwargs: Any,
    ) -> None:
        nome = name or fn.__name__
        anotacoes = annotations or anotacoes_para(nome)
        if self.somente_leitura and not anotacoes.readOnlyHint:
            self.tools_omitidas.append(nome)
            return
        texto, args = separar_args(description or fn.__doc__ or "")
        super().add_tool(
            self._envolver(fn, nome) if inspect.iscoroutinefunction(fn) else fn,
            name=nome,
            title=title or titulo_para(nome),
            description=texto,
            annotations=anotacoes,
            **kwargs,
        )
        tool = self._tool_manager.get_tool(nome)
        assert tool is not None
        propriedades = tool.parameters.get("properties", {})
        _limpar_titulos(tool.parameters)
        for parametro, descricao in args.items():
            if parametro in propriedades and descricao:
                propriedades[parametro]["description"] = descricao
        if tool.output_schema is not None:
            tool.output_schema = esquema_para(fn)
