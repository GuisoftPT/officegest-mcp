# Segurança

O servidor corre no computador de quem o usa e fala diretamente com a API v2
da licença Officegest dessa empresa. Não envia dados para a GUISOFT nem para
outros serviços.

## Como está protegido

- **Confirmação antes de alterar.** Emitir ou anular documentos, eliminar
  registos, mudar estados, enviar email/SMS e outras operações sensíveis
  começam por uma simulação; só são executadas com `confirm=True`, depois
  de o utilizador concordar.
- **Interruptores.** `OFFICEGEST_READ_ONLY`, `OFFICEGEST_ALLOW_EMIT` e
  `OFFICEGEST_ALLOW_DELETE` desligam grupos inteiros de operações.
- **Credenciais.** O token da API só vive em memória; valores de
  credenciais são ocultados das respostas e do registo de auditoria.
- **Caminhos da API validados.** Identificadores que mudariam a rota
  chamada (`..`, `?`, `#`, barras codificadas) são recusados.
- **Conteúdo não confiável.** Texto dos registos que pareça uma instrução
  ao assistente é marcado como tal.
- **Auditoria local.** Cada chamada fica registada em JSON Lines no
  computador do utilizador.

## Boas práticas

- Use um colaborador Officegest dedicado à API, com os privilégios mínimos,
  nunca uma conta pessoal ou de administrador.
- Não escreva a password no chat do assistente: fica apenas na
  configuração local.

## Reportar um problema de segurança

Contacte o suporte Officegest em https://help.officegest.com. Não abra uma
issue pública com detalhes de uma vulnerabilidade.
