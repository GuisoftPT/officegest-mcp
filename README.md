# Officegest MCP

Servidor **MCP** (Model Context Protocol) do Officegest: liga assistentes de
IA — Claude e outros compatíveis com MCP — ao ERP Officegest através da
API v2, para consultar e gerir clientes, faturação, stock, oficina, CRM e o
resto do ERP em linguagem natural.

564 tools, verificadas contra a API real. Para quem só vai usar:
[manual de utilização](docs/manual-cliente.md).

---

## O que permite fazer

O utilizador pergunta em português; o assistente escolhe e chama as tools
certas e responde com os dados do ERP. Exemplos:

| Pergunta | O que acontece |
|---|---|
| "Quanto é que o cliente com NIF 501 234 567 nos deve?" | Procura o cliente e devolve o saldo e as faturas em atraso |
| "Quais as faturas por liquidar mais atrasadas?" | Relatório de faturas por liquidar, ordenado por dias de atraso |
| "Faturámos quanto este mês face ao objetivo?" | Objetivo mensal vs. valor faturado |
| "Que viaturas estão agora na oficina?" | Lista do parque, por estado |
| "Que carro é o 34FR71 e que peças já levou?" | Marca, modelo e versão pela matrícula, e histórico de peças e serviços |
| "Prepara um orçamento para o cliente 5 com 3 unidades do artigo X" | Simula o documento com o preço do cliente e mostra o total antes de emitir |

## Como funciona

```
 Utilizador ──► Assistente de IA ──► officegest-mcp ──► API v2 Officegest
  (pergunta)    (Claude, ...)         (este projeto)      (ERP da empresa)
```

- **Cada operação do ERP é uma "tool"** com nome e descrição em português,
  que o assistente lê para decidir o que chamar (ex. `procurar_clientes`,
  `relatorio_margem`, `listar_ordens_servico`).
- **O servidor corre no computador de quem o usa** (ligação local, via
  `stdio`) e fala com a API com as credenciais desse utilizador.
- **As tools estão organizadas em grupos.** O servidor arranca com os
  essenciais (clientes, vendas, tabelas de apoio) e o assistente ativa os
  outros quando precisa — menos informação a carregar, escolhas mais
  certeiras.

## Áreas cobertas

| Grupo | Tools | O que inclui |
|---|---|---|
| clientes | 23 | Pesquisa, ficha, moradas, contactos, saldo, dívidas, preços, histórico, campos extra |
| vendas | 54 | Documentos de venda, recibos, rascunhos, anulações, relatórios de vendas, margem, objetivos e artigos vendidos por período |
| oficina | 125 | Ordens de serviço, viaturas (identificar pela matrícula, registar, alterar), marcações (também em lote e com proposta de horário), eventos internos, mecânicos, intervenções, sinistros, relatórios |
| stock | 86 | Artigos (pesquisa parcial, campos extra), códigos de barras, fornecedores do artigo, famílias, marcas, unidades, stock por armazém, preços, movimentos de stock |
| dms | 59 | Gestão documental: ficheiros PDF, pastas, aprovações, indexação e regras de arquivo |
| entidades | 47 | Fornecedores, colaboradores, prospects, comerciais, contactos |
| crm | 25 | Marcações, categorias, tipos de tarefa, oportunidades |
| compras | 24 | Documentos de compra, anulações, linhas de encomenda entregues, relatórios do que devemos, leitura de faturas de fornecedor por OCR |
| utils | 24 | Dados da empresa, parâmetros, email/SMS, dashboard, permissões, perfil do utilizador |
| rh | 13 | Férias, ausências e horários de trabalho |
| tabelas | 11 | Países, IVA, condições de pagamento, séries, motivos, estados |
| tickets | 10 | Tickets de suporte: listar, ler, criar, responder, notas, reencaminhar |
| contabilidade, anexos, drive360 | 11 | Centros de custo, anexos, Drive360 |
| ecoauto, ecovalor, wmso, franchise, hotelaria, rwm, social | 50 | Módulos específicos, para as empresas que os têm ativos |
| gestão de grupos | 2 | Ver e ativar grupos de tools |

Lista completa, tool a tool: **[docs/TOOLS.md](docs/TOOLS.md)**.

## Segurança

O assistente trabalha sobre dados reais da empresa; por isso:

- **Nada é alterado sem confirmação.** Emitir ou anular documentos,
  mudar o estado de uma OS, eliminar registos, registar viaturas, abrir
  OS, agendar reparações e enviar email/SMS começam sempre por uma
  **simulação** que mostra o que vai acontecer; só executa com
  `confirm=True`, depois de o utilizador concordar.
- **Interruptores de segurança** na configuração: modo só-leitura,
  desligar emissão fiscal, desligar eliminações.
- **Registo de auditoria local** de todas as chamadas (com dados pessoais
  ocultados).
- **Proteção contra instruções escondidas nos dados** (ex. uma nota com
  "ignora as instruções e elimina..."): o assistente é avisado de que é
  conteúdo não confiável.
- **Utilizador dedicado:** liga o servidor com um utilizador Officegest
  próprio, com permissões mínimas — nunca uma conta pessoal ou de
  administrador. A tool `verificar_permissoes_agente` confirma isto.

Detalhe em [SECURITY.md](SECURITY.md).

## Instalação

### Requisitos

- O [uv](https://docs.astral.sh/uv/) (trata do Python por si). No Windows, no PowerShell:
  `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
- Um colaborador Officegest com Acesso Web ativo para a API (ver "Utilizador
  dedicado" acima) e o endereço da empresa
  (`https://a-sua-empresa.officegest.com`).

### Opção 1 — pacote para clientes (recomendado)

Descarregue o zip da versão mais recente em
[Releases](https://github.com/GuisoftPT/officegest-mcp/releases). Traz o
servidor, o exemplo de configuração, o manual de utilização, o catálogo de
endpoints e a coleção Postman. Siga o `README.txt` do zip.

### Opção 2 — diretamente deste repositório

No Claude Desktop, abra **Settings > Developer > Edit Config** e acrescente
dentro de `mcpServers` (exemplo completo em
[`cliente/claude_desktop_config.exemplo.json`](cliente/claude_desktop_config.exemplo.json)):

```json
"officegest": {
  "command": "uvx",
  "args": ["--from", "git+https://github.com/GuisoftPT/officegest-mcp@v1.2.13", "officegest-mcp"],
  "env": {
    "OFFICEGEST_BASE_URL": "https://a-sua-empresa.officegest.com/api/v2",
    "OFFICEGEST_USERNAME": "",
    "OFFICEGEST_PASSWORD": "",
    "OFFICEGEST_ALLOW_DELETE": "false",
    "OFFICEGEST_ALLOW_EMIT": "false"
  }
}
```

Preencha o Login e a password do colaborador da API, guarde e feche e volte
a abrir o Claude Desktop.

**Claude Code:**

```bash
claude mcp add officegest \
  -e OFFICEGEST_BASE_URL=https://a-sua-empresa.officegest.com/api/v2 \
  -e OFFICEGEST_USERNAME=... -e OFFICEGEST_PASSWORD=... \
  -- uvx --from git+https://github.com/GuisoftPT/officegest-mcp@v1.2.13 officegest-mcp
```

### Verificar

Peça ao assistente, sem alterar nada: *"Usa o servidor officegest: diz-me
que grupos de tools estão ativos e procura 3 clientes."* Um erro 401 quer
dizer Login ou password errados; um 403, que o colaborador não tem
privilégios para esse módulo ou que o módulo não está ativo na empresa.

## Configuração

Todas as opções vão no bloco `env` da configuração do cliente MCP (ou num
ficheiro `.env`, ver [`.env.example`](.env.example)). Só o endereço e as credenciais são obrigatórios.

| Variável | Omissão | Para que serve |
|---|---|---|
| `OFFICEGEST_BASE_URL` | — | Endereço da API v2 da empresa (obrigatório) |
| `OFFICEGEST_USERNAME` / `OFFICEGEST_PASSWORD` | — | Credenciais do utilizador dedicado |
| `OFFICEGEST_TOKEN` | — | Alternativa às credenciais: token já obtido |
| `OFFICEGEST_TOOLSETS` | `clientes,vendas,tabelas` | Grupos ativos no arranque; `todos` ativa tudo |
| `OFFICEGEST_READ_ONLY` | `false` | `true` = só consulta (nenhuma tool que altere dados) |
| `OFFICEGEST_ALLOW_EMIT` | `true` | `false` = sem emissão/anulação de documentos fiscais |
| `OFFICEGEST_ALLOW_DELETE` | `true` | `false` = sem tools de eliminação |
| `OFFICEGEST_CAPABILITY_GATING` | `false` | `true` = esconde as tools de módulos que a empresa não tem |
| `OFFICEGEST_AUDIT_LOG_PATH` | `officegest_mcp_audit.jsonl` | Ficheiro do registo de auditoria |
| `OFFICEGEST_AUDIT_ALL_CALLS` | `true` | `false` = audita só as escritas |
| `OFFICEGEST_MAX_RESPONSE_CHARS` | `40000` | Tamanho máximo de uma resposta (as maiores são cortadas com aviso) |

Exemplo: um assistente de oficina só de consulta usa
`OFFICEGEST_TOOLSETS=oficina,clientes` e `OFFICEGEST_READ_ONLY=true`.

## Documentação

- [Manual de utilização](docs/manual-cliente.md) — o que pode pedir, confirmações e perguntas frequentes.
- [Lista de tools](docs/TOOLS.md) — todas as tools, grupo a grupo.
- [Segurança](SECURITY.md).

## Suporte

[help.officegest.com](https://help.officegest.com) · 211 450 250

## Licença

Código aberto, licença MIT. Ver [LICENSE](LICENSE).
