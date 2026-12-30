# Tools disponíveis

<!-- Gerado por scripts/gerar_lista_tools.py — não editar à mão. -->

Lista completa das tools do servidor, por grupo. Os grupos marcados como
*ativos por omissão* estão disponíveis no arranque; os outros ficam
disponíveis quando o agente os ativa (`ativar_grupo_tools`) ou com
`OFFICEGEST_TOOLSETS`. A descrição completa de cada tool (parâmetros,
respostas, avisos) é a que o agente recebe e está no docstring da função.

**564 tools no total.**

| Grupo | Tools | Ativo por omissão | Conteúdo |
|---|---|---|---|
| [clientes](#clientes) | 23 | sim | Clientes: pesquisa, ficha, moradas, contactos, saldo, dívidas, preços e histórico. |
| [entidades](#entidades) | 47 | a pedido | Fornecedores, colaboradores, prospects, comerciais e contactos. |
| [stock](#stock) | 86 | a pedido | Artigos, famílias, marcas, unidades, stock por armazém, preços e movimentos. |
| [compras](#compras) | 24 | a pedido | Documentos e rascunhos de compra, anulações, correspondência de tipos; relatórios de compras e do que devemos. |
| [vendas](#vendas) | 54 | sim | Documentos de venda, recibos, rascunhos, anulações e relatórios de vendas, margem e objetivos. |
| [crm](#crm) | 25 | a pedido | Marcações CRM, categorias, tipos de tarefa, oportunidades e plano de atividades. |
| [oficina](#oficina) | 125 | a pedido | Ordens de serviço, viaturas, marcações de oficina, mecânicos, intervenções e relatórios de oficina. |
| [rh](#rh) | 13 | a pedido | Férias, ausências e horários de trabalho de colaboradores. |
| [contabilidade](#contabilidade) | 4 | a pedido | Centros de custo. |
| [anexos](#anexos) | 6 | a pedido | Anexos e categorias de anexos. |
| [dms](#dms) | 59 | a pedido | Gestão documental: ficheiros PDF, pastas, aprovações, indexação e regras de arquivo. |
| [utils](#utils) | 24 | a pedido | Dados da empresa, licença, parâmetros de cada módulo, email/SMS, dashboard, permissões, perfil do utilizador e agente externo. |
| [drive360](#drive360) | 1 | a pedido | Definições Drive360. |
| [tabelas](#tabelas) | 11 | sim | Tabelas de apoio (países, IVA, pagamentos, séries, motivos, estados...). |
| [ecoauto](#ecoauto) | 15 | a pedido | EcoAuto: processos de abate e desmantelamento de viaturas, peças e checklists. |
| [ecovalor](#ecovalor) | 6 | a pedido | Ecovalor: artigos, clientes, documentos, entradas, saídas e métricas. |
| [tickets](#tickets) | 10 | a pedido | Tickets de suporte: listar, ler, criar, responder, notas e reencaminhar. |
| [wmso](#wmso) | 11 | a pedido | WMSO: artigos, clientes, fornecedores, stocks e documentos do armazém. |
| [franchise](#franchise) | 6 | a pedido | Franchise: documentos, pagamentos e comandos das lojas franchisadas. |
| [hotelaria](#hotelaria) | 5 | a pedido | Hotelaria: estado de quartos, camas, serviços, condições e plano mensal. |
| [rwm](#rwm) | 4 | a pedido | RWM: processos. |
| [social](#social) | 3 | a pedido | Área social: relatórios de ocorrências e medicação. |
| [gestão de grupos](#gestão-de-grupos) | 2 | sim | Ver e ativar grupos de tools. |

## clientes

Clientes: pesquisa, ficha, moradas, contactos, saldo, dívidas, preços e histórico.

| Tool | Tipo | O que faz |
|---|---|---|
| `atualizar_campos_extra_cliente` | escrita | Preenche ou altera campos extra (personalizados) de um cliente (`PATCH /entities/customers/{id}/extra-fields`). |
| `atualizar_cliente` | escrita | Altera parcialmente a ficha de um cliente existente (`PATCH /entities/customers/{id}`). |
| `atualizar_contacto_cliente` | escrita | Altera um contacto de um cliente (`POST /entities/customers/{id}/contacts/update`). |
| `atualizar_contacto_principal_cliente` | escrita | Torna um contacto o principal do seu tipo no cliente (`POST /entities/customers/{id}/contacts/set-main`); o anterior deixa de o ser. |
| `atualizar_morada_cliente` | escrita | Altera parcialmente uma morada adicional de um cliente (`PATCH /entities/customers/{id}/addresses/{id_morada}`). |
| `criar_cliente` | escrita | Cria um cliente novo (`POST /entities/customers`). |
| `criar_contacto_cliente` | escrita | Acrescenta um contacto (telefone, email, site ou rede social) a um cliente (`POST /entities/customers/{id}/contacts`). |
| `criar_morada_cliente` | escrita | Adiciona uma morada adicional (ex. |
| `listar_areas_negocio_cliente` | leitura | Lista as áreas de negócio associadas a um cliente (`GET /entities/customers/{id}/business-areas`). |
| `listar_campos_extra_cliente` | leitura | Lista os campos extra (personalizados) definidos para clientes, com o valor de cada um neste cliente (`GET /entities/customers/{id}/extra-fields`). |
| `listar_campos_obrigatorios_cliente` | leitura | Campos que a criação de um cliente exige nesta empresa (`GET /entities/customers/required-fields`): nome e país mais os ativados na configuração de campos obrigatórios de clientes, com os nomes da API. |
| `listar_clientes` | leitura | Lista clientes com filtros por campo e operador — pesquisa parcial ("contém", "começa por"), intervalos de datas, listas de IDs —, por nome (`GET /entities/customers`). |
| `listar_contactos_cliente` | leitura | Lista os contactos (telefones, emails, sites, redes sociais) de um cliente, com o principal de cada tipo e os usos (faturação, comercial, técnico, WhatsApp, envio de documentos) (`GET /entities/customers/{id}/contacts`). |
| `listar_dividas_cliente` | leitura | Lista os documentos por pagar de um cliente, com valor em falta e dias de atraso (`GET /entities/customers/{id}/debits`). |
| `listar_historico_documentos_cliente` | leitura | Lista os movimentos de conta corrente de um cliente, documento a documento (faturas, recibos, notas de crédito...), do mais recente para o mais antigo, com débito, crédito e saldo acumulado (`GET /entities/customers/{id}/movements`). |
| `listar_moradas_cliente` | leitura | Lista as moradas adicionais de um cliente (ex. |
| `listar_tabela_precos_cliente` | leitura | Lista as regras de preço especiais configuradas para um cliente (preços ou descontos por artigo, família, marca ou condição de pagamento) (`GET /entities/customers/{id}/prices`). |
| `obter_cliente` | leitura | Devolve a ficha de um cliente pelo ID interno, com a morada principal (`GET /entities/customers/{id}`). |
| `obter_morada_cliente` | leitura | Devolve uma morada adicional de um cliente (`GET /entities/customers/{id}/addresses/{id_morada}`). |
| `obter_saldo_cliente` | leitura | Saldo total de conta corrente de um cliente (`GET /entities/customers/{id}/balance`): positivo = o cliente deve à empresa; negativo = saldo a favor do cliente (ex. |
| `obter_vendas_mensais_cliente` | leitura | Devolve o total vendido a um cliente em cada mês de um ano, pronto para gráfico (`GET /entities/customers/{id}/graphs/sales_per_month`). |
| `procurar_clientes` | leitura | Pesquisa clientes por nome, NIF, email, telefone ou ID e devolve o `id` interno a usar nas restantes tools de cliente (`GET /entities/customers/search`). |
| `relatorio_artigos_mais_comprados_cliente` | leitura | Artigos mais comprados por um cliente num período, do maior para o menor, com o valor do gráfico da ficha do cliente (`GET /entities/customers/{id}/graphs/best_sellers`). |

## entidades

Fornecedores, colaboradores, prospects, comerciais e contactos.

| Tool | Tipo | O que faz |
|---|---|---|
| `associar_contacto` | escrita | Associa um contacto (pessoa de contacto) a uma entidade, ex. |
| `atualizar_colaborador` | escrita | Atualiza parcialmente um colaborador (funcionário) (`PATCH /entities/employees/{id}`): só os campos enviados mudam. |
| `atualizar_comercial` | escrita | Atualiza parcialmente um comercial (vendedor/agente) (`PATCH /entities/sellers/{id}`): só os campos enviados mudam. |
| `atualizar_contacto` | escrita | Atualiza parcialmente um contacto (pessoa de contacto) (`PATCH /entities/contacts/{id}`): só os campos enviados mudam. |
| `atualizar_fornecedor` | escrita | Atualiza parcialmente um fornecedor: só envia os campos indicados (`PATCH /entities/suppliers/{id}`). |
| `atualizar_grupo_permissoes` | escrita | Muda o nome ou as permissões de um grupo (`PATCH /tables/privileges/{id}`). |
| `atualizar_morada_fornecedor` | escrita | Atualiza parcialmente uma morada adicional de um fornecedor (`PATCH /entities/suppliers/{id}/addresses/{id_morada}`). |
| `atualizar_morada_prospect` | escrita | Atualiza parcialmente uma morada adicional de um prospect (`PATCH /entities/prospects/{id}/addresses/{id_morada}`): só os campos enviados mudam. |
| `atualizar_prospect` | escrita | Atualiza parcialmente um prospect (lead) (`PATCH /entities/prospects/{id}`): só os campos enviados mudam. |
| `criar_colaborador` | escrita | Cria um colaborador — funcionário da empresa, que pode ser mecânico e/ou utilizador do Officegest (`POST /entities/employees`). |
| `criar_comercial` | escrita | Cria um comercial — vendedor/agente comercial (`POST /entities/sellers`). |
| `criar_contacto` | escrita | Cria um contacto — pessoa de contacto genérica (`POST /entities/contacts`); só o nome é obrigatório. |
| `criar_fornecedor` | escrita | Cria um fornecedor (`POST /entities/suppliers`). |
| `criar_grupo_permissoes` | escrita | Cria um grupo de permissões (`POST /tables/privileges`), para depois o dar a colaboradores com `atualizar_colaborador`. |
| `criar_morada_fornecedor` | escrita | Adiciona uma morada adicional a um fornecedor (`POST /entities/suppliers/{id}/addresses`). |
| `criar_morada_prospect` | escrita | Adiciona uma morada adicional a um prospect (`POST /entities/prospects/{id}/addresses`), com os mesmos campos de `criar_morada_cliente`. |
| `criar_prospect` | escrita | Cria um prospect — potencial cliente (lead) (`POST /entities/prospects`). |
| `eliminar_comercial` | **eliminação/anulação** | Elimina PERMANENTEMENTE um comercial (vendedor/agente) (`DELETE /entities/sellers/{id}`); é irreversível. |
| `eliminar_fornecedor` | **eliminação/anulação** | **ELIMINA PERMANENTEMENTE** um fornecedor (`DELETE /entities/suppliers/{id}`). |
| `eliminar_prospect` | **eliminação/anulação** | Elimina PERMANENTEMENTE um prospect (lead) (`DELETE /entities/prospects/{id}`); é irreversível. |
| `listar_campos_extra_colaborador` | leitura | Lista os campos extra (personalizados) definidos para colaboradores, com o valor preenchido neste colaborador (`GET /entities/employees/{id}/extra-fields`). |
| `listar_campos_extra_comercial` | leitura | Lista os campos extra (personalizados) definidos para comerciais, com o valor preenchido neste comercial (`GET /entities/sellers/{id}/extra-fields`). |
| `listar_campos_extra_contacto` | leitura | Lista os campos extra (personalizados) definidos para contactos, com o valor preenchido neste contacto (`GET /entities/contacts/{id}/extra-fields`). |
| `listar_campos_extra_fornecedor` | leitura | Campos extra (personalizados) configurados para fornecedores, com o valor de cada um para este fornecedor (`GET /entities/suppliers/{id}/extra-fields`). |
| `listar_campos_extra_prospect` | leitura | Lista os campos extra (personalizados) definidos para prospects, com o valor preenchido neste prospect (`GET /entities/prospects/{id}/extra-fields`). |
| `listar_contactos_colaborador` | leitura | Lista os meios de contacto (telefones, emails) do próprio colaborador (`GET /entities/employees/{id}/contacts`). |
| `listar_contactos_comercial` | leitura | Lista os meios de contacto (telefones, emails) registados na ficha de um comercial (`GET /entities/sellers/{id}/contacts`). |
| `listar_contactos_fornecedor` | leitura | Contactos associados a um fornecedor (`GET /entities/suppliers/{id}/contacts`). |
| `listar_contactos_prospect` | leitura | Lista os meios de contacto (telefones, emails) registados na ficha de um prospect (`GET /entities/prospects/{id}/contacts`). |
| `listar_contactos_relacionados` | leitura | Lista outros contactos relacionados com este contacto (`GET /entities/contacts/{id}/contacts`). |
| `listar_entidades_contacto` | leitura | Lista as entidades (clientes, fornecedores, etc.) a que um contacto está associado (`GET /entities/contacts/{id}/entities`); o mesmo conteúdo do campo "entities" de `obter_contacto`. |
| `listar_moradas_fornecedor` | leitura | Moradas adicionais de um fornecedor (ex. |
| `listar_moradas_prospect` | leitura | Lista as moradas adicionais de um prospect (lead), além da morada principal da ficha (`GET /entities/prospects/{id}/addresses`). |
| `listar_zonas_comercial` | leitura | Lista as zonas geográficas atribuídas a um comercial (`GET /entities/sellers/{id}/zones`). |
| `obter_colaborador` | leitura | Obtém a ficha de um colaborador (funcionário) pelo ID interno (`GET /entities/employees/{id}`). |
| `obter_comercial` | leitura | Obtém a ficha de um comercial (vendedor/agente) pelo ID interno (`GET /entities/sellers/{id}`). |
| `obter_contacto` | leitura | Obtém a ficha de um contacto (pessoa de contacto) pelo ID interno, incluindo as entidades a que está associado (`GET /entities/contacts/{id}`). |
| `obter_fornecedor` | leitura | Detalhes de um fornecedor pelo ID interno (`GET /entities/suppliers/{id}`). |
| `obter_grupo_permissoes` | leitura | Obtém um grupo de permissões e os códigos do que os colaboradores dele podem fazer (`GET /tables/privileges/{id}`). |
| `obter_morada_fornecedor` | leitura | Detalhes de uma morada adicional de um fornecedor (`GET /entities/suppliers/{id}/addresses/{id_morada}`). |
| `obter_morada_prospect` | leitura | Obtém uma morada adicional de um prospect (`GET /entities/prospects/{id}/addresses/{id_morada}`). |
| `obter_prospect` | leitura | Obtém a ficha de um prospect (lead) pelo ID interno (`GET /entities/prospects/{id}`). |
| `procurar_colaboradores` | leitura | Pesquisa colaboradores — funcionários da empresa, incluindo mecânicos e utilizadores do Officegest (`GET /entities/employees`). |
| `procurar_comerciais` | leitura | Pesquisa comerciais — vendedores/agentes comerciais a quem se atribuem vendas e zonas (`GET /entities/sellers`). |
| `procurar_contactos` | leitura | Pesquisa contactos — pessoas de contacto genéricas (agenda), que podem existir soltas ou associadas a clientes, fornecedores, prospects, etc. |
| `procurar_fornecedores` | leitura | Pesquisa fornecedores por nome, NIF, estado ou outros campos, com paginação (`GET /entities/suppliers`). |
| `procurar_prospects` | leitura | Pesquisa prospects — potenciais clientes (leads) ainda sem ficha de cliente (`GET /entities/prospects`). |

## stock

Artigos, famílias, marcas, unidades, stock por armazém, preços e movimentos.

| Tool | Tipo | O que faz |
|---|---|---|
| `adicionar_codigos_barras_artigo` | escrita | Acrescenta códigos de barras secundários a um artigo (`POST /stocks/articles/{id}/barcodes`), com a mesma verificação da ficha do artigo: um código já usado por outro artigo (como referência, código principal ou secundário) é recusado. |
| `adicionar_componente_kit` | escrita | Acrescenta um componente a um kit de venda (`POST /stocks/articles/{id}/kits`), na linha livre seguinte. |
| `adicionar_linhas_contagem_stock` | escrita | Regista quantidades contadas numa contagem de inventário aberta (`POST /stocks/recounts/{id}/lines`). |
| `associar_grupo_campos_extra_artigo` | escrita | Liga um grupo de campos extra a um artigo e cria os campos desse grupo vazios (`POST /stocks/articles/{id}/extra-fields`). |
| `atualizar_artigo` | escrita | Altera campos de um artigo existente e devolve a ficha completa atualizada (`PATCH /stocks/articles/{id}`; a tool faz um GET a seguir, porque o PATCH não devolve corpo). |
| `atualizar_campos_extra_artigo` | escrita | Preenche ou altera campos extra (personalizados) de um artigo (`PATCH /stocks/articles/{id}/extra-fields`). |
| `atualizar_familia` | escrita | Altera o nome ou as percentagens de uma família de artigos existente (`PATCH /stocks/families/{id}`). |
| `atualizar_fornecedor_artigo` | escrita | Altera a associação de um fornecedor a um artigo (`PATCH /stocks/articles/{id}/suppliers/{fornecedor}`): só muda o que enviares; um desconto não enviado mantém-se (envia 0 para o limpar). |
| `atualizar_foto_artigo` | escrita | Carrega ou substitui a foto de um artigo (`POST /stocks/articles/{id}/photo`). |
| `atualizar_marca_artigo` | escrita | Altera uma marca de artigo existente (`PATCH /stocks/brands/{id}`). |
| `atualizar_modelo_etiqueta` | escrita | Altera um modelo de etiqueta existente (`PATCH /stocks/label-templates/{id}`). |
| `atualizar_stock_armazem_artigo` | escrita | Altera os parâmetros de stock de um artigo num armazém: mínimo, máximo, quantidade de reposição e localização (`PATCH /stocks/articles/{id}/warehouses/{armazem}`). |
| `atualizar_subfamilia` | escrita | Altera uma subfamília existente (`PATCH /stocks/families/{id}/subfamilies/{sub}`). |
| `atualizar_subsubfamilia` | escrita | Altera uma sub-subfamília existente (`PATCH /stocks/families/{id}/subfamilies/{sub}/subsubfamilies/{subsub}`). |
| `atualizar_unidade_medida` | escrita | Altera o nome de uma unidade de medida existente (`PATCH /stocks/measurement-units/{id}`). |
| `atualizar_varios_artigos` | escrita | Altera vários artigos num só pedido (`POST /stocks/articles/bulk/update`), com o resultado de cada um. |
| `consultar_precos_cliente` | leitura | Preço final que um cliente paga por um ou mais artigos, já com as tabelas de preço e descontos atribuídos a esse cliente (`GET /stocks/pricesbycustomer/{cliente}`). |
| `consultar_stock` | leitura | Quantidade em stock de UM artigo, total e por armazém (só IDs de armazém, sem nomes), com quantidades encomendadas (`GET /stocks/quantities/search`). |
| `criar_artigo` | escrita | Cria um artigo novo (`POST /stocks/articles`). |
| `criar_campanha_preco` | escrita | Cria OU substitui uma regra de preço (campanha) de um artigo (`POST /stocks/prices-table`). |
| `criar_complementar_artigo` | escrita | Associa um artigo como complementar (venda adicional sugerida) de outro artigo (`POST /stocks/articles/{id}/complementaries`). |
| `criar_desmontagem_kit` | escrita | Desmonta unidades de um kit nos seus componentes (`POST /stocks/articles/{id}/kits/decompose`): uma saída de stock do kit e uma entrada por armazém de componente, numa só transação. |
| `criar_familia` | escrita | Cria uma família de artigos, o 1.º nível da hierarquia (`POST /stocks/families`). |
| `criar_fornecedor_artigo` | escrita | Associa um fornecedor a um artigo (`POST /stocks/articles/{id}/suppliers`), como no separador Fornecedores da ficha do artigo. |
| `criar_lote_artigo` | escrita | Regista um lote novo num artigo (`POST /stocks/articles/{id}/lots`). |
| `criar_marca_artigo` | escrita | Cria uma marca de artigos (`POST /stocks/brands`); só o nome é obrigatório. |
| `criar_modelo_etiqueta` | escrita | Cria um modelo de etiqueta para impressão de códigos de barras (`POST /stocks/label-templates`). |
| `criar_montagem_kit` | escrita | Monta unidades de um kit a partir dos componentes em stock (`POST /stocks/articles/{id}/kits/compose`): uma saída de stock por armazém de componente e uma entrada do kit, valorizado pelo custo médio dos componentes, tudo numa só transação. |
| `criar_movimento_stock` | escrita | Regista um movimento de stock — entrada, saída ou transferência entre armazéns (`POST /stocks/movements`). |
| `criar_subfamilia` | escrita | Cria uma subfamília dentro de uma família existente, o 2.º nível da hierarquia (`POST /stocks/families/{id}/subfamilies`). |
| `criar_subsubfamilia` | escrita | Cria uma sub-subfamília dentro de uma subfamília existente, o 3.º nível da hierarquia (`POST /stocks/families/{id}/subfamilies/{sub}/subsubfamilies`). |
| `criar_unidade_medida` | escrita | Cria uma unidade de medida (`POST /stocks/measurement-units`). |
| `criar_varios_artigos` | escrita | Cria vários artigos num só pedido (`POST /stocks/articles/bulk/create`), com o resultado de cada um (criado ou erro). |
| `eliminar_artigo` | **eliminação/anulação** | ELIMINA PERMANENTEMENTE um artigo (`DELETE /stocks/articles/{id}`). |
| `eliminar_codigo_barras_artigo` | **eliminação/anulação** | Retira um código de barras secundário de um artigo (`DELETE /stocks/articles/{id}/barcodes`). |
| `eliminar_fornecedor_artigo` | **eliminação/anulação** | Retira a associação de um fornecedor a um artigo (`DELETE /stocks/articles/{id}/suppliers/{fornecedor}`). |
| `eliminar_marca_artigo` | **eliminação/anulação** | ELIMINA PERMANENTEMENTE uma marca de artigo (`DELETE /stocks/brands/{id}`). |
| `eliminar_modelo_etiqueta` | **eliminação/anulação** | ELIMINA PERMANENTEMENTE um modelo de etiqueta (`DELETE /stocks/label-templates/{id}`). |
| `eliminar_unidade_medida` | **eliminação/anulação** | ELIMINA PERMANENTEMENTE uma unidade de medida (`DELETE /stocks/measurement-units/{id}`). |
| `gerar_codigo_barras_artigo` | escrita | Gera um código de barras principal novo e único para um artigo e, com `aplicar=True`, grava-o na ficha (`PATCH /stocks/articles/{id}/generate-barcode`). |
| `gerar_codigo_barras_extra_artigo` | escrita | Gera um código de barras EXTRA (secundário) novo e único para um artigo, sem o gravar (`PATCH /stocks/articles/{id}/generate-extra-barcode`). |
| `listar_armazens` | leitura | Lista os armazéns ou, com `id_armazem`, as localizações (prateleiras/zonas) dentro de um armazém (`GET /tables/warehouses`). |
| `listar_artigos` | leitura | Lista o catálogo de artigos com filtros por preço de venda, stock, marca, família, tipo, estado ou data de alteração (`GET /stocks/articles`). |
| `listar_artigos_kit` | leitura | Pesquisa no catálogo os artigos que SÃO kits (artigo "pai" de um kit de venda) (`GET /stocks/articles/kits`). |
| `listar_campanhas_preco_artigo` | leitura | Lista as campanhas/regras de preço especiais de um artigo: preços fixos ou descontos sobre o preço base, gerais ou por classificação de cliente e condição de pagamento (`GET /stocks/articles/{id}/prices-table`). |
| `listar_campos_extra_artigo` | leitura | Grupos de campos extra de um artigo e o valor de cada campo (`GET /stocks/articles/{id}/extra-fields`). |
| `listar_codigos_barras_artigo` | leitura | Códigos de barras de um artigo (`GET /stocks/articles/{id}/barcodes`): primeiro o principal ("is_main" true, se o artigo tiver), depois os secundários por ordem. |
| `listar_complementares_artigo` | leitura | Lista os artigos complementares de um artigo, sugeridos como venda adicional (`GET /stocks/articles/{id}/complementaries`). |
| `listar_composicao_artigo` | leitura | Lista os conjuntos (sets) em que um artigo entra como componente (`GET /stocks/articles/{id}/sets`). |
| `listar_contagens_stock` | leitura | Lista as contagens de inventário (contagens físicas de stock num armazém) e o seu estado, com filtro por armazém, estado, datas e âmbito (`GET /stocks/recounts`). |
| `listar_equivalentes_artigo` | leitura | Lista os artigos equivalentes/substitutos de um artigo (`GET /stocks/articles/{id}/equivalents`). |
| `listar_familias` | leitura | Lista as famílias de artigos, o 1.º nível da hierarquia família > subfamília > sub-subfamília (`GET /stocks/families`). |
| `listar_fornecedores_artigo` | leitura | Lista os fornecedores associados a um artigo, com a referência do artigo em cada fornecedor e o preço de compra (`GET /stocks/articles/{id}/suppliers`). |
| `listar_kits_artigo` | leitura | Lista os componentes de um kit de venda (`GET /stocks/articles/{id}/kits`): que artigos o formam e em que quantidade. |
| `listar_lotes_artigo` | leitura | Lista os lotes de um artigo (`GET /stocks/articles/{id}/lots`); só se aplica a artigos com `use_lots: true` (ver `obter_artigo`). |
| `listar_marcas_artigo` | leitura | Lista as marcas de artigos (`GET /stocks/brands`). |
| `listar_modelos_etiqueta` | leitura | Lista os modelos de etiqueta para impressão de códigos de barras de artigos (`GET /stocks/label-templates`). |
| `listar_movimentos_stock` | leitura | Lista os cabeçalhos dos movimentos de stock (entradas, saídas, transferências), com filtro por tipo, armazém e datas (`GET /stocks/movements`). |
| `listar_notas_artigo` | leitura | Lista as notas internas de um artigo (`GET /stocks/articles/{id}/notes`). |
| `listar_numeros_serie_artigo` | leitura | Lista os números de série de um artigo (`GET /stocks/articles/{id}/serial-numbers`); só se aplica a artigos com `use_serial_numbers: true` (ver `obter_artigo`). |
| `listar_prefixos_codigo_barras` | leitura | Lista os prefixos de código de barras configurados, usados para gerar códigos internos por categoria/série de artigos (`GET /stocks/barcode-prefixes`). |
| `listar_quantidades_stock` | leitura | Stock atual por par artigo/armazém, filtrável e paginado, com quantidades encomendadas (`GET /stocks/quantities`). |
| `listar_stock_armazens_artigo` | leitura | Recomendada para "qual o stock do artigo em cada armazém?". |
| `listar_stock_detalhado_armazens_artigo` | leitura | Stock de um artigo em cada armazém com quantidade disponível, reservada e outras métricas de stock (`GET /stocks/articles/{id}/warehouses-stock`). |
| `listar_subfamilias` | leitura | Lista as subfamílias de uma família, o 2.º nível da hierarquia (`GET /stocks/families/{id}/subfamilies`). |
| `listar_subsubfamilias` | leitura | Lista as sub-subfamílias de uma subfamília, o 3.º e último nível da hierarquia (`GET /stocks/families/{id}/subfamilies/{sub}/subsubfamilies`). |
| `listar_tabela_precos` | leitura | Lista as regras da tabela de preços e descontos de TODOS os artigos, com filtro por artigos, classificações de cliente ou datas (`GET /stocks/articles/prices-table`; com `detalhada=False`, `GET /stocks/prices-table`). |
| `listar_tipos_movimento_stock` | leitura | Tabela de tipos de movimento de stock: traduz o código de `movement_type` de `listar_movimentos_stock`/`obter_movimento_stock` (`GET /stocks/movements-types`). |
| `listar_unidades_medida` | leitura | Lista as unidades de medida (`GET /stocks/measurement-units`). |
| `obter_artigo` | leitura | Ficha completa de um artigo pela referência: preços, stock total, unidade de medida e IVA (`GET /stocks/articles/{id}`). |
| `obter_artigos_tecdoc` | leitura | Nome, marca, códigos de barras e imagem de artigos do catálogo TecDoc pelos IDs TecDoc (`GET /stocks/tecdoc/articles`). |
| `obter_configuracao_precos_artigo` | leitura | Regra da tabela de preços que vale para um artigo, por omissão a geral e, com classificação, condição de pagamento ou data, a desse contexto (`GET /stocks/articles/{id}/prices-config`); null se nenhuma se aplicar. |
| `obter_contagem_stock` | leitura | Detalhe de uma contagem de inventário, com as linhas registadas e o armazém preenchido (`GET /stocks/recounts/{id}`). |
| `obter_familia` | leitura | Detalhe de uma família de artigos pelo código (`GET /stocks/families/{id}`). |
| `obter_foto_artigo` | leitura | Foto de um artigo: link direto, tipo e tamanho (`GET /stocks/articles/{id}/image`). |
| `obter_marca_artigo` | leitura | Detalhe de uma marca de artigo (`GET /stocks/brands/{id}`). |
| `obter_modelo_etiqueta` | leitura | Detalhe completo de um modelo de etiqueta (`GET /stocks/label-templates/{id}`), com mais campos que `listar_modelos_etiqueta`. |
| `obter_movimento_stock` | leitura | Detalhe de um movimento de stock com todas as linhas de artigo (`GET /stocks/movements/{id}`). |
| `obter_regra_preco_artigo` | leitura | Regra de preço que se aplica a um artigo num contexto — classificação do cliente, condição de pagamento e data (`POST /stocks/prices-table-for-article`, só leitura): preço e até 5 descontos. |
| `obter_subfamilia` | leitura | Detalhe de uma subfamília, identificada pelo par família + subfamília (`GET /stocks/families/{id}/subfamilies/{sub}`). |
| `obter_subsubfamilia` | leitura | Detalhe de uma sub-subfamília, identificada pelos três códigos (`GET /stocks/families/{id}/subfamilies/{sub}/subsubfamilies/{subsub}`). |
| `obter_unidade_medida` | leitura | Detalhe de uma unidade de medida pelo código (`GET /stocks/measurement-units/{id}`). |
| `procurar_artigos` | leitura | Pesquisa artigos por texto parcial (na referência, descrição ou código de barras), referência exata, descrição exata, código de barras, família ou estado e devolve campos resumidos (`GET /stocks/articles/search`). |
| `procurar_equivalentes_tecdoc` | leitura | Artigos que o catálogo TecDoc considera equivalentes a uma referência, com o código do artigo no Officegest quando já existe (`GET /stocks/tecdoc/equivalents`). |
| `remover_componente_kit` | **eliminação/anulação** | Remove uma linha de componente de um kit de venda (`DELETE /stocks/articles/{id}/kits/{linha}`). |
| `remover_grupo_campos_extra_artigo` | **eliminação/anulação** | Desassocia um grupo de campos extra de um artigo e APAGA os valores desses campos nesse artigo (`DELETE /stocks/articles/{id}/extra-fields/{grupo}`). |

## compras

Documentos e rascunhos de compra, anulações, correspondência de tipos; relatórios de compras e do que devemos.

| Tool | Tipo | O que faz |
|---|---|---|
| `anular_documento_compra` | **eliminação/anulação** | Anula um documento de compra (fatura de fornecedor, guia, nota de crédito...) (`PATCH /purchases/documents/{tipo}/{numero}/cancel`): fica com "state" "ANU" e o motivo; nada é apagado. |
| `anular_recibo_compra` | **eliminação/anulação** | Anula um recibo de fornecedor (ex. |
| `atualizar_correspondencia_tipo_compra` | escrita | Altera uma correspondência de tipo de documento de compra (`PATCH /tables/purchase-document-type-mappings/{id}`); só muda o que enviares. |
| `concluir_linhas_encomenda_fornecedor` | escrita | Dá linhas de uma encomenda a fornecedor como totalmente entregues, como a caixa de fechar linha na grelha do documento (`POST /purchases/documents/{tipo}/{numero}/close-lines`). |
| `criar_correspondencia_tipo_compra` | escrita | Cria uma correspondência entre o tipo de documento do fornecedor e o tipo de compra em que é lançado (`POST /tables/purchase-document-type-mappings`). |
| `criar_documento_compra` | escrita | Cria um documento de compra definitivo — fatura de fornecedor, nota de crédito, etc. |
| `criar_documento_compra_simplificado` | escrita | Cria um rascunho ou um documento de compra final só com os campos mínimos (`POST /purchases/drafts-lite`): fornecedor, artigos, quantidades e, se quiseres, preços; ex. |
| `criar_rascunho_compra` | escrita | Cria um rascunho (não definitivo) de documento de compra (`POST /purchases/drafts/{tipo}`). |
| `eliminar_correspondencia_tipo_compra` | **eliminação/anulação** | Elimina uma correspondência de tipo de documento de compra (`DELETE /tables/purchase-document-type-mappings/{id}`). |
| `ler_fatura_fornecedor` | escrita | Lê uma fatura de fornecedor em PDF com o OCR do Officegest (módulo DMS) e devolve os dados já cruzados com o ERP (`POST /dms/ocr` e `GET /dms/ocr/{id}`): fornecedor (e se já existe), número e datas da fatura, se já foi importada e as linhas (artigo, quantidade, preço, IVA). |
| `listar_correspondencias_tipo_compra` | leitura | Correspondências entre o tipo de documento do fornecedor (o que vem no e-Fatura ou no documento recebido, ex. |
| `listar_linhas_pendentes_compra` | leitura | Linhas de documentos de compra já criados, de um fornecedor, armazém e tipo, com quantidade ainda por entregar/processar (`quantity_to_deliver` > 0) (`POST /purchases/documents/{tipo}/pending-lines`). |
| `listar_tipos_documento_compra` | leitura | Lista os tipos de documento de compra aceites e os seus códigos (`POST /purchases/drafts` com corpo vazio; só devolve a lista). |
| `listar_tipos_documento_compra_simplificado` | leitura | Lista os tipos de documento que o utilizador pode criar com `criar_documento_compra_simplificado` (`GET /purchases/drafts-lite/allowed-types`): depende da configuração da empresa e das permissões dele. |
| `obter_correspondencia_tipo_compra` | leitura | Uma correspondência de tipo de documento de compra pelo "id" (`GET /tables/purchase-document-type-mappings/{id}`). |
| `obter_leitura_fatura_fornecedor` | leitura | Resultado de uma leitura OCR de fatura de fornecedor já iniciada com `ler_fatura_fornecedor` (`GET /dms/ocr/{id}`). |
| `relatorio_artigos_compra_por_grupo` | leitura | Quantidade, valor sem IVA, IVA e total das compras de um período por grupo: loja, série, estado, família, fornecedor, marca, oportunidade, setor de atividade, artigo ou centro de custo (`GET /purchases/reports/articles-by-document/groups`), do maior para o menor, com os totais de todos os grupos em "totais". |
| `relatorio_artigos_por_documento_compra` | leitura | Linhas de artigo dos documentos de compra de um período — artigo, quantidade, preço unitário, totais e família, uma entrada por linha de documento, paginada (`GET /purchases/reports/articles-by-document`). |
| `relatorio_compras_por_serie` | leitura | Compras líquidas (notas de crédito subtraídas) por série de faturação, mês a mês, numa janela de datas à escolha (`GET /purchases/reports/purchases-by-billing-series`). |
| `relatorio_documentos_compra` | leitura | Lista os documentos de compra de um período, paginada (`GET /purchases/reports/documents`): a forma de consultar documentos de compra já criados, para o controlo mensal ou a comparação com as faturas comunicadas à AT. |
| `relatorio_documentos_compra_por_grupo` | leitura | Totais dos documentos de compra num período, agrupados por fornecedor, colaborador, tipo de documento, série ou classificação de fornecedor: valor sem IVA, IVA e total de cada grupo (`GET /purchases/reports/documents/groups`). |
| `relatorio_faturas_fornecedores_por_liquidar` | leitura | Faturas de fornecedores ainda não totalmente pagas, uma linha por fatura, com valor pendente e vencimento (`GET /purchases/reports/supplier-invoices-due`) — para "que faturas temos de pagar e quando". |
| `relatorio_maiores_credores` | leitura | Fornecedores a quem devemos dinheiro, com o saldo em dívida agregado por fornecedor (`GET /purchases/reports/top-creditors`) — a tool para "o que devemos e a quem?". |
| `resumo_compras` | leitura | Compras do mês corrente, do mês anterior, média mensal do ano e total do ano, numa só chamada (`GET /purchases/reports/purchases-summary`) — a tool para "quanto comprámos este mês/ano?". |

## vendas

Documentos de venda, recibos, rascunhos, anulações e relatórios de vendas, margem e objetivos.

| Tool | Tipo | O que faz |
|---|---|---|
| `adicionar_registo_acao_documento` | escrita | Acrescenta uma entrada ao registo de ações (log) de um documento de venda (`POST /sales/action-log`), ex. |
| `anular_documento_venda` | **eliminação/anulação** | Anula um documento de venda inteiro (`PATCH /sales/documents/{tipo}/{numero}/cancel`): fica com "state" "ANU" e "is_canceled" true, mas o registo mantém-se (trilho de auditoria). |
| `anular_recibo` | **eliminação/anulação** | Anula um recibo e reverte o pagamento que registou (`PATCH /sales/receipts/{tipo}/{numero}/cancel`): o recibo fica com "state" "ANU" e "canceled" true, e os documentos que pagou voltam a `listar_pagamentos_pendentes` com "amount_paid" 0. |
| `atualizar_documento_venda` | escrita | Marca um documento de venda como integrado, ou não, num sistema externo (ex. |
| `atualizar_estado_documento_venda` | escrita | Muda o estado de um documento de venda, ex. |
| `clonar_documento_venda` | escrita | Emite um documento de venda NOVO e independente com as linhas (e descontos) de um existente, opcionalmente noutra série, tipo ou cliente (`POST /sales/documents/{tipo}`) — ex. |
| `criar_documento_venda` | escrita | Emite um documento de venda final — fatura, orçamento, encomenda, guia, etc. |
| `criar_documento_venda_simplificado` | escrita | Cria um rascunho ou um documento de venda final só com os campos mínimos (`POST /sales/drafts-lite`): cliente, artigos, quantidades e, se quiseres, preços. |
| `criar_nota_credito` | escrita | Emite uma Nota de Crédito sobre um documento de venda existente, no todo ou em parte (`POST /sales/documents/{tipo_nota_credito}`): lê o original e constrói por ti as referências `number_ori`/ `type_ori`/`line_ori` de cada linha. |
| `criar_rascunho_venda` | escrita | Cria um rascunho de documento de venda (`POST /sales/drafts/{tipo}`) — sem efeito fiscal nem número de série oficial, e eliminável com `eliminar_rascunho_venda`. |
| `criar_recibo` | escrita | Regista o pagamento de um ou mais documentos de venda emitindo um recibo (`POST /sales/receipts/{tipo}`). |
| `eliminar_rascunho_venda` | **eliminação/anulação** | ELIMINA PERMANENTEMENTE um rascunho de venda (`DELETE /sales/drafts/{tipo}/{numero}`). |
| `enviar_documento_transporte_at` | escrita | Comunica um documento de transporte (guia) à Autoridade Tributária (`POST /sales/documents/{tipo}/{numero}/at-stock-movement`); a API valida antes se o documento pode ser comunicado. |
| `listar_documentos_venda` | leitura | Lista documentos de venda de UM tipo, com filtro por cliente, estado, número legível, série, datas, vencimento, data de alteração, matrícula ou referência (`GET /sales/documents/{tipo}`). |
| `listar_lancamentos_diretos` | leitura | Lista os lançamentos diretos de conta corrente de clientes, documentos "DCC" ou "DCF" (`GET /sales/direct-entry/{tipo}`), com total, valor pago e valor pendente. |
| `listar_linhas_validacao_documento` | leitura | Lista as linhas de um documento de venda com a quantidade faturada, já validada e pendente de picking/expedição (`GET /sales/document-validations/{numero}/lines`). |
| `listar_pagamentos_pendentes` | leitura | Lista os documentos de venda por liquidar (faturas, notas de crédito/débito) com o saldo pendente somado por moeda (`GET /sales/pending-payment`). |
| `listar_proximos_estados_documento_venda` | leitura | NÃO devolve o estado atual: lista as transições de estado possíveis a partir do estado em que o documento está (`GET /sales/documents/{tipo}/{numero}/status`) — ex. |
| `listar_rascunhos_venda` | leitura | Lista rascunhos de venda de um tipo, com filtro por cliente, datas ou matrícula (`GET /sales/drafts/{tipo}`). |
| `listar_recibos` | leitura | Lista recibos de um tipo, com filtro por cliente, estado ou datas (`GET /sales/receipts/{tipo}`). |
| `listar_registo_acoes_documento` | leitura | Lista o registo de ações (log) de um documento de venda: quem fez o quê e quando, do mais recente para o mais antigo (`GET /sales/action-log`). |
| `listar_tipos_documento` | leitura | Lista os códigos de tipo de documento de venda deste tenant (`GET /sales/documents`) — o campo "type" é o `tipo` das restantes tools de Vendas. |
| `listar_tipos_documento_simplificado` | leitura | Lista os tipos de documento que o utilizador pode criar com `criar_documento_venda_simplificado` (`GET /sales/drafts-lite/allowed-types`): depende da configuração da empresa e das permissões dele. |
| `listar_tipos_rascunho_venda` | leitura | Lista os tipos de documento aceites para rascunhos de venda (`GET /sales/drafts`). |
| `listar_tipos_recibo` | leitura | Lista os tipos de recibo (`GET /sales/receipts`), normalmente "R" (recibo) e "RE" (Receipt Reversal). |
| `listar_validacoes_documentos` | leitura | Lista documentos de venda em aberto com o resumo da validação de picking/expedição — quanto da mercadoria faturada já foi fisicamente separada/lida (`GET /sales/document-validations`). |
| `obter_documento_venda` | leitura | Obtém um documento de venda completo — cabeçalho, estado atual e linhas (`GET /sales/documents/{tipo}/{numero}`) — e, a pedido, o link do PDF. |
| `obter_objetivo_mensal_vendas` | leitura | Objetivo de vendas de um mês e quanto já foi vendido face a ele (`GET /sales/reports/monthly-goal`) — responde a "estamos a cumprir o objetivo?". |
| `obter_rascunho_venda` | leitura | Obtém um rascunho de venda completo, com cabeçalho e linhas (`GET /sales/drafts/{tipo}/{numero}`), e, a pedido, o link do PDF. |
| `obter_recibo` | leitura | Obtém um recibo completo, incluindo os documentos que pagou (`GET /sales/receipts/{tipo}/{numero}`), e, a pedido, o link do PDF. |
| `relatorio_artigos_mais_vendidos` | leitura | Artigos mais vendidos por total líquido (sem IVA) em TODO o histórico — a API não aceita janela de datas, por isso não serve para "os mais vendidos este mês" (`GET /sales/reports/top-selling-articles`). |
| `relatorio_artigos_por_documento_venda` | leitura | Linhas de artigo vendidas num período — uma por linha de documento, com documento, cliente, artigo, quantidade e total sem IVA (`GET /sales/reports/articles-by-document`), paginadas. |
| `relatorio_documentos_venda` | leitura | Lista documentos de venda de TODOS os tipos, incluindo Ordens de Serviço ("OS"), com filtros por datas, tipos, cliente, série, anulação, vencimento, comercial e colaborador, paginado, do mais recente para o mais antigo (`GET /sales/reports/documents`). |
| `relatorio_documentos_venda_recentes` | leitura | Documentos de venda que atualizam conta corrente dos últimos N dias a contar de hoje, pela data do documento ou de registo, incluindo anulados com o respetivo estado (`GET /sales/reports/daily-documents`) — para "o que se faturou nos últimos dias". |
| `relatorio_faturas_clientes_por_liquidar` | leitura | Faturas de clientes ainda não totalmente pagas, uma linha por fatura, com valor pendente e vencimento (`GET /sales/reports/customer-invoices-due`) — para "que faturas estão por receber ou vencidas". |
| `relatorio_geral_documentos_detalhado` | leitura | Os documentos de venda de um período, um a um, com tipo, número, série, data, cliente e totais, opcionalmente agrupados (`GET /sales/reports/general-documents/detailed`) — o relatório "Geral Documentos" do OfficeGest em modo detalhado. |
| `relatorio_geral_documentos_por_periodo` | leitura | Totais dos documentos de venda por mês ou por dia, para a empresa ou por grupo (cliente, tipo de documento, vendedor, série...) (`GET /sales/reports/general-documents/by-period`) — o relatório "Geral Documentos" mensal ou diário do OfficeGest. |
| `relatorio_geral_documentos_resumo` | leitura | Totais dos documentos de venda de um período, uma linha por cliente, tipo de documento, colaborador, vendedor, série, zona ou classificação de cliente (`GET /sales/reports/general-documents/summary`) — o relatório "Geral Documentos" do OfficeGest em modo resumo. |
| `relatorio_maiores_devedores` | leitura | Clientes que nos devem dinheiro, com o saldo de conta corrente em dívida agregado por cliente (`GET /sales/reports/top-debtors`) — a tool para "quem nos deve?". |
| `relatorio_margem` | leitura | Vendas líquidas (sem IVA) e margem de lucro em valor de um mês ou intervalo de meses completos, num único total (não por mês) (`GET /sales/reports/profit`) — responde a "qual foi a margem?". |
| `relatorio_margem_por_familia` | leitura | Margem de lucro em valor de um mês completo, por família de artigo (`GET /sales/reports/profit-by-article-family`). |
| `relatorio_objetivos_por_serie` | leitura | Objetivos de faturação ou de margem por série de faturação e quanto de cada um já foi atingido, num mês ou num ano (`GET /sales/reports/goals-by-billing-series`). |
| `relatorio_recibos_provisorios_pendentes` | leitura | Recibos provisórios pendentes: documentos de venda abertos (estado ABR, não anulados) cujo tipo está configurado como "recibo provisório" no parâmetro do tenant `clientes_cc_btn_provisorios`, por vencimento ascendente (`GET /sales/reports/pending-documents`). |
| `relatorio_top_clientes` | leitura | Maiores clientes por vendas líquidas (sem IVA) num ano ou num mês, com o peso de cada um (`GET /sales/reports/top-customers`). |
| `relatorio_vendas_diarias` | leitura | Total de vendas líquidas (sem IVA) por dia, numa janela até 90 dias, com zeros nos dias sem vendas (`GET /sales/reports/sales`) — da empresa ou de um só colaborador. |
| `relatorio_vendas_por_ano` | leitura | Vendas líquidas (sem IVA, notas de crédito subtraídas) por ano civil, sobre todo o histórico, da empresa ou de um só cliente (`GET /sales/reports/sales-by-year`) — para "quanto faturámos por ano" ou "quanto nos comprou o cliente X". |
| `relatorio_vendas_por_familia` | leitura | Vendas líquidas (sem IVA) por família raiz de artigo, sobre TODO o histórico — sem janela de datas (`GET /sales/reports/sales-by-article-family`), por total descendente. |
| `relatorio_vendas_por_grupo` | leitura | Quantidade, valor sem IVA, IVA e total das vendas de um período por grupo: loja, série, estado, família, cliente, marca, vendedor, oportunidade, setor de atividade, artigo ou centro de custo (`GET /sales/reports/articles-by-document/groups`), do maior para o menor, com os totais de todos os grupos em "totais". |
| `relatorio_vendas_por_serie` | leitura | Vendas líquidas (notas de crédito subtraídas) por série de faturação, dia a dia ou mês a mês, numa janela de datas à escolha (`GET /sales/reports/sales-by-billing-series`) — para evolução e comparação entre séries. |
| `remover_validacao_linha_documento` | **eliminação/anulação** | Limpa a validação de picking de uma linha de um documento de venda, voltando "qty_read"/"qty_real_read" a 0 (`DELETE /sales/document-validations/{numero}/lines`). |
| `resumo_fluxo_caixa` | leitura | Recebimentos de clientes e pagamentos a fornecedores lado a lado, para o mês corrente, o mês anterior, a média mensal do ano e o total do ano (`GET /sales/reports/cash-flow-summary`). |
| `resumo_vendas` | leitura | Faturação (sem IVA) do mês corrente, do mês anterior, média mensal do ano e total do ano, numa só chamada (`GET /sales/reports/sales-summary`) — a tool para "quanto faturámos este mês/ano?". |
| `validar_linha_documento` | escrita | Regista a quantidade validada (fisicamente separada/lida) de uma linha de um documento de venda (`POST /sales/document-validations/{numero}/lines`). |
| `validar_orcamento` | escrita | Aprova um orçamento de venda ("ORC"), que passa ao estado aprovado (`PUT /sales/budget/{numero}/approve`). |

## crm

Marcações CRM, categorias, tipos de tarefa, oportunidades e plano de atividades.

| Tool | Tipo | O que faz |
|---|---|---|
| `atualizar_categoria_marcacao` | escrita | Altera parcialmente uma categoria de marcação da agenda CRM (`PATCH /crm/support/appointment-categories/{id}`). |
| `atualizar_marcacao` | escrita | Altera uma marcação existente da agenda CRM (`PUT /crm/appointments/{id}`) e devolve o registo completo já atualizado (não é preciso ler a seguir). |
| `atualizar_tarefa` | escrita | Conclui ou reabre uma tarefa CRM do utilizador autenticado e/ou escreve a nota de fecho (`PATCH /crm/tasks/{id}`). |
| `atualizar_tipo_tarefa` | escrita | Altera parcialmente um tipo de tarefa do CRM, incluindo desativá-lo com {"active": false} (`PATCH /crm/support/task-types/{id}`). |
| `criar_categoria_marcacao` | escrita | Cria uma categoria de marcação da agenda CRM (`POST /crm/support/appointment-categories`). |
| `criar_marcacao` | escrita | Cria uma marcação/evento na agenda CRM geral (`POST /crm/appointments`). |
| `criar_tipo_tarefa` | escrita | Cria um tipo de tarefa do CRM (`POST /crm/support/task-types`). |
| `eliminar_categoria_marcacao` | **eliminação/anulação** | **ELIMINA PERMANENTEMENTE** uma categoria de marcação da agenda CRM (`DELETE /crm/support/appointment-categories/{id}`). |
| `eliminar_marcacao` | **eliminação/anulação** | **ELIMINA PERMANENTEMENTE** uma marcação da agenda CRM, com as entidades notificadas e os lembretes por ler; cancela os convites de calendário e repõe o estado de agendamento da Ordem de Serviço associada (`DELETE /crm/appointments/{id}`). |
| `eliminar_tipo_tarefa` | **eliminação/anulação** | **ELIMINA PERMANENTEMENTE** um tipo de tarefa do CRM (`DELETE /crm/support/task-types/{id}`). |
| `listar_campanhas_marketing` | leitura | Lista as campanhas de marketing do CRM, por designação (`GET /crm/campaigns`). |
| `listar_categorias_marcacao` | leitura | Lista as categorias de marcação da agenda CRM (ex. |
| `listar_marcacoes` | leitura | Lista as marcações da agenda CRM (agenda geral) num intervalo de datas ou por pesquisa de texto (`GET /crm/appointments`). |
| `listar_oportunidades_negocio` | leitura | Lista as oportunidades de negócio abertas (não concluídas), por designação, com fase, campanha e entidade (`GET /crm/business-opportunities`). |
| `listar_proximas_marcacoes` | leitura | Lista as próximas marcações CRM ainda não concluídas a partir de uma data (omissão: hoje), por ID descendente ou por data de início (`GET /crm/appointments/upcoming`). |
| `listar_tipos_tarefa` | leitura | Lista os tipos de tarefa do CRM (ex. |
| `obter_categoria_marcacao` | leitura | Devolve uma categoria de marcação da agenda CRM pelo código (`GET /crm/support/appointment-categories/{id}`). |
| `obter_marcacao` | leitura | Devolve uma marcação da agenda CRM pelo ID (`GET /crm/appointments/{id}`). |
| `obter_nota_tarefa` | leitura | Devolve a descrição adicional (nota) de uma tarefa CRM do utilizador autenticado (`GET /crm/tasks/{id}/note`): o texto que `relatorio_tarefas` só assinala com "has_report". |
| `obter_parametros_crm` | leitura | Devolve a configuração da agenda/CRM do tenant: horário comercial, notificações, regras de marcação (`GET /crm/parameters`). |
| `obter_tipo_tarefa` | leitura | Devolve um tipo de tarefa do CRM pelo código (`GET /crm/support/task-types/{id}`). |
| `relatorio_oportunidades_expiradas` | leitura | Lista as oportunidades de negócio abertas do utilizador autenticado cuja fase atual já ultrapassou o prazo (`GET /crm/reports/expiring-opportunities`). |
| `relatorio_oportunidades_negocio` | leitura | Devolve todas as oportunidades de negócio abertas, agrupadas por uma dimensão, com contagem, valor estimado e a lista de cada grupo (`GET /crm/reports/business-opportunities`). |
| `relatorio_plano_atividades` | leitura | Devolve o plano de atividades pendentes numa só lista por data (`GET /crm/reports/activity-plan`): assistências em aberto (só com o módulo CONTRATOS), oportunidades com prazo de fase ultrapassado e marcações por concluir cuja data de fim já passou. |
| `relatorio_tarefas` | leitura | Lista as tarefas CRM do utilizador autenticado, separadas em pendentes e concluídas (`GET /crm/reports/tasks`). |

## oficina

Ordens de serviço, viaturas, marcações de oficina, mecânicos, intervenções e relatórios de oficina.

| Tool | Tipo | O que faz |
|---|---|---|
| `adicionar_intervencao_ordem_servico` | escrita | Acrescenta uma intervenção do catálogo a uma Ordem de Serviço (OS), na linha seguinte (`POST /workshop/service-orders/{numero}/interventions`). |
| `adicionar_pecas_processo` | escrita | Regista o consumo de peças de stock num processo de oficina (`POST /workshop/processes/{id}/parts`). |
| `agendar_reparacao_oficina` | escrita | Agenda uma reparação de ponta a ponta: verifica a viatura, regista-a se faltar (só com `criar_viatura_se_nao_existir=True`) e cria a marcação de oficina (`GET /workshop/vehicles/{matricula}`, `POST /workshop/vehicles`, `POST /workshop/appointments`). |
| `associar_marcacoes_ordem_servico` | escrita | Liga uma ou mais marcações da agenda a uma Ordem de Serviço (OS) (`POST /workshop/appointments/associate-service-order`): ou ficam todas ligadas ou nenhuma. |
| `atribuir_checklist_ordem_servico` | escrita | Atribui um ou mais checklists do catálogo a uma Ordem de Serviço (OS), com todos os itens por marcar (`POST /workshop/service-orders/{numero}/checklists`). |
| `atualizar_aguarda_autorizacao_ordem_servico` | escrita | Liga ou desliga a flag "aguarda autorização do cliente" de uma Ordem de Serviço (OS) (`PATCH /workshop/service-orders/{numero}/awaiting-authorization`). |
| `atualizar_aguarda_pecas_ordem_servico` | escrita | Liga ou desliga a flag "aguarda peças" de uma Ordem de Serviço (OS) (`PATCH /workshop/service-orders/{numero}/awaiting-parts`). |
| `atualizar_combustivel` | escrita | Altera parcialmente um tipo de combustível (`PATCH /workshop/fuels/{id}`). |
| `atualizar_definicoes_agenda_oficina` | escrita | Altera um perfil de visualização da agenda de oficina — que campos aparecem em cada marcação — e torna-o o perfil ativo do utilizador autenticado (`PATCH /workshop/agenda-settings`). |
| `atualizar_estado_ordem_servico` | escrita | Muda o estado de uma Ordem de Serviço (OS) por transição explícita (`PATCH /workshop/service-orders/{numero}/status`). |
| `atualizar_evento_interno_oficina` | escrita | Altera um evento interno da agenda da oficina para todos os seus colaboradores (`PATCH /workshop/internal-events/{id}`); só muda o que enviares e cada campo é verificado com os gravados, com as mesmas regras de `criar_evento_interno_oficina`. |
| `atualizar_intervencao` | escrita | Altera parcialmente uma intervenção do catálogo da oficina (`PATCH /workshop/interventions/{id}`). |
| `atualizar_item_checklist_ordem_servico` | escrita | Marca ou desmarca um item de checklist de uma Ordem de Serviço (OS) e/ou define as suas observações (`PATCH /workshop/service-orders/{numero}/checklists/{checklist}/items/{item}`). |
| `atualizar_marca_viatura` | escrita | Altera uma marca de viatura: nome, ativa ou marca de componentes (`PATCH /workshop/brands/{id}`). |
| `atualizar_marcacao_oficina` | escrita | Altera uma marcação da agenda da oficina (`PATCH /workshop/appointments/{id}`): reagendar, mudar o mecânico, registar que o cliente confirmou, que a marcação foi concluída ou que o cliente faltou, datas de receção/entrega. |
| `atualizar_modelo_viatura` | escrita | Altera parcialmente um modelo de viatura (`PATCH /workshop/models/{id}`). |
| `atualizar_nota_ordem_servico` | escrita | Substitui o texto de uma nota interna de uma Ordem de Serviço (OS) (`PATCH /workshop/service-orders/{numero}/notes/{id}`). |
| `atualizar_ordem_servico` | escrita | Altera campos do cabeçalho de uma Ordem de Serviço (OS) (`PATCH /workshop/service-orders/{numero}`). |
| `atualizar_processo_brightmotive` | escrita | Sincroniza num processo de oficina as peças e intervenções de uma ordem de trabalho da integração Brightmotive: insere, atualiza e apaga linhas para ficarem iguais às enviadas (`POST /workshop/processes/{id}/brightmotive`). |
| `atualizar_tempo_ordem_servico` | escrita | Corrige parcialmente um registo de tempo de uma Ordem de Serviço (OS) (`PATCH /workshop/service-orders/{numero}/times/{id}`). |
| `atualizar_versao_viatura` | escrita | Altera parcialmente uma versão/motorização de viatura (`PATCH /workshop/versions/{id}`). |
| `atualizar_viatura` | escrita | Altera os dados de uma viatura registada (`PATCH /workshop/vehicles/{matricula}`): marca, modelo, versão, combustível, proprietário, cliente de faturação e, em `extra`, VIN, cor, portas, data da matrícula ou km mensais. |
| `concluir_intervencao_ordem_servico` | escrita | Marca uma intervenção de uma Ordem de Serviço (OS) como concluída (`PATCH /workshop/service-orders/{numero}/interventions/{sequencia}/complete`). |
| `converter_marcacao_crm_oficina` | escrita | Transforma uma marcação da agenda CRM numa marcação de oficina, na mesma marcação (`POST /workshop/appointments/{id}/convert-from-crm`): o número, faltas, reagendamentos e relatório CRM mantêm-se e não se cria outra marcação. |
| `criar_anexo_processo` | escrita | Envia um ficheiro (foto, vídeo ou documento) como anexo de um processo de oficina (`POST /workshop/processes/{id}/attachments`). |
| `criar_combustivel` | escrita | Cria um tipo de combustível (`POST /workshop/fuels`). |
| `criar_evento_interno_oficina` | escrita | Cria um evento interno na agenda da oficina (reunião, formação, indisponibilidade...) para um ou mais colaboradores (`POST /workshop/internal-events`). |
| `criar_foto_viatura` | escrita | Junta uma fotografia JPEG aos anexos de uma viatura registada (`POST /workshop/vehicles/photos`). |
| `criar_imagem_processo` | escrita | Envia uma imagem para o recurso de imagens de um processo de oficina (`POST /workshop/processes/{id}/images`). |
| `criar_intervencao` | escrita | Acrescenta uma intervenção ao catálogo da oficina (ex. |
| `criar_leitura_matricula_camara` | escrita | Regista uma leitura de matrícula feita por uma câmara na entrada da oficina (`POST /workshop/camera-plates`), como faria a integração da câmara. |
| `criar_linha_extra_ordem_servico` | escrita | Acrescenta uma linha de artigo ou serviço à faturação de uma Ordem de Serviço (OS) (`POST /workshop/service-orders/{numero}/extra-lines`). |
| `criar_marca_viatura` | escrita | Cria uma marca de viatura (`POST /workshop/brands`). |
| `criar_marcacao_oficina` | escrita | Cria uma marcação na agenda da oficina, com ou sem viatura associada (`POST /workshop/appointments`). |
| `criar_marcacoes_oficina_lote` | escrita | Cria várias marcações de oficina de uma vez, uma por grupo de intervenções (ex. |
| `criar_modelo_viatura` | escrita | Cria um modelo de viatura numa marca existente (`POST /workshop/models`). |
| `criar_nota_ordem_servico` | escrita | Acrescenta uma nota interna a uma Ordem de Serviço (OS) (`POST /workshop/service-orders/{numero}/notes`). |
| `criar_ordem_servico` | escrita | Cria uma Ordem de Serviço (OS) completa, com linhas de artigo/serviço (`POST /workshop/service-orders`). |
| `criar_processo` | escrita | Cria um processo de oficina para uma viatura, com cliente e intervenções opcionais (`POST /workshop/processes`). |
| `criar_rascunho_ordem_servico` | escrita | Cria uma Ordem de Serviço (OS) em rascunho (estado "RAS"), sem linhas — regista que um cliente trouxe uma viatura antes de saber o trabalho a fazer (`POST /workshop/service-orders/drafts`). |
| `criar_sinistro` | escrita | Regista um sinistro de seguradora para uma viatura (`POST /workshop/claims`). |
| `criar_tempo_ordem_servico` | escrita | Regista um tempo (picagem) de um mecânico numa Ordem de Serviço (OS) (`POST /workshop/service-orders/{numero}/times`). |
| `criar_versao_viatura` | escrita | Cria uma versão/motorização num modelo de viatura existente (`POST /workshop/versions`). |
| `criar_viatura` | escrita | Regista uma viatura nova na oficina (`POST /workshop/vehicles`). |
| `eliminar_evento_interno_oficina` | **eliminação/anulação** | Apaga um evento interno da agenda da oficina para todos os seus colaboradores (`DELETE /workshop/internal-events/{id}`). |
| `eliminar_linha_extra_ordem_servico` | **eliminação/anulação** | ELIMINA PERMANENTEMENTE uma linha extra (artigo/serviço) de uma Ordem de Serviço (OS) (`DELETE /workshop/service-orders/{numero}/extra-lines/{linha}`). |
| `eliminar_marcacao_oficina` | **eliminação/anulação** | ELIMINA PERMANENTEMENTE uma marcação de oficina (`DELETE /workshop/appointments/{id}`). |
| `eliminar_nota_ordem_servico` | **eliminação/anulação** | ELIMINA PERMANENTEMENTE uma nota de uma Ordem de Serviço (OS) (`DELETE /workshop/service-orders/{numero}/notes/{id}`). |
| `identificar_viatura` | escrita | Recomendada para "que carro é a matrícula X?" quando a viatura pode não estar registada: devolve marca, modelo, versão, combustível, VIN e km (`POST /workshop/vehicles/plate`). |
| `ler_matricula_imagem` | escrita | Lê a matrícula de uma fotografia de viatura com o serviço de OCR do Officegest (`POST /workshop/vehicles/plate-readings`) e diz se a viatura já está registada. |
| `listar_agenda_oficina` | leitura | Agenda da oficina (`GET /workshop/schedules`): eventos de clientes com data e hora separadas e, quando existe, a Ordem de Serviço ligada. |
| `listar_anexos_processo` | leitura | Anexos (fotos, vídeos, documentos) de um processo de oficina, com link direto assinado (`GET /workshop/processes/{id}/attachments`). |
| `listar_artigos_aplicados_viatura` | leitura | Recomendada para "que peças/serviços já foram aplicados nesta viatura?": junta o histórico já faturado com as linhas das Ordens de Serviço ainda abertas da mesma viatura (`GET /workshop/vehicles/{matricula}/articles` + `GET /workshop/service-orders` filtrado por matrícula). |
| `listar_avisos_manutencao` | leitura | Avisos de manutenção configurados por viatura, com km ou data limite (ex. |
| `listar_campos_obrigatorios_viatura` | leitura | Campos que o registo de uma viatura exige nesta empresa (`GET /workshop/vehicles/required-fields`): a matrícula mais os ativados na configuração da oficina, com os nomes usados ao registar. |
| `listar_categorias_viatura` | leitura | Categorias de viatura (ligeiro, carrinha, furgão...) (`GET /workshop/vehicles/categories`): os valores de "category_id" das viaturas (`obter_viatura`, `procurar_viaturas`). |
| `listar_checklists_oficina` | leitura | Catálogo de modelos de checklist da oficina (ex. |
| `listar_checklists_ordem_servico` | leitura | Checklists atribuídos a uma Ordem de Serviço (OS), com o estado de cada item (`GET /workshop/service-orders/{numero}/checklists`). |
| `listar_combustiveis` | leitura | Tipos de combustível configurados (ex. |
| `listar_estados_configurados_ordem_servico` | leitura | Catálogo completo dos estados de Ordem de Serviço configurados neste tenant, com descrição e cor por estado (`GET /workshop/service-order-statuses`). |
| `listar_estados_processo` | leitura | Estados possíveis de um processo de oficina, com descrição legível e contagem de processos (`GET /workshop/processes/statuses`). |
| `listar_estados_sinistro` | leitura | Estados de sinistro configurados, pela ordem de apresentação (`GET /workshop/claims/statuses`). |
| `listar_geracoes_viatura` | leitura | Gerações de viatura configuradas (ex. |
| `listar_historico_artigos_viatura` | leitura | Histórico de peças e mão-de-obra de uma viatura, com documento, data e km (`GET /workshop/vehicles/{matricula}/articles`): primeiro as linhas de documentos de venda, depois as linhas extra de OS não anuladas ("operation_type" "OS"). |
| `listar_imagens_ordem_servico` | leitura | Imagens associadas a uma Ordem de Serviço (OS) (`GET /workshop/service-orders/{numero}/images`). |
| `listar_imagens_processo` | leitura | Imagens de um processo de oficina (`GET /workshop/processes/{id}/images`). |
| `listar_intervencoes` | leitura | Catálogo de intervenções da oficina — o preçário de mão-de-obra e serviços, com tempo estimado (`GET /workshop/interventions`). |
| `listar_intervencoes_ordem_servico` | leitura | Intervenções atribuídas a uma Ordem de Serviço (OS), por ordem de linha (`GET /workshop/service-orders/{numero}/interventions`), sem descrição nem indicação de executada. |
| `listar_leituras_matricula_camara` | leitura | Leituras de matrícula feitas por câmaras na entrada da oficina, com a informação da viatura (`GET /workshop/camera-plates`). |
| `listar_linhas_extra_ordem_servico` | leitura | Linhas extra de faturação (artigos/serviços) de uma Ordem de Serviço (OS), com mais detalhe por linha do que o campo "extra_lines" de `obter_ordem_servico` (`GET /workshop/service-orders/{numero}/extra-lines`). |
| `listar_marcacoes_oficina` | leitura | Recomendada para "que marcações de oficina temos entre estas datas?": todas as marcações da agenda da oficina (de todos os colaboradores) num intervalo de datas, por pesquisa, por Ordem de Serviço ou por viatura (`GET /workshop/appointments`); filtra também por mecânico, departamento e armazém. |
| `listar_marcas_viatura` | leitura | Marcas de viatura configuradas (ex. |
| `listar_mecanicos` | leitura | Lista os mecânicos da oficina — colaboradores ativos marcados como mecânicos, sem estado de ocupação (`GET /workshop/mechanics`). |
| `listar_modelos_viatura` | leitura | Modelos de viatura configurados, opcionalmente de uma só marca (`GET /workshop/models`). |
| `listar_monitor_oficina` | leitura | Monitor operacional da oficina (para "que viaturas estão na oficina?" usa antes `relatorio_viaturas_em_parque`): Ordens de Serviço em curso/recentes, uma por viatura, com intervenções, mecânicos e % de conclusão (`GET /workshop/monitor`). |
| `listar_monitor_ordens_servico` | leitura | Monitor de Ordens de Serviço em curso com viatura detalhada (marca, modelo, versão e combustível por nome), "document_number", orçamentos e cor do cartão (`GET /workshop/monitor/service-orders`). |
| `listar_notas_ordem_servico` | leitura | Notas internas de uma Ordem de Serviço (OS) (`GET /workshop/service-orders/{numero}/notes`). |
| `listar_notas_viatura` | leitura | Notas em texto registadas numa viatura, mais recentes primeiro, com os contextos em que cada nota deve aparecer (`GET /workshop/vehicles/{matricula}/notes`). |
| `listar_ordens_servico` | leitura | Pesquisa Ordens de Serviço (OS) de qualquer estado, em formato resumido (`GET /workshop/service-orders`). |
| `listar_processos` | leitura | Lista processos de oficina — registos que ligam viatura, cliente e estado, com anexos e peças próprios (`GET /workshop/processes`). |
| `listar_proximas_marcacoes_oficina` | leitura | Próximas marcações de oficina DO COLABORADOR AUTENTICADO (ou de `id_colaborador`) ligadas a uma viatura/OS, a partir de uma data (omissão: hoje), sem data final, por ID descendente (`GET /workshop/appointments/upcoming`); por omissão só as não concluídas. |
| `listar_proximos_estados_ordem_servico` | leitura | Estados para onde uma Ordem de Serviço (OS) pode transitar a partir do seu estado atual (`GET /workshop/service-orders/{numero}/next-statuses`). |
| `listar_rececoes_entregas_oficina` | leitura | Receções e entregas de viaturas num intervalo de datas, ligadas à Ordem de Serviço, com intervenções pendentes/executadas (`GET /workshop/appointments/receptions-deliveries`). |
| `listar_sinistros` | leitura | Lista sinistros de seguradora tratados pela oficina, com estado, viatura e cliente (`GET /workshop/claims`). |
| `listar_sugestoes_intervencao` | leitura | Intervenções do catálogo ativas para a receção de viaturas — a lista curta proposta ao rececionar (`GET /workshop/interventions/suggestions`). |
| `listar_tempos_ordem_servico` | leitura | Registos de tempo (picagens) dos mecânicos numa Ordem de Serviço (OS) (`GET /workshop/service-orders/{numero}/times`). |
| `listar_versoes_viatura` | leitura | Versões/motorizações de viatura configuradas (ex. |
| `obter_alertas_cliente` | leitura | Alertas de oficina das viaturas de um cliente: inspeções, óleo e pneus a precisar de atenção (`GET /workshop/alerts/{id_cliente}`). |
| `obter_assiduidade_marcacoes_cliente` | leitura | Faltas de um cliente nas últimas 10 marcações já passadas, de oficina e de CRM (`GET /workshop/customers/{id}/appointment-attendance`). |
| `obter_combustivel` | leitura | Detalhe de um tipo de combustível (`GET /workshop/fuels/{id}`). |
| `obter_definicoes_agenda_oficina` | leitura | Definições de visualização da agenda de oficina do utilizador autenticado e todos os perfis disponíveis — omissão, pessoal, por departamento (`GET /workshop/agenda-settings`). |
| `obter_disponibilidade_mecanicos_oficina` | leitura | Mecânicos livres e ocupados NESTE momento (`GET /workshop/mechanic-availability`). |
| `obter_intervencao` | leitura | Detalhe de uma intervenção do catálogo da oficina (`GET /workshop/interventions/{id}`). |
| `obter_marca_viatura` | leitura | Detalhe de uma marca de viatura (`GET /workshop/brands/{id}`). |
| `obter_marcacao_oficina` | leitura | Detalhe de uma marcação de oficina, incluindo datas previstas de receção/entrega e dados da viatura (`GET /workshop/appointments/{id}`). |
| `obter_modelo_viatura` | leitura | Detalhe de um modelo de viatura, com a marca a que pertence (`GET /workshop/models/{id}`). |
| `obter_ocupacao_mecanicos` | leitura | Mapa de ocupação de cada mecânico por dia num intervalo de datas: minutos ocupados por marcações vs. |
| `obter_ordem_servico` | leitura | Detalhe completo de uma Ordem de Serviço (OS), com intervenções e linhas de faturação (`GET /workshop/service-orders/{numero}`). |
| `obter_parametros_oficina` | leitura | Configuração da agenda e das Ordens de Serviço deste tenant (`GET /workshop/parameters`): horário de funcionamento, dias úteis, checklists por omissão, artigo de mão-de-obra, etc. |
| `obter_plano_marcacao_oficina` | leitura | Propõe os horários de uma ou mais marcações de oficina sem gravar nada (`POST /workshop/appointments/plan`, só consulta). |
| `obter_processo` | leitura | Detalhe de um processo de oficina (`GET /workshop/processes/{id}`). |
| `obter_resumo_financeiro_ordem_servico` | leitura | Soma dos totais dos documentos financeiros não anulados de uma Ordem de Serviço (OS) (`GET /workshop/service-orders/{numero}/flow-docs`), um por fatura/documento ligado. |
| `obter_sinistro` | leitura | Detalhe de um sinistro de seguradora tratado pela oficina, incluindo estado, viatura e cliente (`GET /workshop/claims/{id}`). |
| `obter_tempo_alocado_oficina` | leitura | Capacidade e tempo já marcado na oficina para os próximos 5 dias úteis a partir de `inicio`, por departamento ou para um mecânico (`GET /workshop/appointments/allocated-time`): responde a "temos espaço para marcar esta semana?". |
| `obter_versao_viatura` | leitura | Detalhe de uma versão/motorização de viatura (`GET /workshop/versions/{id}`). |
| `obter_viatura` | leitura | Detalhe de uma viatura pela matrícula, incluindo proprietário e cliente de faturação (`GET /workshop/vehicles/{matricula}`). |
| `procurar_viaturas` | leitura | Pesquisa viaturas registadas na oficina por matrícula (inteira ou parte), nº de quadro (VIN), descrição, marca, modelo, combustível, proprietário, cliente de faturação, data da próxima inspeção ou data de registo (`GET /workshop/vehicles`). |
| `reabrir_intervencao_ordem_servico` | escrita | Volta a pôr como não concluída uma intervenção de uma Ordem de Serviço (OS) (`PATCH /workshop/service-orders/{numero}/interventions/{sequencia}/uncomplete`). |
| `relatorio_alertas_carta_conducao` | leitura | Condutores cuja carta ADR expira até daqui a N dias, incluindo já expiradas (sem limite inferior) (`GET /workshop/reports/driver-licence-alerts`). |
| `relatorio_alertas_inspecao` | leitura | Viaturas cuja próxima inspeção periódica cai entre hoje e daqui a N dias (`GET /workshop/reports/inspection-alerts`). |
| `relatorio_alertas_iuc` | leitura | Viaturas cujo IUC (imposto único de circulação) expira até daqui a N dias, com o último valor pago, incluindo já expirados (sem limite inferior) (`GET /workshop/reports/road-tax-alerts`). |
| `relatorio_alertas_plano_manutencao` | leitura | Planos de manutenção pendentes que já estão devidos (`GET /workshop/reports/maintenance-plan-alerts`): o contador do plano está dentro da tolerância de km da leitura atual da viatura, ou a data limite cai na janela, ou o plano não tem data limite (estes vêm no fim). |
| `relatorio_alertas_seguro` | leitura | Viaturas cujo seguro expira até daqui a N dias, incluindo apólices já expiradas há muito (sem limite inferior) (`GET /workshop/reports/insurance-alerts`). |
| `relatorio_estados_ordens_servico` | leitura | Quadro de estados da oficina: uma entrada por Ordem de Serviço com estado, datas, viatura, intervenções, mecânicos com picagem ativa neste momento e documentos de venda ligados, filtrável por estado, armazém, departamento, série e datas (`GET /workshop/reports/service-order-statuses`). |
| `relatorio_faturado_por_marca` | leitura | Total faturado e número de documentos por marca de viatura numa janela de datas do documento (`GET /workshop/reports/invoiced-by-brand`), os mesmos números do relatório "Marcas mais intervencionadas" da aplicação. |
| `relatorio_intervencoes_oficina` | leitura | Ordens de serviço agregadas por tipo de intervenção numa janela de datas da OS (`GET /workshop/reports/interventions`): número de OS, horas previstas, picadas e faturadas, custo, venda faturada sem IVA e margem. |
| `relatorio_marcas_atendidas_mes` | leitura | Número de Ordens de Serviço do mês civil corrente por marca de viatura (`GET /workshop/reports/brands-served-current-month`). |
| `relatorio_objetivos_mao_obra_por_colaborador` | leitura | Horas de Ordens de Serviço e de tarefas de mecânico por colaborador e por mês, face ao objetivo mensal de horas de mão-de-obra (`GET /workshop/reports/objectives-by-employee`). |
| `relatorio_ordens_servico_faturadas` | leitura | Número de Ordens de Serviço faturadas hoje (estado FAC), com valores faturados, comparação e série diária opcionais (`GET /workshop/reports/invoiced-service-orders`) — para "quantas OS faturámos hoje/esta semana". |
| `relatorio_rentabilidade_mecanicos` | leitura | Rentabilidade de cada mecânico numa janela (`GET /workshop/reports/service-order-times/profitability`): horas picadas, horas de mão-de-obra faturadas, custo dessas horas, venda faturada sem IVA atribuída ao mecânico e a diferença. |
| `relatorio_tempos_ordens_servico` | leitura | Horas picadas em Ordens de Serviço vs horas de mão-de-obra faturadas, por mês civil, para toda a oficina (`GET /workshop/reports/service-order-times`). |
| `relatorio_tempos_ordens_servico_agrupado` | leitura | Horas picadas em Ordens de Serviço e horas de mão-de-obra faturadas, uma linha por mecânico, por departamento ou por viatura (`GET /workshop/reports/service-order-times/grouped`). |
| `relatorio_viaturas_em_parque` | leitura | Recomendada para "que viaturas estão agora na oficina?". |
| `relatorio_viaturas_em_parque_dia` | leitura | Número de Ordens de Serviço no parque no fim do dia de hoje, com comparação e série diária opcionais (`GET /workshop/reports/vehicles-in-park-by-day`). |
| `relatorio_viaturas_em_parque_por_estado` | leitura | Contagem atual das viaturas no parque em três grupos — em espera, em execução e a aguardar peças — só números, sem a lista (`GET /workshop/reports/vehicles-in-park-by-status`). |

## rh

Férias, ausências e horários de trabalho de colaboradores.

| Tool | Tipo | O que faz |
|---|---|---|
| `atualizar_horario` | escrita | Altera um horário de RH (`PATCH /hr/schedules/{id}`): o nome, a semana e as atribuições só são substituídos quando enviados; a semana substitui todas as linhas do horário. |
| `criar_ausencia` | escrita | Regista uma ausência (falta, baixa, ...) de um colaborador num dia (`POST /hr/absences`). |
| `criar_dia_ferias` | escrita | Marca um dia de férias (inteiro ou meio dia) a um colaborador (`POST /hr/vacations`). |
| `criar_horario` | escrita | Cria um horário de RH com a semana inteira e, opcionalmente, a quem se aplica (`POST /hr/schedules`). |
| `eliminar_ausencia` | **eliminação/anulação** | Apaga uma ausência de um colaborador (`DELETE /hr/absences`), indicada pelo colaborador, dia e tipo, ou pelo ID devolvido por `criar_ausencia`. |
| `eliminar_dia_ferias` | **eliminação/anulação** | Desmarca um dia de férias de um colaborador (`DELETE /hr/vacations`). |
| `eliminar_horario` | **eliminação/anulação** | Apaga um horário de RH com as suas linhas e atribuições (`DELETE /hr/schedules/{id}`). |
| `listar_ausencias` | leitura | Lista ausências de colaboradores num intervalo de datas, opcionalmente de um só colaborador (`GET /hr/absences`). |
| `listar_ferias` | leitura | Lista férias marcadas de colaboradores num intervalo de datas, opcionalmente de um só colaborador (`GET /hr/vacations`). |
| `listar_horarios` | leitura | Horários de trabalho de RH, por nome, com a semana, os minutos semanais e a quem estão atribuídos (`GET /hr/schedules`). |
| `listar_horarios_efetivos` | leitura | Horário que vale em cada dia para colaboradores ou departamentos (`GET /hr/schedules/effective`): os intervalos de trabalho e pausas do horário mais específico atribuído, e a origem. |
| `listar_niveis_horario_colaborador` | leitura | De onde vem o horário de um colaborador (`GET /hr/schedules/levels`): o horário atribuído em cada nível (colaborador, departamento, armazém da ficha, empresa) e qual está em vigor (o primeiro com horário). |
| `obter_horario` | leitura | Um horário de RH com a semana e as atribuições (`GET /hr/schedules/{id}`). |

## contabilidade

Centros de custo.

| Tool | Tipo | O que faz |
|---|---|---|
| `atualizar_centro_custo` | escrita | Atualiza parcialmente um centro de custo (`PUT /accounting/cost-centers/{code}`): só os campos indicados mudam (a tool completa o nome e a data de início atuais quando a API os exige). |
| `criar_centro_custo` | escrita | Cria um centro de custo da contabilidade (`POST /accounting/cost-centers`). |
| `listar_centros_custo` | leitura | Lista os centros de custo da contabilidade (`GET /accounting/cost-centers`). |
| `obter_centro_custo` | leitura | Obtém um centro de custo pelo código (`GET /accounting/cost-centers/{code}`). |

## anexos

Anexos e categorias de anexos.

| Tool | Tipo | O que faz |
|---|---|---|
| `atualizar_anexo` | escrita | Altera os metadados de um anexo geral — descrição, categoria, entidade, documento ou viatura ligados, público/privado (`PATCH /attachments/{id}`); só os campos indicados mudam. |
| `atualizar_categoria_anexo` | escrita | Renomeia, ativa ou desativa uma categoria de anexo (`PATCH /attachments/categories/{id}`); só os campos indicados mudam. |
| `criar_anexo` | escrita | Faz upload de um ficheiro como anexo geral do Officegest, opcionalmente ligado a uma entidade (ex. |
| `criar_categoria_anexo` | escrita | Cria uma categoria de anexo (`POST /attachments/categories`). |
| `listar_anexos` | leitura | Lista os anexos gerais (ficheiros, imagens, documentos) do Officegest, opcionalmente só os ligados a uma entidade ou artigo (`GET /attachments`). |
| `listar_categorias_anexo` | leitura | Lista as categorias de anexo configuradas (`GET /attachments/categories`), para classificar anexos em `criar_anexo`/`atualizar_anexo`. |

## dms

Gestão documental: ficheiros PDF, pastas, aprovações, indexação e regras de arquivo.

| Tool | Tipo | O que faz |
|---|---|---|
| `associar_ficheiro_dms_documento_compra` | escrita | Liga um ficheiro da gestão documental a um documento de compra que já existe e não está anulado, e arquiva-o (`POST /dms/files/{id}/document-link`; modo "management"). |
| `associar_ficheiro_dms_pasta` | escrita | Arquiva um ficheiro da gestão documental numa pasta, com a sua classificação (`POST /dms/files/{id}/archive`; modo "archive_only"). |
| `associar_fornecedor_nif_ficheiro_dms` | escrita | Devolve o fornecedor ativo com um NIF português para o ficheiro e, se não existir, cria-o a partir do registo VIES (`POST /dms/files/{id}/supplier-resolution`). |
| `atribuir_aprovacao_ficheiro_dms` | escrita | Pede a um colaborador a aprovação ou a tomada de conhecimento de um ficheiro, ou substitui o pedido que ele já tem (`PUT /dms/files/{id}/approvals/{colaborador}`). |
| `atualizar_campo_tabela_indexacao_dms` | escrita | Muda o rótulo ou a marca de filtro de um campo de indexação (`PATCH /dms/index-tables/{id}/fields/{campo}`). |
| `atualizar_ficheiro_dms` | escrita | Muda o nome ou a descrição de um ficheiro da gestão documental (`PATCH /dms/files/{id}`). |
| `atualizar_modelo_leitura_dms` | escrita | Muda o nome ou o estado de um modelo de leitura (`PATCH /dms/templates/{id}`). |
| `atualizar_ordem_aprovacoes_ficheiro_dms` | escrita | Muda a ordem dos pedidos em aberto de um ficheiro da gestão documental (`PATCH /dms/files/{id}/approvals/order`). |
| `atualizar_pasta_dms` | escrita | Muda o nome de uma pasta da gestão documental ou move-a (`PATCH /dms/folders/{id}`). |
| `atualizar_registo_indexacao_ficheiro_dms` | escrita | Indexa um ficheiro: grava os valores na tabela de indexação e arquiva-o (`PUT /dms/files/{id}/index-record`; modo "indexed"). |
| `atualizar_regra_documento_dms` | escrita | Muda as definições de uma regra de documentos (`PATCH /dms/document-rules/{origem}/{destino}/{fornecedor}`). |
| `atualizar_tabela_indexacao_dms` | escrita | Muda a descrição ou a pasta por omissão de uma tabela de indexação (`PATCH /dms/index-tables/{id}`). |
| `atualizar_zona_modelo_leitura_dms` | escrita | Cria ou substitui a zona lida para um campo de indexação num modelo de leitura (`PUT /dms/templates/{id}/zones/{campo}`). |
| `criar_campo_tabela_indexacao_dms` | escrita | Acrescenta um campo a uma tabela de indexação (`POST /dms/index-tables/{id}/fields`). |
| `criar_documento_compra_de_ficheiro_dms` | escrita | Cria um documento de compra a partir de um ficheiro da gestão documental e arquiva o ficheiro ligado a ele (`POST /dms/files/{id}/purchase-document`; modo "management"). |
| `criar_ficheiro_dms` | escrita | Carrega um PDF para a caixa de entrada da gestão documental (`POST /dms/files`). |
| `criar_ficheiro_dms_por_juncao` | escrita | Junta vários PDFs da caixa de entrada num PDF novo, pela ordem indicada (`POST /dms/files/merge`). |
| `criar_modelo_leitura_dms` | escrita | Cria um modelo de leitura para uma tabela de indexação (`POST /dms/templates`). |
| `criar_pasta_dms` | escrita | Cria uma pasta na gestão documental (`POST /dms/folders`). |
| `criar_regra_documento_dms` | escrita | Cria uma regra de documentos da gestão documental (`POST /dms/document-rules`). |
| `criar_tabela_indexacao_dms` | escrita | Cria uma tabela de indexação na gestão documental (`POST /dms/index-tables`). |
| `eliminar_campo_tabela_indexacao_dms` | **eliminação/anulação** | Elimina um campo de uma tabela de indexação, as zonas dos modelos que o leem e a coluna (`DELETE /dms/index-tables/{id}/fields/{campo}`). |
| `eliminar_ficheiros_dms_lixo` | **eliminação/anulação** | Elimina de vez ficheiros que estão no lixo da gestão documental, com as imagens das páginas (`POST /dms/files/purge`). |
| `eliminar_modelo_leitura_dms` | **eliminação/anulação** | Elimina um modelo de leitura e as suas zonas (`DELETE /dms/templates/{id}`). |
| `eliminar_pasta_dms` | **eliminação/anulação** | Elimina uma pasta vazia da gestão documental (`DELETE /dms/folders/{id}`). |
| `eliminar_regra_documento_dms` | **eliminação/anulação** | Elimina uma regra de documentos (`DELETE /dms/document-rules/{origem}/{destino}/{fornecedor}`). |
| `eliminar_tabela_indexacao_dms` | **eliminação/anulação** | Elimina uma tabela de indexação e os valores nela guardados (`DELETE /dms/index-tables/{id}`). |
| `eliminar_zona_modelo_leitura_dms` | **eliminação/anulação** | Retira de um modelo de leitura a zona de um campo (`DELETE /dms/templates/{id}/zones/{campo}`). |
| `enviar_ficheiros_dms_email` | escrita | Envia ficheiros da gestão documental por email, como anexos, com a configuração de email da empresa (`POST /dms/files/share`). |
| `enviar_pedidos_aprovacao_ficheiro_dms` | escrita | Envia por email os pedidos de aprovação ou de conhecimento de um ficheiro aos colaboradores (`POST /dms/files/{id}/approvals/notifications`). |
| `enviar_resposta_aprovacao_ficheiro_dms` | escrita | Responde ao pedido do próprio utilizador num ficheiro da gestão documental: aprova ou rejeita uma aprovação, ou confirma uma tomada de conhecimento (`POST /dms/files/{id}/approvals/answer`). |
| `enviar_respostas_aprovacao_dms` | escrita | Responde de uma vez a vários pedidos do próprio utilizador (`POST /dms/approvals/answers`), com as regras de `enviar_resposta_aprovacao_ficheiro_dms`; uma falha não trava as outras. |
| `ler_qr_code_ficheiro_dms` | escrita | Lê o código QR fiscal português de um ficheiro da gestão documental, guarda-o no ficheiro e devolve um rascunho do documento de compra (`POST /dms/files/{id}/qr-code/read`). |
| `ler_zona_ficheiro_dms` | escrita | Reconhece (OCR) o texto de uma zona de uma página de um ficheiro da gestão documental (`POST /dms/files/{id}/recognitions`): a zona guardada de um campo de um modelo de leitura (`id_modelo` e `id_campo`) ou coordenadas explícitas (`pagina`, `x`, `y`, `largura`, `altura`, em píxeis da imagem da página). |
| `listar_aprovacoes_ficheiro_dms` | leitura | Pedidos de aprovação e de tomada de conhecimento de um ficheiro da gestão documental, pela ordem de resposta (`GET /dms/files/{id}/approvals`). |
| `listar_campos_tabela_indexacao_dms` | leitura | Campos de uma tabela de indexação (`GET /dms/index-tables/{id}/fields`). |
| `listar_candidatos_aprovacao_ficheiro_dms` | leitura | Colaboradores ativos que podem receber um pedido de aprovação ou de conhecimento de um ficheiro, com o pedido atual de cada um (`GET /dms/files/{id}/approval-candidates`). |
| `listar_documentos_compra_associaveis_dms` | leitura | Documentos de compra não anulados a que se pode ligar um ficheiro, os mais recentes primeiro (`GET /dms/linkable-documents`). |
| `listar_ficheiros_dms` | leitura | Ficheiros PDF da gestão documental (DMS) de uma pasta, da caixa de entrada ou do lixo (`GET /dms/files`). |
| `listar_modelos_leitura_dms` | leitura | Modelos de leitura da gestão documental: zonas de uma página que se leem por OCR para preencher uma tabela de indexação (`GET /dms/templates`). |
| `listar_paginas_ficheiro_dms` | leitura | Páginas de um ficheiro da gestão documental, com o número de cada uma (`GET /dms/files/{id}/pages`). |
| `listar_pastas_dms` | leitura | Pastas da gestão documental a que o utilizador tem acesso, ordenadas pelo caminho (`GET /dms/folders`). |
| `listar_pedidos_aprovacao_dms` | leitura | Pedidos de aprovação e de tomada de conhecimento do próprio utilizador, com o ficheiro e o documento de compra ligado (`GET /dms/approvals`). |
| `listar_registos_tabela_indexacao_dms` | leitura | Ficheiros arquivados numa tabela de indexação, com os valores de indexação (`GET /dms/index-tables/{id}/records`). |
| `listar_regras_documento_dms` | leitura | Regras que dizem que documento de compra se cria a partir de cada tipo de documento recebido, por fornecedor, e onde se arquiva (`GET /dms/document-rules`). |
| `listar_tabelas_indexacao_dms` | leitura | Tabelas de indexação da gestão documental, com a pasta por omissão (`GET /dms/index-tables`). |
| `listar_zonas_modelo_leitura_dms` | leitura | Zonas de um modelo de leitura, com o campo de indexação de cada uma (`GET /dms/templates/{id}/zones`). |
| `obter_conteudo_ficheiro_dms` | leitura | PDF de um ficheiro da gestão documental (`GET /dms/files/{id}/content`). |
| `obter_ficheiro_dms` | leitura | Dados de um ficheiro da gestão documental: nome, pasta, modo de arquivo, entidade e documento associados (`GET /dms/files/{id}`). |
| `obter_miniatura_ficheiro_dms` | leitura | Miniatura PNG (64 px de largura) da primeira página de um ficheiro da gestão documental (`GET /dms/files/{id}/thumbnail`). |
| `obter_modelo_leitura_dms` | leitura | Um modelo de leitura da gestão documental (`GET /dms/templates/{id}`). |
| `obter_pagina_ficheiro_dms` | leitura | Imagem PNG de uma página de um ficheiro da gestão documental (`GET /dms/files/{id}/pages/{pagina}`). |
| `obter_pasta_dms` | leitura | Uma pasta da gestão documental com o caminho completo (`GET /dms/folders/{id}`). |
| `obter_registo_indexacao_ficheiro_dms` | leitura | Valores de indexação de um ficheiro numa tabela de indexação (`GET /dms/files/{id}/index-record`). |
| `obter_regra_documento_dms` | leitura | A regra de documentos que se aplica a um documento recebido de um fornecedor (`GET /dms/document-rules/match`): a do fornecedor, senão a de qualquer fornecedor, senão a de origem indefinida. |
| `obter_tabela_indexacao_dms` | leitura | Uma tabela de indexação da gestão documental (`GET /dms/index-tables/{id}`). |
| `remover_aprovacao_ficheiro_dms` | **eliminação/anulação** | Retira o pedido em aberto de um colaborador num ficheiro da gestão documental (`DELETE /dms/files/{id}/approvals/{colaborador}`). |
| `remover_ficheiros_dms_para_lixo` | **eliminação/anulação** | Envia ficheiros da gestão documental para o lixo (`POST /dms/files/trash`); ao fim de 30 dias são eliminados. |
| `resumo_pedidos_aprovacao_dms` | leitura | Quantos pedidos de aprovação e de conhecimento o próprio utilizador tem por responder (`GET /dms/approvals/summary`). |

## utils

Dados da empresa, licença, parâmetros de cada módulo, email/SMS, dashboard, permissões, perfil do utilizador e agente externo.

| Tool | Tipo | O que faz |
|---|---|---|
| `atualizar_dashboard` | escrita | Define o layout do dashboard inicial de um colaborador (`PATCH /dashboards/{id}`): cada coluna indicada é substituída por inteiro, não acrescentada. |
| `atualizar_dashboard_empresa` | escrita | Define o dashboard inicial por omissão da empresa, o que herdam todos os colaboradores sem layout próprio (`PATCH /dashboards`): cada coluna indicada é substituída por inteiro. |
| `atualizar_foto_perfil` | escrita | Carrega ou substitui a foto do próprio utilizador (`POST /profile/photo`). |
| `atualizar_parametros_modulo` | escrita | Altera parâmetros de configuração de um módulo (`PATCH /{módulo}/parameters`; com `modulo="todos"`, `PATCH /parameters`). |
| `atualizar_perfil` | escrita | Altera os dados do próprio utilizador (`PATCH /profile`): nome, morada, código postal, localidade, país e telefones fixos. |
| `eliminar_foto_perfil` | **eliminação/anulação** | Retira a foto do próprio utilizador (`DELETE /profile/photo`). |
| `enviar_email` | escrita | Envia um email real através do Officegest (`POST /utils/send-email`). |
| `enviar_sms` | escrita | Envia um SMS real através do Officegest (`POST /utils/send-sms`). |
| `listar_intents_agente_externo` | leitura | Lista o catálogo oficial de "intents" de agente da Officegest para este tenant — ações descritas em linguagem natural com esquema de parâmetros (`GET /external-agent/intents`). |
| `listar_modulos_organizacao` | leitura | Lista os módulos e addons ativos na organização (tenant) inteira, independentemente do utilizador. |
| `listar_novidades` | leitura | Feed de notificações/novidades da aplicação Officegest para o utilizador autenticado (`GET /news/home`). |
| `listar_sessoes_ativas` | leitura | Utilizadores com sessão ativa no Officegest e lugares da licença ocupados e máximos (`GET /sessions`) — para "quem está ligado" ou "quantas licenças estão em uso". |
| `listar_widgets_dashboard` | leitura | Catálogo de widgets disponíveis para o dashboard inicial da aplicação Officegest (`GET /dashboards/widgets`). |
| `obter_dados_empresa` | leitura | Dados da própria empresa deste tenant — nome, morada, contactos, NIF e coordenadas (`GET /utils/company`); não de um cliente ou fornecedor. |
| `obter_dashboard` | leitura | Layout do dashboard inicial — que widgets aparecem e onde — de um colaborador (`GET /dashboards/{id}`) ou, sem colaborador, o dashboard por omissão da empresa, herdado por quem não tem layout próprio (`GET /dashboards`). |
| `obter_licenca` | leitura | Estado da licença Officegest e módulos ativos do tenant (`GET /utils/license`) — consulta-a para saber que módulos existem antes de usar tools desse módulo, em vez de descobrir por erros 403/404. |
| `obter_logotipo_empresa` | leitura | Logótipo da própria empresa deste tenant (`GET /utils/company/logo`), para incluir a marca em documentos ou relatórios gerados fora do Officegest. |
| `obter_parametros` | leitura | Configuração completa do tenant, de todos os módulos, agrupada por módulo e por tópico (`GET /parameters`) — regras de negócio como margem e IVA por omissão, colunas das linhas de documento e regras de stock; usa-a em vez de assumir valores. |
| `obter_parametros_empresa` | leitura | Valores por omissão gerais do tenant num dicionário simples (`GET /utils/parameters`): tipos de documento por omissão (encomenda, orçamento, nota de crédito), moeda e país, armazém e caixa/banco por omissão. |
| `obter_parametros_modulo` | leitura | Parâmetros de configuração de um módulo, agrupados por tema (`GET /{módulo}/parameters`), com os nomes que `atualizar_parametros_modulo` aceita. |
| `obter_perfil` | leitura | Dados de contacto do utilizador com que o MCP está ligado (`GET /profile`): nome, morada, telefones, emails e se tem foto. |
| `obter_pos_empresa` | leitura | Dados do POS móvel da empresa: a configuração (`GET /utils/company/pos`), o logótipo do POS (`GET /utils/company/logo-pos`) ou o código QR do POS (`GET /utils/company/qrcode-pos`), as imagens em Base64. |
| `obter_variaveis_decisao` | leitura | Variáveis de decisão de um contacto pelo número de telefone (`GET /utils/decision-variables`) — dados de negócio como classificação, plafond, dívida, última compra ou próxima marcação — ou, sem telefone, todas as variáveis e o rótulo de cada uma (`GET /utils/decision-variables-bulk`). |
| `verificar_permissoes_agente` | leitura | Mostra o perfil e os módulos que o utilizador Officegest destas credenciais (OFFICEGEST_USERNAME) pode efetivamente usar. |

## drive360

Definições Drive360.

| Tool | Tipo | O que faz |
|---|---|---|
| `obter_definicoes_drive360` | escrita | Obtém as definições da integração Drive360 (fotografia/vídeo 360º de viaturas) deste tenant (`PATCH /drive360/settings` com corpo vazio, que só lê e não altera nada). |

## tabelas

Tabelas de apoio (países, IVA, pagamentos, séries, motivos, estados...).

| Tool | Tipo | O que faz |
|---|---|---|
| `atualizar_serie_documento` | escrita | Altera parcialmente uma série de documentos existente (`PATCH /tables/document-series/{id}`). |
| `criar_serie_documento` | escrita | Cria uma série de documentos, já ativa (`POST /tables/document-series`). |
| `criar_setor_atividade` | escrita | Cria um setor de atividade económica, usado na ficha das entidades (`POST /tables/activity-sectors`). |
| `listar_configuracao_tipos_documento` | leitura | Lista os tipos de documento com as regras de comportamento de cada um (`GET /tables/document-types`): se é de compra, mexe em stock ou em conta corrente, é débito/crédito, entra no SAF-T, se pode ser criado pela API. |
| `listar_contas_bancarias` | leitura | Lista as contas bancárias da própria empresa, com banco, moeda, tipo e saldo de abertura (`GET /tables/bank-accounts`). |
| `listar_estados_documento` | leitura | Lista os estados possíveis de cada tipo de documento de venda/ compra, para traduzir o campo `state` (ex. |
| `listar_motivos_documento` | leitura | Lista o catálogo de motivos de anulação de documentos/recibos e de Notas de Crédito (`GET /tables/document-reasons`). |
| `listar_series_documento` | leitura | Lista as séries de documentos ativas, ex. |
| `listar_tabela_apoio` | leitura | Lista uma tabela de apoio do Officegest, para obter o código ou ID a usar noutras tools (`GET /tables/...`). |
| `obter_registo_tabela_apoio` | leitura | Devolve um registo de uma tabela de apoio pelo código, para traduzir um código visto noutro registo (ex. |
| `relatorio_saldos_bancarios` | leitura | Devolve o saldo atual (fim do dia de hoje) de todas as contas bancárias ativas da empresa, agrupado por banco (`GET /banks/reports/balances`). |

## ecoauto

EcoAuto: processos de abate e desmantelamento de viaturas, peças e checklists.

| Tool | Tipo | O que faz |
|---|---|---|
| `associar_fotos_ecoauto` | escrita | Associa fotos que já existem a um ou mais componentes de processos EcoAuto (`POST /ecoauto/gallery/photos/attach`), sem voltar a enviar o ficheiro. |
| `atualizar_checklist_processo_ecoauto` | escrita | Regista o valor de conformidade de um item da checklist num processo EcoAuto (`PATCH /ecoauto/processes/{process}/checklists/{checklist}`). |
| `atualizar_checklist_teste_ecoauto` | escrita | Marca se a viatura de um processo EcoAuto passou a checklist de teste (`PATCH /ecoauto/processes/{process}/test-checklist`). |
| `atualizar_desmantelamento_ecoauto` | escrita | Passa um processo EcoAuto a "em parque" (PDISM) ou "prensado" (PREN) e regista que componentes foram retirados, por categoria ou um a um (`POST /ecoauto/processes/{process}/dismantle`). |
| `criar_foto_ecoauto` | escrita | Envia uma foto JPEG e associa-a a um ou mais componentes de processos EcoAuto (`POST /ecoauto/gallery/photos`). |
| `criar_processo_ecoauto` | escrita | Abre um processo de abate/desmantelamento EcoAuto para uma viatura (`POST /ecoauto/processes`), a partir da matrícula de uma viatura já registada ou dos dados da viatura. |
| `eliminar_foto_ecoauto` | **eliminação/anulação** | Remove uma foto da galeria EcoAuto de todos os processos ou componentes a que está associada e apaga o ficheiro quando deixa de estar em uso (`DELETE /ecoauto/gallery/{type}/photos/{attachment}`). |
| `listar_checklist_ecoauto` | leitura | Lista os itens da checklist de receção EcoAuto e, com um processo, o valor de conformidade de cada item nesse processo (`GET /ecoauto/checklists`). |
| `listar_fotos_ecoauto` | leitura | Lista as fotos de um processo ou de um componente EcoAuto, a foto principal primeiro (`GET /ecoauto/gallery/{type}/{id}`). |
| `listar_processos_ecoauto` | leitura | Lista processos de abate/desmantelamento de viaturas do EcoAuto, com filtros (`GET /ecoauto/processes`); os processos eliminados nunca aparecem. |
| `listar_tabela_apoio_ecoauto` | leitura | Lista uma tabela de apoio do EcoAuto, para obter os IDs a usar noutras tools (`GET /ecoauto/lookups/...`, `GET /ecoauto/parts/...`, `GET /ecoauto/checklists/values`). |
| `obter_desmantelamento_processo_ecoauto` | leitura | Devolve a árvore de desmantelamento de um processo EcoAuto: o processo, a viatura e os componentes agrupados por categoria (`GET /ecoauto/processes/{process}/dismantlement`). |
| `obter_processo_ecoauto` | leitura | Devolve o detalhe de um processo de abate EcoAuto, pelo ID ou pelo código de barras impresso no processo (`GET /ecoauto/processes/{process}` ou `GET /ecoauto/processes/barcode/{barcode}`). |
| `obter_total_processos_ecoauto` | leitura | Conta os processos EcoAuto ativos (não eliminados) que cumprem os filtros (`GET /ecoauto/processes/count`), sem os listar. |
| `obter_viatura_ecoauto` | leitura | Procura uma viatura pela matrícula no EcoAuto e diz se já tem um processo de abate ativo (`GET /ecoauto/vehicles/{plate}`). |

## ecovalor

Ecovalor: artigos, clientes, documentos, entradas, saídas e métricas.

| Tool | Tipo | O que faz |
|---|---|---|
| `consultar_artigo_ecovalor` | leitura | Ecovalor de UM artigo: os documentos onde entrou ou saiu (do mais recente para o mais antigo), ou os totais de entradas e saídas por cliente ou por armazém (`GET /evm/articles/{id}/documents`, `/customers` ou `/warehouses`, conforme `vista`). |
| `consultar_cliente_ecovalor` | leitura | Ecovalor de UM cliente: os documentos com ecovalor (do mais recente para o mais antigo) e o saldo, ou os totais de entradas e saídas por artigo (`GET /evm/customers/{id}/documents` ou `/articles`, conforme `vista`). |
| `listar_movimentos_ecovalor` | leitura | Movimentos de ecovalor (documentos com artigos sujeitos a ecovalor) de todos os artigos e clientes, do mais antigo para o mais recente, com filtros e intervalo de datas (`GET /evm/documents`, `GET /evm/entries` ou `GET /evm/exits`, conforme `tipo`). |
| `listar_totais_ecovalor` | leitura | Totais de ecovalor (quantidade e valor sem IVA de entradas e de saídas) agrupados por artigo, cliente ou armazém, com filtros e intervalo de datas (`GET /evm/articles`, `GET /evm/customers` ou `GET /evm/warehouses`, conforme `agrupar_por`). |
| `obter_metricas_ecovalor` | leitura | Contadores do painel Ecovalor (totais gerais de entradas e saídas) para os filtros indicados (`GET /evm/metrics`). |
| `relatorio_cliente_ecovalor` | leitura | Relatório de ecovalor de um cliente em PDF, para enviar ou arquivar (`GET /evm/customers/{id}/report`). |

## tickets

Tickets de suporte: listar, ler, criar, responder, notas e reencaminhar.

| Tool | Tipo | O que faz |
|---|---|---|
| `adicionar_enderecos_ticket` | escrita | Acrescenta endereços de email (para, cc, bcc) a um ticket de suporte (`PATCH /tickets/{id}/addresses`). |
| `adicionar_nota_ticket` | escrita | Acrescenta uma nota interna a um ticket de suporte (`POST /tickets/{id}/notes`): fica só para a equipa, não é enviada ao cliente. |
| `atualizar_ticket` | escrita | Altera campos de um ticket de suporte — estado, prioridade, responsável, departamento, assunto ou entidade (`PATCH /tickets/{id}`). |
| `atualizar_tickets_email` | escrita | Importa já os emails novos das contas de email configuradas no módulo, criando os tickets correspondentes (`POST /tickets/sync` ou `POST /tickets/sync/{id_conta}`). |
| `criar_ticket` | escrita | Abre um ticket de suporte com a mensagem inicial e os endereços de email (`POST /tickets`). |
| `enviar_reencaminhamento_ticket` | escrita | Reencaminha um ticket de suporte por email para um ou mais endereços (`POST /tickets/{id}/forward`), ex. |
| `enviar_resposta_ticket` | escrita | Acrescenta uma resposta à conversa de um ticket de suporte (`POST /tickets/{id}/replies`) e, com `enviar_email=True`, envia-a por email aos endereços do ticket (irreversível). |
| `gerar_link_publico_ticket` | escrita | Gera um link público para ver um ticket de suporte fora do Officegest, sem autenticação (`POST /tickets/{id}/public-link`). |
| `listar_tickets` | leitura | Pesquisa tickets de suporte com filtros, em formato de cabeçalho (`GET /tickets`; `GET /tickets/bulk-headers` quando só indicas `ids_tickets`; `POST /tickets/list` com mais de 100 IDs). |
| `obter_ticket` | leitura | Lê um ticket de suporte (`GET /tickets/{id}`, `GET /tickets/{id}/page` ou `GET /tickets/{id}/timeline`). |

## wmso

WMSO: artigos, clientes, fornecedores, stocks e documentos do armazém.

| Tool | Tipo | O que faz |
|---|---|---|
| `atualizar_armazem_utilizador_wmso` | escrita | Muda a loja/armazém de trabalho de um colaborador (operador do WMS) no Officegest, como quando o operador troca de armazém na aplicação móvel (`PATCH /wmso/users/warehouse`). |
| `atualizar_stock_wmso` | escrita | Grava o stock que o armazém externo WMSO tem de um artigo numa localização de um armazém: cria o registo ou substitui as quantidades existentes (`POST /wmso/stocks`). |
| `criar_entrada_estado_wmso` | escrita | Regista no Officegest uma mudança de estado de uma linha de documento vinda do armazém externo WMSO e atualiza o estado (e, nalguns estados, as quantidades) dessa linha (`POST /wmso/processes/status/store-entry`). |
| `listar_artigos_wmso` | leitura | Lista os artigos no formato do armazém externo WMSO, ordenados por código, com códigos de barras extra, stock, família, marca e classe ABC (`GET /wmso/articles`). |
| `listar_documentos_guia_wmso` | escrita | Lista os documentos de guia do dia corrente associados a processos, com as linhas a preparar no armazém externo WMSO (`POST /wmso/documents`). |
| `listar_tipos_cliente_wmso` | leitura | Lista os tipos de cliente do armazém externo WMSO, com id e descrição (`GET /wmso/customer-types`). |
| `obter_artigo_codigo_barras_wmso` | leitura | Procura um artigo só pelo código de barras (principal ou extra), ignorando os códigos de artigo, no formato do armazém externo WMSO (`GET /wmso/articles/{barcode}/barcode`). |
| `obter_artigo_wmso` | leitura | Devolve um artigo no formato do armazém externo WMSO, com códigos de barras e stock (`GET /wmso/articles/{article}`). |
| `obter_cliente_wmso` | leitura | Devolve um cliente ativo no formato do armazém externo WMSO, para uma morada: nome, NIF, contactos preferenciais, morada, coordenadas, código de loja e etiqueta de rota (`GET /wmso/customers/{customer}`). |
| `obter_fornecedor_wmso` | leitura | Devolve um fornecedor no formato do armazém externo WMSO, para uma morada: nome, NIF, contactos preferenciais, morada e país (`GET /wmso/suppliers/{supplier}`). |
| `verificar_diferencas_stock_wmso` | leitura | Compara, num armazém, o stock registado pelo armazém externo WMSO com o stock do Officegest e devolve só os artigos com diferença (`GET /wmso/stocks/check-diff/{warehouse}`). |

## franchise

Franchise: documentos, pagamentos e comandos das lojas franchisadas.

| Tool | Tipo | O que faz |
|---|---|---|
| `criar_ligacao_franchise` | escrita | Regista uma ligação de franchising a uma loja (endereço, utilizador, credencial e base de dados) (`POST /franchise/connections`). |
| `enviar_comando_franchise` | escrita | Mostra o pedido de execução de um comando de franchising nesta empresa (`POST /franchise/execute-command`), SEM o executar. |
| `listar_documentos_franchise` | leitura | Lista os cabeçalhos dos documentos de venda desta empresa (loja franchisada) a enviar à sede do franchising, com data ou anulação a partir de `data`, por tipo e número (`GET /franchise/documents/headers`). |
| `listar_linhas_documentos_franchise` | leitura | Lista as linhas dos documentos de venda desta empresa (loja franchisada) a enviar à sede do franchising, com data ou anulação a partir de `data`, por tipo, número e linha (`GET /franchise/documents/lines`). |
| `listar_meios_pagamento_franchise` | leitura | Lista os pagamentos de cada documento desta empresa (loja franchisada), com meio de pagamento, valor, banco, cheque e caixa, a partir de `data` (`GET /franchise/documents/payment-methods`). |
| `listar_totais_pagamento_franchise` | leitura | Lista o total recebido por modo de pagamento base (numerário, multibanco, ...) desta empresa (loja franchisada), com data prevista a partir de `data` (`GET /franchise/documents/payments`). |

## hotelaria

Hotelaria: estado de quartos, camas, serviços, condições e plano mensal.

| Tool | Tipo | O que faz |
|---|---|---|
| `atualizar_estado_quarto_hotelaria` | escrita | Muda o estado (condição) de um quarto privado, ex. |
| `atualizar_observacao_linha_reserva_hotelaria` | escrita | Substitui a observação de uma linha de reserva (a nota que o ecrã de reservas guarda por quarto) (`PATCH /hotel/status/booking-lines/{id}`). |
| `listar_condicoes_quarto_hotelaria` | leitura | Estados (condições) de quarto que a empresa definiu, ex. |
| `listar_estado_hotelaria` | leitura | Quadro do hotel num dia: quartos privados ocupados ou livres, camas dos quartos partilhados, ou serviços comprados pelas estadias desse dia (`GET /hotel/status/rooms`, `/beds` ou `/services`). |
| `obter_plano_mensal_hotelaria` | leitura | Plano mensal de ocupação: para cada quarto (e cada cama, se o hotel as vender), os dias ocupados de um mês de calendário com reserva, ocupantes e preço por noite (`GET /hotel/status/monthly-plan`). |

## rwm

RWM: processos.

| Tool | Tipo | O que faz |
|---|---|---|
| `atualizar_processo_rwm` | escrita | Altera a referência da nota de crédito de um processo de devolução ou garantia (RWM), o único campo editável (`PATCH /rwm/processes/{process}`; a API aceita o mesmo pedido em `POST /rwm/processes/{process}`). |
| `criar_processo_rwm` | escrita | Abre um processo de devolução (R) ou de garantia (W) de um artigo, para um cliente (C) ou para um fornecedor (F) (`POST /rwm/processes`). |
| `listar_processos_rwm` | leitura | Lista processos de devolução e de garantia (RWM) de clientes e de fornecedores, com filtros e paginação (`GET /rwm/processes`). |
| `obter_processo_rwm` | leitura | Detalhe de um processo de devolução ou garantia (RWM): entidade, artigo, documento de origem, quantidades aceites e recusadas, estado e, nas garantias, viatura, datas e quilómetros (`GET /rwm/processes/{process}`). |

## social

Área social: relatórios de ocorrências e medicação.

| Tool | Tipo | O que faz |
|---|---|---|
| `listar_relatorios_social` | leitura | Relatórios da área social a que o utilizador tem acesso, conforme os módulos ativos da empresa (`GET /reports/social`). |
| `relatorio_medicacao_social` | leitura | Medicação prescrita aos utentes da área social (lares, apoio social): medicamento, período, quantidade e tomas por refeição (jejum, pequeno-almoço, almoço, lanche, jantar, ceia), com filtros e paginação (`GET /reports/social/medicine`). |
| `relatorio_ocorrencias_social` | leitura | Ocorrências registadas sobre utentes da área social (lares, apoio social): data, hora, descrição, resolução e colaborador responsável, com filtros e paginação (`GET /reports/social/incidents`). |

## gestão de grupos

| Tool | Tipo | O que faz |
|---|---|---|
| `listar_grupos_tools` | leitura | Lista os grupos de tools deste servidor e diz quais estão ativos (`GET` local, sem chamar o ERP). |
| `ativar_grupo_tools` | leitura | Ativa um grupo de tools nesta sessão (ex. |
