# Manual de utilização — Officegest no assistente Claude

## O que é isto

Uma ligação entre o assistente de IA Claude e o Officegest. Em vez de
procurar nos menus do ERP, pergunta em português ao assistente — ele vai
buscar os dados ao Officegest e responde. Também pode preparar documentos,
marcações e alterações, mas pede sempre a sua confirmação antes de mudar
alguma coisa.

## Como aceder

A ligação é instalada uma vez no seu computador por um colega técnico
(passos no guia de instalação que acompanha o pacote). Depois disso, basta abrir o Claude e
escrever. Não precisa de entrar no Officegest nem de pôr a palavra-passe
em cada conversa.

O assistente trabalha com um utilizador Officegest próprio, preparado para
isto: só vê e faz o que esse utilizador pode ver e fazer no ERP.

## O que pode pedir

Escreva como escreveria a um colega. Alguns exemplos:

| Área | Exemplo de pedido |
|---|---|
| Clientes | "Quanto nos deve o cliente com NIF 501 234 567?" |
| Cobranças | "Quais são as faturas por liquidar mais atrasadas?" |
| Vendas | "Quanto faturámos este mês face ao objetivo?" |
| Orçamentos | "Prepara um orçamento para o cliente 5 com 3 unidades do artigo X" |
| Oficina | "Que viaturas estão agora na oficina?" |
| Viaturas | "Que carro é o 34FR71 e que peças já levou?" |
| Inspeções | "Que viaturas têm a inspeção em atraso?" |
| Stock | "Quanto stock temos do artigo X em cada armazém?" |
| Compras | "Lê esta fatura do fornecedor (PDF) e diz-me o que traz" |
| Férias | "Marca férias ao colaborador 2 no dia 15 de dezembro" |
| Ausências | "Regista uma falta injustificada ao colaborador 2 no dia 30" |
| CRM | "Que marcações tenho esta semana?" |

Dicas:

- **Matrículas** podem ir com ou sem traços, em maiúsculas ou minúsculas
  ("34-FR-71", "34FR71" ou "34 fr 71").
- **Documentos** podem ser indicados pelo número que aparece no papel
  ("FT 1/3", "OSV 1/7").
- **Datas** podem ser ditas naturalmente ("este mês", "desde janeiro").
- Se a pergunta for vaga, o assistente pergunta o que falta — responda e
  ele continua.

## Quando o assistente vai alterar alguma coisa

Emitir ou anular um documento, mudar o estado de uma ordem de serviço,
eliminar um registo, registar uma viatura, abrir uma ordem de serviço,
marcar uma reparação ou enviar um email/SMS acontece sempre em dois
passos — mesmo que peça para "fazer já":

1. **Primeiro, uma simulação.** O assistente mostra o que vai fazer (por
   exemplo: cliente, linhas, preços e total do documento) e pergunta se
   avança. Nesta fase ainda nada foi alterado no Officegest.
2. **Depois, a sua confirmação.** Só se responder que sim é que a ação é
   feita. Se algo estiver errado, diga o que quer mudar e ele refaz a
   simulação.

Leia a simulação com atenção antes de confirmar, sobretudo em documentos
fiscais: depois de emitido, um documento só pode ser anulado, não apagado.

## O que vê nas respostas

- **"Vou ativar a área de oficina"** (ou outra): o assistente arranca só
  com clientes e vendas à mão e liga as outras áreas quando precisa. É
  normal e não precisa de fazer nada.
- **Listas incompletas:** quando o resultado é muito grande, o assistente
  só recebe uma parte e avisa. Peça com mais filtros (um cliente, um
  período, um estado) para ver o resto.
- **Aviso de "conteúdo não confiável":** apareceu nos dados do Officegest
  (por exemplo numa nota ou descrição) um texto com aspeto de ordem
  dirigida ao assistente. O assistente não o obedece; se o vir, avise a
  equipa técnica.

## Perguntas frequentes

**O assistente pode estragar alguma coisa sem eu saber?**
Não. Tudo o que altera dados passa pela simulação e pela sua confirmação,
e cada pedido fica registado. A empresa pode ainda configurar a ligação
só para consulta.

**Porque diz que não tem acesso a uma área?**
O utilizador Officegest usado pelo assistente não tem permissão para essa
área, ou a empresa não tem esse módulo. Fale com a equipa técnica.

**Há coisas que ainda não consegue fazer?**
Sim — por exemplo, apagar marcações do CRM. Para registar uma ausência, o
assistente precisa do tipo de ausência tal como está configurado no
Officegest; se não houver nenhuma ausência registada desse tipo, pergunta-o.
Nesses casos o assistente diz que não é possível e deve fazê-lo
diretamente no Officegest.

**Os números estão diferentes do que vejo no Officegest.**
Confirme se o período e os filtros são os mesmos (por exemplo, com ou sem
IVA, documentos anulados incluídos ou não). Se a diferença continuar,
reporte à equipa técnica com a pergunta exata que fez.
