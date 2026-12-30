"""Tools MCP de utilitários (`utils`): dados da empresa, licença, email e
SMS, dashboard, notícias, POS, variáveis de decisão e perfil do utilizador.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from .. import audit
from ..client import OfficegestClient
from ._shared import (
    executar_eliminacao,
    registar_tools_eliminacao,
    simular_escrita,
)

# Campos do perfil que a API deixa mudar; emails e telemóvel só se mudam na
# aplicação web, numa sessão iniciada num dispositivo confiável.
_CAMPOS_PERFIL = (
    "name", "short_name", "address", "postal_code", "city", "country_code", "phone", "phone2",
)
_FOTO_MAX_BYTES = 110_000
_TIPOS_FOTO = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif"}


def _mascarar(destinatario: str) -> str:
    """Destinatário para a auditoria sem o expor por inteiro: "jo***@empresa.pt",
    "***789"."""
    if "@" in destinatario:
        nome, dominio = destinatario.split("@", 1)
        return f"{nome[:2]}***@{dominio}"
    return f"***{destinatario[-3:]}"


def _corpo_dashboard(
    principais: list[list[str]] | None,
    barra_lateral: list[list[str]] | None,
    definicoes: dict[str, dict[str, Any]] | None,
) -> dict[str, Any]:
    if principais is None and barra_lateral is None and definicoes is None:
        raise ValueError(
            "Indica pelo menos uma das colunas (linhas_principais, "
            "linhas_barra_lateral) ou definicoes."
        )
    dados: dict[str, Any] = {}
    if principais is not None:
        dados["main"] = [{"cells": linha} for linha in principais]
    if barra_lateral is not None:
        dados["rail"] = [{"cells": linha} for linha in barra_lateral]
    if definicoes is not None:
        dados["settings"] = definicoes
    return dados


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def obter_dados_empresa() -> dict[str, Any]:
        """Dados da própria empresa deste tenant — nome, morada,
        contactos, NIF e coordenadas (`GET /utils/company`); não de um
        cliente ou fornecedor. Para o logótipo, usa
        `obter_logotipo_empresa`; para a licença e os módulos ativos,
        `obter_licenca`.

        Returns:
            Objeto com "name", "address", "city", "zip", "country",
            "phone", "email", "tax_id", "lat", "lng".
        """
        response = await client.get("/utils/company")
        return response.get("data", {})

    @mcp.tool()
    async def obter_logotipo_empresa() -> dict[str, Any]:
        """Logótipo da própria empresa deste tenant (`GET
        /utils/company/logo`), para incluir a marca em documentos ou
        relatórios gerados fora do Officegest. Sem logótipo configurado,
        a API devolve `[]`. Para os restantes dados da empresa, usa
        `obter_dados_empresa`.

        Returns:
            {"logotipo": conteúdo devolvido pela API}.
        """
        response = await client.get("/utils/company/logo")
        return {"logotipo": response.get("data")}

    @mcp.tool()
    async def obter_parametros_empresa() -> dict[str, Any]:
        """Valores por omissão gerais do tenant num dicionário simples
        (`GET /utils/parameters`): tipos de documento por omissão
        (encomenda, orçamento, nota de crédito), moeda e país, armazém e
        caixa/banco por omissão. Para a configuração completa agrupada
        por módulo e tópico, usa `obter_parametros`; para agenda/CRM,
        `obter_parametros_crm`; para agenda/OS da oficina,
        `obter_parametros_oficina`.

        Returns:
            {"parametros": {chave: valor}}, ex. "documenttype_order",
            "documenttype_budget", "documenttype_creditnote",
            "defaultcurrencycode", "countrydefaultcode", "defaultstore",
            "cashnumberbase", "defaultbankcode", "defaultcashbankcode",
            "salefinalclient", "gdpr_regulation_type",
            "appmobile_workshop_status". As chaves variam por tenant.
        """
        response = await client.get("/utils/parameters")
        return {"parametros": response.get("data", {})}

    @mcp.tool()
    async def obter_licenca() -> dict[str, Any]:
        """Estado da licença Officegest e módulos ativos do tenant (`GET
        /utils/license`) — consulta-a para saber que módulos existem
        antes de usar tools desse módulo, em vez de descobrir por erros
        403/404. Para os lugares da licença ocupados, usa
        `listar_sessoes_ativas`. A tool remove o bloco interno "ogfields"
        (infraestrutura do servidor) da resposta.

        Returns:
            {"valid", "active", "status", "product_name", "client_name",
            "client_vat", "modulos_ativos" (ex. {"CRM": true, "STOCKS":
            true, ...}), "limite_pedidos_minuto" e "limite_pedidos_mes"
            (limites de pedidos à API desta licença, não o que resta; null
            se a versão da API não os indicar)}.
        """
        response = await client.get("/utils/license")
        data = response.get("data", {})
        return {
            "valid": data.get("valid"),
            "active": data.get("active"),
            "status": data.get("status"),
            "product_name": data.get("product_name"),
            "client_name": data.get("client_name"),
            "client_vat": data.get("client_vat"),
            "modulos_ativos": data.get("configoptions"),
            "limite_pedidos_minuto": data.get("rate_limit_per_minute"),
            "limite_pedidos_mes": data.get("rate_limit_per_month"),
        }

    @mcp.tool()
    async def enviar_email(
        destinatario: str | list[str],
        assunto: str,
        conteudo: str,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Envia um email real através do Officegest (`POST
        /utils/send-email`). Efeito irreversível fora do Officegest. Por
        omissão (`confirm=False`) só simula: mostra destinatário, assunto e
        conteúdo ao utilizador e só depois repete com `confirm=True`. A API
        responde com sucesso mesmo quando o envio falha (não tem resposta de
        erro): não garantas ao utilizador que o email chegou. Para SMS, usa
        `enviar_sms`, que dá 422 quando o envio falha.

        Args:
            destinatario: endereço de email do destinatário, ou lista de
                endereços.
            assunto: assunto do email.
            conteudo: corpo do email.
            confirm: `False` (omissão) só simula; `True` envia o email.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`: o
            conteúdo de "data" da resposta da API (formato de sucesso não
            documentado).

        Erros:
            `ValueError` se a lista de destinatários vier vazia. 422 se faltar um campo obrigatório.
        """
        destinatarios = [destinatario] if isinstance(destinatario, str) else list(destinatario)
        if not destinatarios:
            raise ValueError("Indica pelo menos um destinatário.")
        dados: dict[str, Any] = {
            "to": destinatario if isinstance(destinatario, str) else destinatarios,
            "subject": assunto,
            "content": conteudo,
        }
        if not confirm:
            return simular_escrita(
                f"enviar um email a {', '.join(destinatarios)}", "POST", "/utils/send-email", dados
            )
        response = await client.post("/utils/send-email", json=dados)
        detalhe: dict[str, Any] = {
            "destinatario": ", ".join(_mascarar(d) for d in destinatarios),
            "caracteres": len(conteudo),
        }
        audit.registar("enviar_email", utilizador_id=client.user_id, detalhe=detalhe)
        return (response or {}).get("data", {})

    @mcp.tool()
    async def enviar_sms(
        telemovel: str,
        mensagem: str,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Envia um SMS real através do Officegest (`POST
        /utils/send-sms`). Efeito irreversível fora do Officegest. Por
        omissão (`confirm=False`) só simula: mostra o número e o texto ao
        utilizador e só depois repete com `confirm=True`. Para email, usa
        `enviar_email`.

        Args:
            telemovel: número de telemóvel do destinatário.
            mensagem: texto do SMS.
            confirm: `False` (omissão) só simula; `True` envia o SMS.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`: o
            conteúdo de "data" da resposta da API (formato de sucesso não
            documentado).

        Erros:
            422 se faltar um campo obrigatório ou se o envio falhar ("Could not
            send sms").
        """
        dados = {"mobile_phone": telemovel, "sms_text": mensagem}
        if not confirm:
            return simular_escrita(
                f"enviar um SMS para {telemovel}", "POST", "/utils/send-sms", dados
            )
        response = await client.post("/utils/send-sms", json=dados)
        audit.registar(
            "enviar_sms",
            utilizador_id=client.user_id,
            detalhe={"destinatario": _mascarar(telemovel), "caracteres": len(mensagem)},
        )
        return (response or {}).get("data", {})

    @mcp.tool()
    async def listar_novidades() -> dict[str, Any]:
        """Feed de notificações/novidades da aplicação Officegest para o
        utilizador autenticado (`GET /news/home`). Pode vir vazio; os
        campos de cada item não estão documentados.

        Returns:
            {"novidades": lista de itens, tal como devolvidos pela API}.
        """
        response = await client.get("/news/home")
        return {"novidades": response.get("data", [])}

    @mcp.tool()
    async def listar_widgets_dashboard(id_colaborador: int | None = None) -> dict[str, Any]:
        """Catálogo de widgets disponíveis para o dashboard inicial da
        aplicação Officegest (`GET /dashboards/widgets`). Consulta-o
        antes de `atualizar_dashboard`, para usar ids válidos. Não
        devolve valores de negócio: para isso, usa as tools `resumo_*` e
        `relatorio_*`.

        Args:
            id_colaborador: ID do colaborador (ver
                `procurar_colaboradores`) cujos módulos e privilégios
                decidem o catálogo; omitido = o utilizador autenticado.

        Returns:
            {"widgets": [{"id" (ex. "sales.top_customers",
            "workshop.vehicles_in_park_by_status", "news"), "title",
            "module" (ex. "VENDAS", "OFICINAS"; `None` em widgets sem
            módulo)}]}.

        Erros:
            404 se o colaborador não existir.
        """
        params = {} if id_colaborador is None else {"employee": id_colaborador}
        response = await client.get("/dashboards/widgets", params=params)
        return {"widgets": response.get("data", [])}

    @mcp.tool()
    async def obter_dashboard(id_colaborador: int | None = None) -> dict[str, Any]:
        """Layout do dashboard inicial — que widgets aparecem e onde — de
        um colaborador (`GET /dashboards/{id}`) ou, sem colaborador, o
        dashboard por omissão da empresa, herdado por quem não tem layout
        próprio (`GET /dashboards`). Não devolve valores de negócio: para
        isso, usa as tools `resumo_*` e `relatorio_*`. Para alterar, usa
        `atualizar_dashboard` ou `atualizar_dashboard_empresa`.

        Args:
            id_colaborador: ID do colaborador (ver
                `procurar_colaboradores`); omitido = dashboard por omissão
                da empresa.

        Returns:
            {"main", "rail", "settings" (definições de cada widget)} e,
            com colaborador, "employee" e "source" ("default" = herda o
            da empresa; "user" = tem layout próprio). `main`/`rail` são
            listas de linhas `{"cells": [...]}` com 1 a 3 ids de widget.
        """
        path = "/dashboards" if id_colaborador is None else f"/dashboards/{id_colaborador}"
        response = await client.get(path)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_dashboard(
        id_colaborador: int,
        linhas_principais: list[list[str]] | None = None,
        linhas_barra_lateral: list[list[str]] | None = None,
        definicoes: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Define o layout do dashboard inicial de um colaborador (`PATCH
        /dashboards/{id}`): cada coluna indicada é substituída por
        inteiro, não acrescentada. Só afeta esse colaborador; para o
        dashboard por omissão da empresa, usa `atualizar_dashboard_empresa`.
        Lê o layout atual com `obter_dashboard` e os ids válidos com
        `listar_widgets_dashboard`.

        Args:
            id_colaborador: ID do colaborador a atualizar (ver
                `procurar_colaboradores`).
            linhas_principais: layout completo da coluna principal: lista
                de linhas, cada uma com 1 a 3 ids de widget, ex.
                `[["sales.top_customers"], ["news", "licensing"]]`.
                Omitida = não altera. Indica pelo menos uma das colunas.
            linhas_barra_lateral: layout completo da barra lateral, mesmo
                formato. Omitida = não altera.
            definicoes: definições de cada widget, por id de colocação,
                ex. `{"sales.sales_by_day": {"days": 7}}`; substituem todas
                as definições atuais. Omitidas = não altera.

        Returns:
            O dashboard atualizado, mesmo formato de `obter_dashboard`.

        Erros:
            `ValueError` se não indicares nenhuma das colunas nem
            `definicoes`.
        """
        dados = _corpo_dashboard(linhas_principais, linhas_barra_lateral, definicoes)
        response = await client.patch(f"/dashboards/{id_colaborador}", json=dados)
        return (response or {}).get("data", {})

    @mcp.tool()
    async def atualizar_dashboard_empresa(
        linhas_principais: list[list[str]] | None = None,
        linhas_barra_lateral: list[list[str]] | None = None,
        definicoes: dict[str, dict[str, Any]] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Define o dashboard inicial por omissão da empresa, o que herdam
        todos os colaboradores sem layout próprio (`PATCH /dashboards`):
        cada coluna indicada é substituída por inteiro. Afeta muitos
        utilizadores, por isso por omissão (`confirm=False`) só simula e
        mostra o dashboard atual; só depois repete com `confirm=True`. Para
        um só colaborador, usa `atualizar_dashboard`; ids válidos em
        `listar_widgets_dashboard`.

        Args:
            linhas_principais: layout completo da coluna principal: lista
                de linhas, cada uma com 1 a 3 ids de widget, ex.
                `[["sales.top_customers"], ["news", "licensing"]]`; uma
                cópia adicional do mesmo widget leva o sufixo "#n", com n a
                partir de 2. Omitida = não altera.
            linhas_barra_lateral: layout completo da barra lateral, uma só
                id por linha. Omitida = não altera.
            definicoes: definições de cada widget, por id de colocação,
                ex. `{"sales.sales_by_day": {"days": 7}}`; substituem todas
                as definições da empresa. Omitidas = não altera.
            confirm: `False` (omissão) só simula; `True` grava.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "dashboard_atual".
            Com `confirm=True`: o dashboard gravado, formato de
            `obter_dashboard`.

        Erros:
            `ValueError` se não indicares nenhuma das colunas nem
            `definicoes`. 422 se um widget estiver repetido.
        """
        dados = _corpo_dashboard(linhas_principais, linhas_barra_lateral, definicoes)
        if not confirm:
            atual = (await client.get("/dashboards")).get("data", {})
            return simular_escrita(
                "substituir o dashboard por omissão da empresa", "PATCH", "/dashboards", dados,
                dashboard_atual=atual,
            )
        response = await client.patch("/dashboards", json=dados)
        audit.registar(
            "atualizar_dashboard_empresa",
            utilizador_id=client.user_id,
            detalhe={"campos": sorted(dados)},
        )
        return (response or {}).get("data", {})

    @mcp.tool()
    async def obter_pos_empresa(
        elemento: Literal["configuracao", "logotipo", "codigo_qr"] = "configuracao",
    ) -> dict[str, Any]:
        """Dados do POS móvel da empresa: a configuração (`GET
        /utils/company/pos`), o logótipo do POS (`GET
        /utils/company/logo-pos`) ou o código QR do POS (`GET
        /utils/company/qrcode-pos`), as imagens em Base64. Exige o módulo
        POSMOBILE. Para o logótipo geral da empresa, usa
        `obter_logotipo_empresa`.

        Args:
            elemento: "configuracao" (omissão), "logotipo" ou "codigo_qr".

        Returns:
            {"elemento", "dados" (configuração ou imagem, tal como a API
            os devolve)}.

        Erros:
            403 se a empresa não tiver o módulo POSMOBILE.
        """
        rota = {
            "configuracao": "/utils/company/pos",
            "logotipo": "/utils/company/logo-pos",
            "codigo_qr": "/utils/company/qrcode-pos",
        }[elemento]
        response = await client.get(rota)
        return {"elemento": elemento, "dados": response.get("data")}

    @mcp.tool()
    async def obter_variaveis_decisao(telefone: str | None = None) -> dict[str, Any]:
        """Variáveis de decisão de um contacto pelo número de telefone
        (`GET /utils/decision-variables`) — dados de negócio como
        classificação, plafond, dívida, última compra ou próxima marcação —
        ou, sem telefone, todas as variáveis e o rótulo de cada uma (`GET
        /utils/decision-variables-bulk`). Para a ficha completa de um
        cliente, usa `obter_cliente`.

        Args:
            telefone: número de telefone do contacto (ex. "912345678");
                omitido = todas as variáveis.

        Returns:
            {"variaveis": lista de variáveis (vazia se o número não tiver
            nenhuma)} e, sem telefone, "nomes" ({chave: rótulo}).
        """
        if telefone is not None:
            response = await client.get("/utils/decision-variables", params={"phone": telefone})
            return {"variaveis": response.get("data", [])}
        dados = (await client.get("/utils/decision-variables-bulk")).get("data", {})
        return {"variaveis": dados.get("decision_variables", []), "nomes": dados.get("names", {})}

    @mcp.tool()
    async def obter_parametros(
        modulos: list[
            Literal[
                "general",
                "sales",
                "purchases",
                "stocks",
                "crm",
                "workshop",
                "accounting",
                "hr",
                "ams",
                "dms",
                "wms",
                "tickets",
                "subscriptions",
                "contracts",
                "social",
                "marketplaces",
                "ai",
                "payments",
                "integrations",
                "hotel",
                "retail",
                "pwm",
                "mms",
                "verticals",
                "banks",
            ]
        ]
        | None = None,
        topico: str | None = None,
    ) -> dict[str, Any]:
        """Configuração completa do tenant, de todos os módulos, agrupada
        por módulo e por tópico (`GET /parameters`) — regras de negócio
        como margem e IVA por omissão, colunas das linhas de documento e
        regras de stock; usa-a em vez de assumir valores. Só leitura;
        parâmetros secretos vêm mascarados. Para os valores por omissão
        gerais num dicionário simples, usa `obter_parametros_empresa`;
        para agenda/CRM, `obter_parametros_crm`; para agenda/OS da
        oficina, `obter_parametros_oficina`.

        Args:
            modulos: restringe a um ou mais módulos, ex. ["sales",
                "stocks"]; omitido = todos os do tenant. Um módulo sem
                acesso no tenant não vem na resposta.
            topico: restringe a um ou mais tópicos dentro de cada módulo,
                separados por vírgula (ex. "documents", "pricing,defaults").

        Returns:
            {módulo: {tópico: {parâmetro: valor}}}, ex. `{"sales":
            {"documents": {...}}}`.
        """
        params: dict[str, Any] = {}
        if modulos:
            params["module"] = ",".join(modulos)
        if topico is not None:
            params["topic"] = topico
        response = await client.get("/parameters", params=params)
        return response.get("data", {})

    @mcp.tool()
    async def listar_sessoes_ativas() -> dict[str, Any]:
        """Utilizadores com sessão ativa no Officegest e lugares da
        licença ocupados e máximos (`GET /sessions`) — para "quem está
        ligado" ou "quantas licenças estão em uso". Para o estado da
        licença e os módulos ativos, usa `obter_licenca`. A tool remove
        `session_id`, `ip` e `avatar_url` da resposta.

        Returns:
            {"online_users", "busy_slots", "max_users" (lugares da
            licença), "sessoes": [{"user_id", "name", "panel",
            "chat_active", "started_at"/"last_action_at" (só com o
            privilégio `outros:forcelogout`)}]}.
        """
        response = await client.get("/sessions")
        data = response.get("data", {})
        sessoes = [
            {k: v for k, v in s.items() if k not in ("session_id", "ip", "avatar_url")}
            for s in data.get("sessions", [])
        ]
        return {
            "online_users": data.get("online_users"),
            "busy_slots": data.get("busy_slots"),
            "max_users": data.get("max_users"),
            "sessoes": sessoes,
        }

    @mcp.tool()
    async def obter_perfil() -> dict[str, Any]:
        """Dados de contacto do utilizador com que o MCP está ligado (`GET
        /profile`): nome, morada, telefones, emails e se tem foto. Para "quem
        sou eu no Officegest?" ou antes de `atualizar_perfil`.

        Returns:
            {"id", "name", "short_name", "address", "postal_code", "city",
            "country_code", "phone", "phone2", "mobile_phone", "email",
            "email_2", "email_3", "has_photo", "avatar_url"}.
        """
        response = await client.get("/profile")
        return response.get("data", {}) if isinstance(response, dict) else {}

    @mcp.tool()
    async def atualizar_perfil(
        nome: str | None = None,
        nome_abreviado: str | None = None,
        morada: str | None = None,
        codigo_postal: str | None = None,
        localidade: str | None = None,
        codigo_pais: str | None = None,
        telefone: str | None = None,
        telefone2: str | None = None,
    ) -> dict[str, Any]:
        """Altera os dados do próprio utilizador (`PATCH /profile`): nome,
        morada, código postal, localidade, país e telefones fixos. Os emails e
        o telemóvel não se mudam pela API: só na aplicação web, numa sessão
        iniciada num dispositivo confiável. A palavra-passe também não.

        Args:
            nome: nome completo.
            nome_abreviado: nome abreviado.
            morada: morada.
            codigo_postal: código postal.
            localidade: localidade.
            codigo_pais: país, código ISO de 2 letras (ex. "PT").
            telefone: telefone.
            telefone2: segundo telefone.

        Returns:
            O perfil atualizado (mesmos campos de `obter_perfil`).

        Erros:
            422 se o país não for um código ISO conhecido. ValueError se não
            houver nada para alterar.
        """
        valores = (nome, nome_abreviado, morada, codigo_postal, localidade, codigo_pais, telefone, telefone2)
        dados = {c: v for c, v in zip(_CAMPOS_PERFIL, valores, strict=True) if v is not None}
        if not dados:
            raise ValueError(
                "Indica pelo menos um campo a alterar. Emails e telemóvel só se mudam na "
                "aplicação web, numa sessão iniciada num dispositivo confiável."
            )
        response = await client.patch("/profile", json=dados)
        return response.get("data", {}) if isinstance(response, dict) else {}

    @mcp.tool()
    async def atualizar_foto_perfil(conteudo_base64: str, nome_ficheiro: str = "foto") -> dict[str, Any]:
        """Carrega ou substitui a foto do próprio utilizador (`POST
        /profile/photo`). JPG, PNG ou GIF até 110000 bytes. Retira-se com
        `eliminar_foto_perfil`.

        Args:
            conteudo_base64: a imagem em base64, com ou sem o prefixo
                "data:image/...;base64,".
            nome_ficheiro: nome do ficheiro (a extensão é acrescentada).

        Returns:
            O perfil atualizado ("has_photo" true, "avatar_url").

        Erros:
            ValueError se o base64 for inválido, a imagem não for JPG/PNG/GIF
            ou passar de 110000 bytes. 422 se a API recusar o ficheiro.
        """
        texto = conteudo_base64.strip()
        if texto.startswith("data:") and "," in texto:
            texto = texto.split(",", 1)[1]
        try:
            conteudo = base64.b64decode(texto, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("'conteudo_base64' não é base64 válido.") from exc
        tipo = next((t for assinatura, t in _TIPOS_FOTO.items() if conteudo.startswith(assinatura)), None)
        if tipo is None:
            raise ValueError("A foto tem de ser JPG, PNG ou GIF.")
        if len(conteudo) > _FOTO_MAX_BYTES:
            raise ValueError(f"A foto tem {len(conteudo)} bytes; o máximo é {_FOTO_MAX_BYTES}.")
        extensao = tipo.split("/")[1].replace("jpeg", "jpg")
        nome = f"{nome_ficheiro.rsplit('.', 1)[0] or 'foto'}.{extensao}"
        response = await client.post("/profile/photo", files={"file": (nome, conteudo, tipo)})
        return response.get("data", {}) if isinstance(response, dict) else {}

    async def eliminar_foto_perfil(confirm: bool = False) -> dict[str, Any]:
        """Retira a foto do próprio utilizador (`DELETE /profile/photo`).

        Por omissão (`confirm=False`) só simula; passa `confirm=True` para
        retirar.

        Args:
            confirm: `False` (omissão) só simula; `True` retira a sério.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`:
            {"eliminado": true}.
        """
        return await executar_eliminacao(
            client, acao="eliminar_foto_perfil", endpoint="/profile/photo",
            descricao="retirar a foto do perfil do utilizador", confirm=confirm,
        )

    registar_tools_eliminacao(mcp, client, eliminar_foto_perfil)
