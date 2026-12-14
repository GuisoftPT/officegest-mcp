"""`outputSchema` de cada tool, derivado do código da função.

Quando todos os `return` de uma tool são dicionários literais (o caso da
maioria: `return {"faturas": ..., "total": ...}`), o schema passa a
declarar as chaves (e quais vêm sempre). Os tipos só são afirmados quando
são certos a partir do código — texto, booleano, número, lista ou objeto
literal —, porque o SDK valida cada resposta contra o schema e um tipo
errado faria a tool falhar. Nos restantes casos fica `{"type": "object"}`.
Todos os schemas aceitam chaves extra (`truncado`, `aviso`,
`alerta_conteudo_nao_confiavel`, acrescentadas centralmente).
"""

from __future__ import annotations

import ast
import copy
import functools
import inspect
import textwrap
from typing import Any

_GENERICO: dict[str, Any] = {"type": "object"}


def _tipo(no: ast.expr) -> dict[str, Any]:
    if isinstance(no, ast.Constant):
        if isinstance(no.value, bool):
            return {"type": "boolean"}
        if isinstance(no.value, str):
            return {"type": "string"}
        if isinstance(no.value, (int, float)):
            return {"type": "number"}
    if isinstance(no, ast.JoinedStr):
        return {"type": "string"}
    if isinstance(no, (ast.List, ast.ListComp)):
        return {"type": "array"}
    if isinstance(no, (ast.Dict, ast.DictComp)):
        return {"type": "object"}
    return {}


def _returns(funcao: ast.AsyncFunctionDef | ast.FunctionDef) -> list[ast.Return]:
    """`return` do corpo da função, sem entrar em funções aninhadas."""
    encontrados: list[ast.Return] = []

    def visitar(no: ast.AST) -> None:
        for filho in ast.iter_child_nodes(no):
            if isinstance(filho, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(filho, ast.Return):
                encontrados.append(filho)
            visitar(filho)

    visitar(funcao)
    return encontrados


def esquema_para(fn: Any) -> dict[str, Any]:
    # As funções das tools são recriadas em cada `register()`, mas o código
    # (`__code__`) é o mesmo objeto: a análise faz-se uma vez por tool.
    codigo = getattr(fn, "__code__", None)
    if codigo is None:
        return _analisar(fn)
    return copy.deepcopy(_analisar_em_cache(codigo))


@functools.lru_cache(maxsize=1024)
def _analisar_em_cache(codigo: Any) -> dict[str, Any]:
    return _analisar(codigo)  # inspect.getsource aceita o objeto de código


def _analisar(fn: Any) -> dict[str, Any]:
    try:
        fonte = textwrap.dedent(inspect.getsource(fn))
        arvore = ast.parse(fonte)
    except (OSError, TypeError, SyntaxError):
        return _GENERICO
    funcao = next(
        (n for n in arvore.body if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef))),
        None,
    )
    if funcao is None:
        return _GENERICO
    retornos = _returns(funcao)
    if not retornos or any(not isinstance(r.value, ast.Dict) for r in retornos):
        return _GENERICO

    propriedades: dict[str, dict[str, Any]] = {}
    chaves_por_retorno: list[set[str]] = []
    for retorno in retornos:
        dicionario = retorno.value
        assert isinstance(dicionario, ast.Dict)
        chaves: set[str] = set()
        for chave, valor in zip(dicionario.keys, dicionario.values, strict=True):
            if chave is None:  # **expansão: chaves desconhecidas, mas as outras valem
                continue
            if not (isinstance(chave, ast.Constant) and isinstance(chave.value, str)):
                return _GENERICO
            nome = chave.value
            chaves.add(nome)
            tipo = _tipo(valor)
            if nome in propriedades and propriedades[nome] != tipo:
                propriedades[nome] = {}
            else:
                propriedades.setdefault(nome, tipo)
        chaves_por_retorno.append(chaves)
    if not propriedades:
        return _GENERICO
    sempre = set.intersection(*chaves_por_retorno) if chaves_por_retorno else set()
    esquema: dict[str, Any] = {"type": "object", "properties": propriedades}
    if sempre:
        esquema["required"] = sorted(sempre)
    return esquema
