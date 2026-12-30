from __future__ import annotations

import logging

import anyio

from .capabilities import MODULE_REQUIREMENTS, Capabilities
from .client import OfficegestClient
from .config import ConfigError, load_config
from .instructions import INSTRUCOES_SERVIDOR
from .mcp_app import OfficegestMCP
from .toolsets import GRUPOS, modulos_ativos
from .tools import anexos as anexos_tools
from .tools import artigos as artigos_tools
from .tools import clientes as clientes_tools
from .tools import colaboradores as colaboradores_tools
from .tools import comerciais as comerciais_tools
from .tools import compras as compras_tools
from .tools import contabilidade as contabilidade_tools
from .tools import contactos as contactos_tools
from .tools import crm as crm_tools
from .tools import dms as dms_tools
from .tools import drive360 as drive360_tools
from .tools import ecoauto as ecoauto_tools
from .tools import ecovalor as ecovalor_tools
from .tools import franchise as franchise_tools
from .tools import hotelaria as hotelaria_tools
from .tools import external_agent as external_agent_tools
from .tools import fornecedores as fornecedores_tools
from .tools import grupos as grupos_tools
from .tools import hr as hr_tools
from .tools import oficina as oficina_tools
from .tools import oficina_apoio as oficina_apoio_tools
from .tools import parametros as parametros_tools
from .tools import permissoes as permissoes_tools
from .tools import prospects as prospects_tools
from .tools import relatorios_oficina as relatorios_oficina_tools
from .tools import relatorios_vendas as relatorios_vendas_tools
from .tools import rwm as rwm_tools
from .tools import social as social_tools
from .tools import tabelas as tabelas_tools
from .tools import tecdoc as tecdoc_tools
from .tools import tickets as tickets_tools
from .tools import utils as utils_tools
from .tools import vendas as vendas_tools
from .tools import wmso as wmso_tools

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("officegest_mcp.server")

try:
    config = load_config()
except ConfigError as exc:
    logger.error("Configuração inválida: %s", exc)
    raise

client = OfficegestClient(config)

async def _utilizador_atual() -> int | None:
    # Sem forçar login: com credenciais erradas, cada chamada registada na
    # auditoria faria mais uma tentativa de login falhada.
    return client.user_id


mcp = OfficegestMCP(
    "officegest-mcp",
    instructions=INSTRUCOES_SERVIDOR,
    somente_leitura=config.read_only,
    obter_utilizador=_utilizador_atual,
)

# Domínios cujas tools dependem de um módulo Officegest específico (ver
# capabilities.py) e por isso só são registados se o tenant o tiver ativo,
# quando OFFICEGEST_CAPABILITY_GATING está ligado. Clientes, Fornecedores,
# Colaboradores, Prospects, Comerciais, Contactos, Tabelas de apoio e
# Utils não dependem de nenhum módulo opcional (entities é base do
# ERP) — são sempre registados.
_GATED_TOOL_MODULES = {
    "artigos": artigos_tools,
    "compras": compras_tools,
    "vendas": vendas_tools,
    "crm": crm_tools,
    "anexos": anexos_tools,
    "hr": hr_tools,
    "contabilidade": contabilidade_tools,
    "oficina": oficina_tools,
    "oficina_apoio": oficina_apoio_tools,
    "relatorios_oficina": relatorios_oficina_tools,
    "relatorios_vendas": relatorios_vendas_tools,
    "drive360": drive360_tools,
    "dms": dms_tools,
}


_BASE_TOOL_MODULES = {
    "clientes": clientes_tools,
    "fornecedores": fornecedores_tools,
    "colaboradores": colaboradores_tools,
    "prospects": prospects_tools,
    "comerciais": comerciais_tools,
    "contactos": contactos_tools,
    "tabelas": tabelas_tools,
    "utils": utils_tools,
    "permissoes": permissoes_tools,
    "parametros": parametros_tools,
    "external_agent": external_agent_tools,
    # Módulos opcionais cujo nome no login não está confirmado (nenhum ativo
    # no tenant de testes): registados sempre; sem o módulo, a API dá 403.
    "ecoauto": ecoauto_tools,
    "ecovalor": ecovalor_tools,
    "tickets": tickets_tools,
    "wmso": wmso_tools,
    "franchise": franchise_tools,
    "hotelaria": hotelaria_tools,
    "rwm": rwm_tools,
    "social": social_tools,
    "tecdoc": tecdoc_tools,
}

# Módulos escolhidos com OFFICEGEST_TOOLSETS (None = todos).
_MODULOS_ATIVOS = modulos_ativos(config.toolsets)


# Capacidades do tenant, quando conhecidas (gating); None = "não sei",
# regista tudo (fail-open).
_CAPACIDADES: Capabilities | None = None


def _ativo(nome: str) -> bool:
    return _MODULOS_ATIVOS is None or nome in _MODULOS_ATIVOS


def _registar_modulo(nome: str) -> bool:
    """Regista um módulo de tools uma só vez por servidor. Devolve False se
    já estava registado ou se o módulo Officegest correspondente não está
    ativo neste tenant."""
    registados: set[str] = mcp.__dict__.setdefault("_officegest_modulos", set())
    if nome in registados:
        return False
    if nome in _GATED_TOOL_MODULES:
        requerido = MODULE_REQUIREMENTS[nome]
        if _CAPACIDADES is not None and not _CAPACIDADES.has_module(requerido):
            logger.info(
                "Módulo Officegest '%s' não está ativo neste tenant — tools de %s não "
                "foram registadas.",
                requerido,
                nome,
            )
            return False
        modulo = _GATED_TOOL_MODULES[nome]
    else:
        modulo = _BASE_TOOL_MODULES[nome]
    modulo.register(mcp, client)
    registados.add(nome)
    return True


def _register_base_tools() -> None:
    for nome in _BASE_TOOL_MODULES:
        if _ativo(nome):
            _registar_modulo(nome)


def _register_gated_tools(capabilities: Capabilities | None) -> None:
    """Regista os domínios de tools ligados a um módulo Officegest
    opcional. `capabilities is None` significa "não sei" (gating
    desligado, login falhou, ou token estático sem forma de o descobrir) —
    nesse caso regista tudo, fail-open: mais vale mostrar uma tool a mais
    do que esconder uma válida por não conseguirmos confirmar o módulo."""
    global _CAPACIDADES
    _CAPACIDADES = capabilities
    for domain in _GATED_TOOL_MODULES:
        if _ativo(domain):
            _registar_modulo(domain)


def _ativar_grupo(grupo: str) -> list[str]:
    antes = set(mcp._tool_manager._tools)
    for modulo in GRUPOS[grupo]:
        _registar_modulo(modulo)
    return sorted(set(mcp._tool_manager._tools) - antes)


def _grupos_ativos() -> set[str]:
    registados: set[str] = mcp.__dict__.get("_officegest_modulos", set())
    return {g for g, modulos in GRUPOS.items() if all(m in registados for m in modulos)}


def _register_meta_tools() -> None:
    grupos_tools.register(mcp, _ativar_grupo, _grupos_ativos)


# Cada módulo de tools/ regista as suas tools contra `mcp` explicitamente,
# em vez de usar decoradores ao nível do módulo — evita import circular
# entre server.py (dono de `mcp`/`client`) e tools/*.py.
if not config.capability_gating:
    # Comportamento por omissão: regista tudo já no import, sem exigir um
    # login antecipado nem um evento assíncrono no arranque — é o caminho
    # testado desde o início deste projeto.
    _register_meta_tools()
    _register_base_tools()
    _register_gated_tools(None)


async def _async_main() -> None:
    if config.capability_gating:
        # Login antecipado (dentro do MESMO loop assíncrono que depois vai
        # servir o `stdio_server` — reutilizar o `httpx.AsyncClient` entre
        # dois `asyncio.run()`/`anyio.run()` diferentes não é seguro,
        # porque as suas primitivas internas ficam presas ao primeiro
        # loop) para conhecer os módulos do tenant ANTES de decidir que
        # tools expor ao agente.
        if config.uses_static_token:
            logger.warning(
                "OFFICEGEST_CAPABILITY_GATING está ligado mas a autenticação "
                "usa um token estático (OFFICEGEST_TOKEN) — nunca chamamos "
                "/auth/login, por isso não há como saber os módulos do "
                "tenant. A registar todas as tools."
            )
            capabilities = None
        else:
            try:
                capabilities = await client.ensure_capabilities()
            except Exception:
                logger.exception(
                    "Falha ao obter capacidades do tenant no arranque — a "
                    "registar todas as tools."
                )
                capabilities = None
            else:
                if capabilities is None:
                    logger.warning(
                        "Resposta de /auth/login sem 'data.modules' "
                        "reconhecível — a registar todas as tools."
                    )
        _register_meta_tools()
        _register_base_tools()
        _register_gated_tools(capabilities)

    await mcp.run_stdio_async()


def main() -> None:
    anyio.run(_async_main)


if __name__ == "__main__":
    main()
