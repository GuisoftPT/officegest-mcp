"""Grupos de tools que se podem ligar/desligar com `OFFICEGEST_TOOLSETS`.

Cada grupo junta um ou mais módulos de `officegest_mcp/tools/`. Por omissão
(variável vazia) só os grupos de `GRUPOS_POR_OMISSAO` são registados; o
agente ativa os outros a pedido com `ativar_grupo_tools`, e
`OFFICEGEST_TOOLSETS=todos` regista tudo logo no arranque. `tabelas` é
sempre registado: outras tools remetem para `listar_tabela_apoio` para
obter códigos (países, IVA, condições de pagamento...).
"""

from __future__ import annotations

GRUPOS: dict[str, tuple[str, ...]] = {
    "clientes": ("clientes",),
    "entidades": ("fornecedores", "colaboradores", "prospects", "comerciais", "contactos"),
    "stock": ("artigos", "tecdoc"),
    "compras": ("compras",),
    "vendas": ("vendas", "relatorios_vendas"),
    "crm": ("crm",),
    "oficina": ("oficina", "oficina_apoio", "relatorios_oficina"),
    "rh": ("hr",),
    "contabilidade": ("contabilidade",),
    "anexos": ("anexos",),
    "dms": ("dms",),
    "utils": ("utils", "permissoes", "parametros", "external_agent"),
    "drive360": ("drive360",),
    "tabelas": ("tabelas",),
    "ecoauto": ("ecoauto",),
    "ecovalor": ("ecovalor",),
    "tickets": ("tickets",),
    "wmso": ("wmso",),
    "franchise": ("franchise",),
    "hotelaria": ("hotelaria",),
    "rwm": ("rwm",),
    "social": ("social",),
}

SEMPRE_ATIVOS = frozenset({"tabelas"})

# Grupos registados no arranque quando OFFICEGEST_TOOLSETS não está definida.
GRUPOS_POR_OMISSAO = frozenset({"clientes", "vendas", "tabelas"})

DESCRICOES: dict[str, str] = {
    "clientes": "Clientes: pesquisa, ficha, moradas, contactos, saldo, dívidas, preços e histórico.",
    "entidades": "Fornecedores, colaboradores, prospects, comerciais e contactos.",
    "stock": "Artigos, famílias, marcas, unidades, stock por armazém, preços e movimentos.",
    "compras": "Documentos e rascunhos de compra, anulações, correspondência de tipos; "
    "relatórios de compras e do que devemos.",
    "vendas": "Documentos de venda, recibos, rascunhos, anulações e relatórios de vendas, "
    "margem e objetivos.",
    "crm": "Marcações CRM, categorias, tipos de tarefa, oportunidades e plano de atividades.",
    "oficina": "Ordens de serviço, viaturas, marcações de oficina, mecânicos, intervenções "
    "e relatórios de oficina.",
    "rh": "Férias, ausências e horários de trabalho de colaboradores.",
    "contabilidade": "Centros de custo.",
    "anexos": "Anexos e categorias de anexos.",
    "dms": "Gestão documental: ficheiros PDF, pastas, aprovações, indexação e regras de arquivo.",
    "utils": "Dados da empresa, licença, parâmetros de cada módulo, email/SMS, dashboard, "
    "permissões, perfil do utilizador e agente externo.",
    "drive360": "Definições Drive360.",
    "tabelas": "Tabelas de apoio (países, IVA, pagamentos, séries, motivos, estados...).",
    "ecoauto": "EcoAuto: processos de abate e desmantelamento de viaturas, peças e checklists.",
    "ecovalor": "Ecovalor: artigos, clientes, documentos, entradas, saídas e métricas.",
    "tickets": "Tickets de suporte: listar, ler, criar, responder, notas e reencaminhar.",
    "wmso": "WMSO: artigos, clientes, fornecedores, stocks e documentos do armazém.",
    "franchise": "Franchise: documentos, pagamentos e comandos das lojas franchisadas.",
    "hotelaria": "Hotelaria: estado de quartos, camas, serviços, condições e plano mensal.",
    "rwm": "RWM: processos.",
    "social": "Área social: relatórios de ocorrências e medicação.",
}

# O que cada grupo permite fazer, em palavras de pedido: o agente vê isto
# antes de ativar um grupo (instruções do servidor e `listar_grupos_tools`)
# e escolhe o grupo certo sem ter de ativar vários "às cegas".
CONTEUDO: dict[str, str] = {
    "clientes": "procurar cliente por NIF/nome, listar clientes com filtros, ficha, moradas, "
    "contactos (telefones, emails, principal), "
    "saldo, dívidas e dias de atraso, conta corrente, preços especiais, vendas mensais e "
    "artigos mais comprados de um cliente, campos extra, campos obrigatórios para criar",
    "entidades": "fornecedores (procurar, ficha, criar, eliminar), colaboradores e "
    "funcionários, grupos de permissões (ver, criar, alterar), prospects/leads, comerciais e "
    "zonas, contactos",
    "stock": "artigos (procurar por texto parcial, ficha, foto, equivalentes, kits, lotes, "
    "nºs de série), "
    "stock por armazém, armazéns, preço de um artigo para um cliente, campanhas de "
    "preço e regra de preço por classificação, famílias, marcas e unidades de artigos, "
    "movimentos de stock (consultar e registar entradas/saídas/transferências), inventários, "
    "códigos de barras (principal e secundários) e etiquetas, fornecedores do artigo "
    "(associar, referência e preço de compra, retirar), campos extra de artigo (ligar grupo, preencher), "
    "listar artigos com filtros, tabela de preços, montar/desmontar kits e componentes, "
    "criar/alterar artigos em lote, linhas de contagens de stock, TecDoc (equivalentes)",
    "compras": "documentos e rascunhos de compra (completos ou simplificados), encomendas e linhas por entregar de um "
    "fornecedor, dar linhas de encomenda como entregues, faturas de fornecedores por pagar, "
    "a quem devemos, total comprado, totais de compras por fornecedor/família/artigo/"
    "tipo de documento, ler uma fatura de fornecedor em PDF por OCR, anular documentos e "
    "recibos de compra, correspondência entre o tipo do documento do fornecedor e o tipo de compra",
    "vendas": "faturas, orçamentos, notas de crédito, recibos e rascunhos (criar, ler, "
    "anular, mudar estado), pagamentos pendentes, picking; relatórios de vendas, margem, "
    "objetivos, top clientes, artigos mais vendidos, artigos vendidos por período/cliente/"
    "viatura, totais de vendas por família/vendedor/loja/marca/cliente, devedores, "
    "fluxo de caixa, relatório Geral Documentos (documentos e totais por cliente/série/"
    "vendedor/tipo, por mês ou por dia), registo de ações de documentos, aprovar "
    "orçamentos, comunicar transporte à AT, lançamentos diretos",
    "crm": "agenda e marcações CRM (criar, alterar, eliminar), categorias, tipos de "
    "tarefa, tarefas (nota, concluir), oportunidades de negócio, campanhas de marketing, "
    "plano de atividades",
    "oficina": "viaturas por matrícula (identificar marca/modelo, registar, alterar, ficha, "
    "peças aplicadas, notas, inspeções em atraso), Ordens "
    "de Serviço (abrir, estados, aguarda peças/autorização, acrescentar e concluir "
    "intervenções, picagens e tempos, notas, imagens, checklists, OS com orçamento "
    "recusado ou por aprovar), agenda e marcações "
    "de oficina (criar, alterar, ligar a OS, várias de uma vez por grupo de intervenções, "
    "propor horários onde o trabalho cabe, converter marcação CRM em marcação de oficina), "
    "eventos internos da agenda (reuniões, formações, bloqueios), receções e "
    "entregas, mecânicos (livres, ocupação, capacidade e tempo marcado por departamento), "
    "viaturas em parque, OS faturadas, horas "
    "vs. objetivo por mecânico, rentabilidade por mecânico, intervenções mais feitas e mais "
    "rentáveis, faturado por marca, marcas atendidas, categorias e campos obrigatórios de "
    "viatura, alertas de inspeção/IUC/seguro/"
    "manutenção, sinistros (consultar e registar), processos, marcas/modelos/combustíveis "
    "de viatura (consultar, criar, alterar), gerações de viatura, definições da agenda, "
    "foto de viatura, ler matrícula de uma foto, câmara de matrículas, Brightmotive",
    "rh": "férias e ausências de colaboradores; marcar e desmarcar dias de férias, registar "
    "e apagar ausências (faltas, baixas), horários de trabalho (criar, alterar, atribuir, "
    "horário em vigor de cada colaborador num dia)",
    "contabilidade": "centros de custo",
    "anexos": "anexos gerais (ficheiros) e categorias de anexo",
    "dms": "gestão documental (DMS): faturas recebidas por email/FTP na caixa de entrada, "
    "arquivar PDFs em pastas, ligar a documentos de compra ou criar a compra a partir do PDF, "
    "ler o QR fiscal, pedidos de aprovação e de conhecimento (o que tenho para aprovar), "
    "tabelas de indexação, modelos de leitura OCR e regras de arquivo",
    "utils": "dados e logótipo da empresa, licença e módulos ativos, utilizadores "
    "ligados, parâmetros (ler e alterar a configuração de cada módulo), enviar email ou "
    "SMS, dashboard e widgets (do colaborador e da empresa), POS, variáveis de decisão, "
    "permissões do agente, novidades, perfil do utilizador ligado (dados, foto)",
    "drive360": "definições da integração Drive360 (fotografia 360º de viaturas)",
    "tabelas": "países, IVA, condições e métodos de pagamento, séries, tipos e estados "
    "de documento, motivos de anulação, contas bancárias e saldos, detalhe de um registo, "
    "criar setor de atividade",
    "ecoauto": "processos de abate de viaturas (procurar, criar, desmantelar), peças, "
    "checklists e fotos (módulo EcoAuto)",
    "ecovalor": "Ecovalor: artigos, clientes, documentos, entradas e saídas, armazéns e "
    "contadores do dashboard (módulo EVM)",
    "tickets": "tickets de suporte (listar, ler conversa, criar, responder, notas internas, "
    "reencaminhar, link público)",
    "wmso": "WMSO: artigos e códigos de barras, clientes, fornecedores, diferenças de stock, "
    "documentos e entradas em loja",
    "franchise": "documentos, linhas, pagamentos e métodos de pagamento das lojas franchisadas",
    "hotelaria": "estado de quartos e camas, serviços, condições, plano mensal, mudar estado "
    "de quartos e linhas de reserva",
    "rwm": "processos RWM (listar, ler, criar, alterar)",
    "social": "relatórios da área social: ocorrências e medicação",
}


def validar_grupos(nomes: list[str]) -> list[str]:
    """Devolve os nomes desconhecidos (vazio se todos forem válidos)."""
    return [n for n in nomes if n not in GRUPOS]


def modulos_ativos(grupos: frozenset[str] | None) -> set[str] | None:
    """Módulos de tools a registar para os grupos pedidos, ou `None` para
    todos (variável por definir)."""
    if grupos is None:
        return None
    return {m for g in (grupos | SEMPRE_ATIVOS) for m in GRUPOS[g]}
