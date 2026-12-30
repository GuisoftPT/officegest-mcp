"""Título legível (`title` do MCP) gerado a partir do nome da tool, ex.
`listar_ordens_servico` → "Listar ordens de serviço". Os nomes das tools
não têm acentos nem preposições; aqui repõem-se os mais comuns. Uma
palavra que não esteja no dicionário passa tal como está.
"""

from __future__ import annotations

import functools
import re

# Expressões de várias palavras (aplicadas antes das palavras soltas).
_EXPRESSOES: tuple[tuple[str, str], ...] = (
    ("ordem servico", "ordem de serviço"),
    ("ordens servico", "ordens de serviço"),
    ("unidade medida", "unidade de medida"),
    ("unidades medida", "unidades de medida"),
    ("tabela apoio", "tabela de apoio"),
    ("tabela precos", "tabela de preços"),
    ("codigo barras", "código de barras"),
    ("prefixos codigo barras", "prefixos de código de barras"),
    ("centro custo", "centro de custo"),
    ("centros custo", "centros de custo"),
    ("tipo tarefa", "tipo de tarefa"),
    ("tipos tarefa", "tipos de tarefa"),
    ("documento venda", "documento de venda"),
    ("documentos venda", "documentos de venda"),
    ("documento compra", "documento de compra"),
    ("documentos compra", "documentos de compra"),
    ("rascunho venda", "rascunho de venda"),
    ("rascunhos venda", "rascunhos de venda"),
    ("rascunho compra", "rascunho de compra"),
    ("nota credito", "nota de crédito"),
    ("carta conducao", "carta de condução"),
    ("mao obra", "mão de obra"),
    ("plano manutencao", "plano de manutenção"),
    ("plano atividades", "plano de atividades"),
    ("numeros serie", "números de série"),
    ("serie documento", "série de documento"),
    ("series documento", "séries de documento"),
    ("modelo etiqueta", "modelo de etiqueta"),
    ("modelos etiqueta", "modelos de etiqueta"),
    ("campanha preco", "campanha de preço"),
    ("campanhas preco", "campanhas de preço"),
    ("grupo campos extra", "grupo de campos extra"),
    ("tipos movimento stock", "tipos de movimento de stock"),
    ("movimento stock", "movimento de stock"),
    ("movimentos stock", "movimentos de stock"),
    ("quantidades stock", "quantidades em stock"),
    ("contagem stock", "contagem de stock"),
    ("contagens stock", "contagens de stock"),
    ("categoria marcacao", "categoria de marcação"),
    ("categorias marcacao", "categorias de marcação"),
    ("categoria anexo", "categoria de anexo"),
    ("categorias anexo", "categorias de anexo"),
    ("estados sinistro", "estados de sinistro"),
    ("leituras matricula camara", "leituras de matrícula por câmara"),
    ("matricula imagem", "matrícula de uma imagem"),
    ("foto viatura", "foto de viatura"),
    ("faturas clientes por liquidar", "faturas de clientes por liquidar"),
    ("faturas fornecedores por liquidar", "faturas de fornecedores por liquidar"),
    ("viaturas em parque dia", "viaturas em parque por dia"),
    ("marcas viatura", "marcas de viatura"),
    ("modelos viatura", "modelos de viatura"),
    ("modelo viatura", "modelo de viatura"),
    ("versoes viatura", "versões de viatura"),
    ("versao viatura", "versão de viatura"),
    ("grupos tools", "grupos de tools"),
    ("grupo tools", "grupo de tools"),
)

_PALAVRAS: dict[str, str] = {
    "variaveis": "variáveis", "decisao": "decisão", "metricas": "métricas", "enderecos": "endereços", "publico": "público", "diferencas": "diferenças", "ligacao": "ligação", "condicoes": "condições", "observacao": "observação", "relatorios": "relatórios", "varios": "vários", "acoes": "ações", "acao": "ação", "lancamentos": "lançamentos", "geracoes": "gerações", "at": "AT", "pos": "POS", "ecoauto": "EcoAuto", "ecovalor": "Ecovalor", "wmso": "WMSO", "rwm": "RWM", "tecdoc": "TecDoc",
    "servico": "serviço", "credito": "crédito", "configuracao": "configuração",
    "numero": "número", "numeros": "números", "marcacao": "marcação",
    "marcacoes": "marcações", "intervencao": "intervenção", "intervencoes": "intervenções",
    "mecanicos": "mecânicos", "relatorio": "relatório", "familia": "família",
    "familias": "famílias", "subfamilia": "subfamília", "subfamilias": "subfamílias",
    "subsubfamilia": "sub-subfamília", "subsubfamilias": "sub-subfamílias",
    "ferias": "férias", "ausencias": "ausências", "codigo": "código",
    "armazem": "armazém", "armazens": "armazéns", "historico": "histórico",
    "proximos": "próximos", "proximas": "próximas", "serie": "série", "series": "séries",
    "diarias": "diárias", "ocupacao": "ocupação", "definicoes": "definições",
    "matricula": "matrícula", "inspecao": "inspeção", "manutencao": "manutenção",
    "iuc": "IUC", "pecas": "peças", "mes": "mês", "versoes": "versões",
    "combustivel": "combustível", "combustiveis": "combustíveis", "precos": "preços",
    "preco": "preço", "composicao": "composição", "dividas": "dívidas", "areas": "áreas",
    "negocio": "negócio", "parametros": "parâmetros", "sessoes": "sessões",
    "catalogo": "catálogo", "licenca": "licença", "modulos": "módulos",
    "organizacao": "organização", "permissoes": "permissões", "validacao": "validação",
    "validacoes": "validações", "rececoes": "receções", "autorizacao": "autorização",
    "provisorios": "provisórios", "sugestoes": "sugestões", "transicoes": "transições",
    "razoes": "razões", "isencao": "isenção", "classificacoes": "classificações",
    "orcamento": "orçamento", "camara": "câmara", "conducao": "condução",
    "agenda": "agenda", "os": "OS", "sms": "SMS", "nif": "NIF", "drive360": "Drive360",
    "dashboard": "dashboard", "intents": "intents", "objetivo": "objetivo",
    "objetivos": "objetivos", "obra": "obra", "aguarda": "aguarda",
    "disponibilidade": "disponibilidade", "assiduidade": "assiduidade",
    "contactos": "contactos", "contacto": "contacto", "logotipo": "logótipo",
    "reparacao": "reparação", "crm": "CRM",
    "dms": "DMS", "qr": "QR", "conteudo": "conteúdo", "pagina": "página", "paginas": "páginas",
    "juncao": "junção", "indexacao": "indexação", "aprovacao": "aprovação",
    "aprovacoes": "aprovações", "associaveis": "associáveis",
}


@functools.lru_cache(maxsize=1024)
def titulo_para(nome: str) -> str:
    texto = " ".join(nome.split("_"))
    for velho, novo in _EXPRESSOES:
        texto = re.sub(rf"\b{re.escape(velho)}\b", novo, texto)
    palavras = [_PALAVRAS.get(p, p) for p in texto.split(" ")]
    titulo = " ".join(palavras)
    return titulo[:1].upper() + titulo[1:]
