"""Módulos Officegest ativos no tenant, lidos da resposta de `POST
/auth/login`, para registar só as tools das áreas que a licença tem
(opcional, `OFFICEGEST_GATE_BY_MODULES`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Nomes confirmados no tenant de testes (POST /auth/login, campo `data.modules`
# — lista plana de strings em minúsculas com hífen, ex. "custom-fields", NÃO
# objetos com id/nome). Só mapeamos aqui os domínios de tools deste MCP que
# dependem de um módulo específico; domínios sem entrada aqui (Clientes,
# Fornecedores, Tabelas de apoio, Utils) são sempre registados — ou porque
# são base do ERP (não aparecem sequer na lista `modules`, ex. "entities"
# não existe como módulo distinto) ou porque são tabelas de configuração
# geral, não específicas de um módulo de negócio.
MODULE_REQUIREMENTS: dict[str, str] = {
    "artigos": "inventory",
    "compras": "purchases",
    "vendas": "sales",
    "crm": "crm",
    "anexos": "attachments",
    "hr": "hr",
    "contabilidade": "accounting",
    "oficina": "workshop",
    "oficina_apoio": "workshop",
    "relatorios_oficina": "workshop",
    "relatorios_vendas": "sales",
    # Confirmado (2026-09-01): "drive360" aparece em `data.modules` do
    # login real deste tenant, não em `data.addons` (que veio sempre
    # vazio) — apesar do nome sugerir um addon de parceiro, a API trata-o
    # como módulo normal, mesmo mecanismo dos restantes acima.
    "drive360": "drive360",
    "dms": "dms",
}


@dataclass(frozen=True)
class Capabilities:
    modules: frozenset[str]
    addons: frozenset[str]

    def has_module(self, module: str) -> bool:
        return module in self.modules


def capabilities_from_login_response(data: Any) -> Capabilities | None:
    """Extrai `data.modules`/`data.addons` da resposta de `POST /auth/login`.

    Devolve None se a forma não corresponder ao esperado (resposta antiga
    da API, tenant sem este campo, erro de parsing, etc.) — quem chama deve
    tratar None como "não sei" e registar todas as tools (fail-open): mais
    vale mostrar uma tool a mais do que esconder uma tool válida por um
    bug nosso de parsing.
    """
    if not isinstance(data, dict):
        return None
    inner = data.get("data")
    if not isinstance(inner, dict):
        return None
    modules = inner.get("modules")
    if not isinstance(modules, list):
        return None

    addons = inner.get("addons")
    return Capabilities(
        modules=frozenset(m for m in modules if isinstance(m, str)),
        addons=(
            frozenset(a for a in addons if isinstance(a, str))
            if isinstance(addons, list)
            else frozenset()
        ),
    )
