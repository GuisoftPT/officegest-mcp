"""Normalização de matrículas portuguesas.

A API só encontra uma viatura com a matrícula exatamente como está gravada
("34-FR-71"); "34FR71", "34 fr 71" ou "34.FR.71" dão "não existe". O
`OfficegestMCP` aplica `normalizar_matricula` ao parâmetro `matricula` de
todas as tools antes de chamar a API.

Só converte o que tem a forma de uma matrícula portuguesa: 6 caracteres em
3 pares, cada par só com algarismos ou só com letras (00-00-AA, 00-AA-00,
AA-00-00, AA-00-AA). Qualquer outro texto (matrículas estrangeiras,
pesquisas parciais) passa sem alterações.
"""

from __future__ import annotations

import re

_SEPARADORES = re.compile(r"[\s\-._/]+")
_PAR = re.compile(r"^(?:\d{2}|[A-Z]{2})$")


def normalizar_matricula(valor: str) -> str:
    compacta = _SEPARADORES.sub("", valor.strip()).upper()
    if len(compacta) != 6:
        return valor
    pares = [compacta[i:i + 2] for i in range(0, 6, 2)]
    if not all(_PAR.match(par) for par in pares):
        return valor
    return "-".join(pares)
