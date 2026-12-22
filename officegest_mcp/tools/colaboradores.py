"""Tools MCP para os colaboradores (`entities/employees`). Mudanças de
acessos (grupo de permissões, login, password) simulam por omissão; os
contactos pessoais não se alteram pela API. Inclui os grupos de permissões
(`tables/privileges`).
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import mesclar_extra, nao_encontrado, simular_escrita
from ..errors import OfficegestNotFoundError
from ._shared import acrescentar_filtros, parametros_pagina

# Campos que dão ou mudam o acesso ao Officegest (o grupo 1 é "Full
# Administrator"): alterá-los simula sem `confirm=True`. Ligar
# "force_password_change" termina as sessões do colaborador e revoga todos
# os tokens da API dele (incluindo os deste servidor, se for o mesmo
# utilizador).
_CAMPOS_ACESSO = ("permissions_group", "login", "password", "force_password_change")
# A API recusa (403) mudar o email ou o telemóvel de um colaborador: só a
# aplicação web, num dispositivo de confiança, o pode fazer.
_CAMPOS_CONTACTO = ("email", "email_2", "email_3", "mobile_phone", "cellphone")

# Códigos especiais de um grupo de permissões.
_PERMISSAO_TOTAL = "all"
_SEM_PERMISSOES = "none"
_MAX_PERMISSOES_RESPOSTA = 500


def _codigos_permissao(codigos: list[str] | None, nome: str) -> list[str]:
    """Códigos sem espaços nem repetições, pela ordem recebida."""
    limpos = list(dict.fromkeys(str(codigo).strip() for codigo in codigos or []))
    if "" in limpos:
        raise ValueError(f"{nome} tem um código de permissão vazio.")
    return limpos


def _aviso_permissoes(codigos: list[str]) -> dict[str, Any]:
    if _PERMISSAO_TOTAL not in codigos:
        if _SEM_PERMISSOES not in codigos:
            return {}
        return {
            "aviso_sem_acesso": (
                'O código "none" bloqueia todos os acessos do grupo, mesmo que ele tenha '
                "outras permissões."
            )
        }
    return {
        "aviso_acesso_total": (
            'O código "all" dá acesso total ao Officegest (administrador). Confirma com o '
            "utilizador que é mesmo isso que quer."
        )
    }


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def procurar_colaboradores(
        nome: str | None = None,
        ativo: bool | None = None,
        pesquisa: str | None = None,
        filtros: dict[str, dict[str, Any]] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Pesquisa colaboradores — funcionários da empresa, incluindo
        mecânicos e utilizadores do Officegest (`GET /entities/employees`).
        Para só os mecânicos da oficina, usa `listar_mecanicos`; para
        vendedores, `procurar_comerciais`. A lista inclui também linhas
        de produção/departamentos com nome "N - Secção" (ex. "1 - Chapa
        e Pintura"), não só pessoas.

        Args:
            nome: filtra por nome; correspondência parcial (ex. um
                primeiro nome encontra o nome completo).
            ativo: True só ativos, False só inativos; omitido devolve
                ambos.
            pesquisa: texto livre (contém) no nome, email, login e
                telefones.
            filtros: {campo: {operador: valor}}, ex. `{"department_id":
                {"eq": 1}}`. Operadores: eq, neq, gt, gte, lt, lte, like, ct
                (contém), nlike, sw, ew, in, nin (lista). Campos: name,
                email, city, postal_code, phone, mobile_phone,
                department_id, team_code, warehouse_id, permissions_group,
                created_at; active, web_active, show_on_workshop_agenda: eq,
                neq.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "colaboradores": lista de {"id" (ID interno; é o
            `employee_id`/`id_mecanico` das outras tools), "name",
            "email", "login", "active", "permissions_group",
            "department_id"}. "pagina", "por_pagina", "tem_mais".

        Erros:
            422 se um campo ou operador de `filtros` não for aceite.
        """
        params: dict[str, Any] = {}
        if nome is not None:
            params["name"] = nome
        if ativo is not None:
            params["active"] = ativo
        if pesquisa is not None:
            params["search"] = pesquisa
        acrescentar_filtros(params, filtros)
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/entities/employees", params=params)
        meta = response.get("meta", {})
        return {
            "colaboradores": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_colaborador(id_colaborador: int) -> dict[str, Any]:
        """Obtém a ficha de um colaborador (funcionário) pelo ID interno
        (`GET /entities/employees/{id}`). Para pesquisar por nome, usa
        `procurar_colaboradores`.

        Args:
            id_colaborador: ID interno do colaborador (campo "id" de
                `procurar_colaboradores`; é o mesmo valor que
                `employee_id`/`id_mecanico` noutras tools).

        Returns:
            O colaborador, com os mesmos campos de `procurar_colaboradores`.

        Erros:
            404 se não existir colaborador com esse ID.
        """
        try:
            response = await client.get(f"/entities/employees/{id_colaborador}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe nenhum colaborador com o ID {id_colaborador} "
                    "no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_contactos_colaborador(
        id_colaborador: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os meios de contacto (telefones, emails) do próprio
        colaborador (`GET /entities/employees/{id}/contacts`). Não é o
        domínio Contactos (pessoas de contacto genéricas): para esse,
        usa `procurar_contactos`.

        Args:
            id_colaborador: ID interno do colaborador (campo "id" de
                `procurar_colaboradores`).
            limit: máximo de resultados por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            "contactos": lista de {"id", "contact_type" (ex. "email",
            "mobile"), "contact" (o valor), "preferential" (bool),
            "is_billing"/"is_commercial"/"is_technical"/"is_whatsapp"/
            "is_salary" (categorias), "send_email"}; "pagina", "por_pagina",
            "tem_mais".
        """
        response = await client.get(
            f"/entities/employees/{id_colaborador}/contacts",
            params=parametros_pagina(limit, page),
        )
        meta = response.get("meta", {})
        return {
            "contactos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_campos_extra_colaborador(
        id_colaborador: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os campos extra (personalizados) definidos para
        colaboradores, com o valor preenchido neste colaborador (`GET
        /entities/employees/{id}/extra-fields`).

        Args:
            id_colaborador: ID interno do colaborador (campo "id" de
                `procurar_colaboradores`).
            limit: máximo de campos por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            "campos": lista no formato de `listar_campos_extra_cliente`;
            "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            f"/entities/employees/{id_colaborador}/extra-fields",
            params=parametros_pagina(limit, page),
        )
        meta = response.get("meta", {})
        return {
            "campos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def criar_colaborador(
        nome: str,
        email: str,
        morada: str,
        codigo_postal: str,
        cidade: str,
        id_grupo_permissoes: int,
        pais: str = "PT",
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria um colaborador — funcionário da empresa, que pode ser
        mecânico e/ou utilizador do Officegest (`POST /entities/employees`).
        Para um vendedor/agente comercial, usa `criar_comercial`. Todos
        os parâmetros sem omissão são obrigatórios na API.

        O grupo de permissões define o que o colaborador pode fazer no
        Officegest, e a API aceita qualquer número sem verificar se o
        grupo existe: confirma sempre o valor em `listar_tabela_apoio(tabela="grupos_permissao")`
        antes de criar. Sem "login" em `extra`, a API usa o email como
        login. Criar um colaborador dá-lhe acesso ao Officegest e a API não
        o elimina: por omissão (`confirm=False`) só simula; mostra o nome, o
        login e o grupo ao utilizador e só depois repete com `confirm=True`.

        Args:
            nome: nome do colaborador.
            email: email do colaborador; é também o login por omissão.
            morada: morada (campo "address").
            codigo_postal: código postal (ex. "4000-001").
            cidade: cidade.
            id_grupo_permissoes: ID do grupo de permissões (campo
                "permissions_group"; campo "id" de
                `listar_tabela_apoio(tabela="grupos_permissao")`, ex. 1 = "Full Administrator").
                Não é validado pela API.
            pais: código de país; omissão "PT". Para outro país, obtém o
                código em `listar_tabela_apoio(tabela="paises")` (nem sempre é ISO alfa-2).
            extra: campos opcionais, com os nomes da API (ex. "login",
                "department_id", "warehouses_access").
            confirm: `False` (omissão) só simula; `True` cria o colaborador.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido". Com `confirm=True`: o
            colaborador criado, incluindo o "id" atribuído.

        Erros:
            422 se faltar um campo obrigatório.
        """
        dados: dict[str, Any] = {
            "name": nome,
            "email": email,
            "address": morada,
            "postal_code": codigo_postal,
            "city": cidade,
            "country_code": pais,
            "permissions_group": id_grupo_permissoes,
        }
        mesclar_extra(dados, extra)
        if not confirm:
            return simular_escrita(
                f"criar o colaborador '{nome}' (login '{dados.get('login') or email}') "
                f"com o grupo de permissões {id_grupo_permissoes}",
                "POST",
                "/entities/employees",
                dados,
            )

        response = await client.post("/entities/employees", json=dados)
        return (response or {}).get("data", {})

    @mcp.tool()
    async def atualizar_colaborador(
        id_colaborador: int,
        extra: dict[str, Any],
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Atualiza parcialmente um colaborador (funcionário) (`PATCH
        /entities/employees/{id}`): só os campos enviados mudam. Para
        desativar, envia `{"active": false}`. Mudar "permissions_group",
        "login", "password" ou "force_password_change" altera o acesso ao
        Officegest: nesse caso, por omissão (`confirm=False`) só simula e
        mostra os valores atuais; as outras alterações aplicam-se logo.
        "force_password_change": true obriga a mudar a password no próximo
        login e revoga já todos os acessos à API desse colaborador. O email
        e o telemóvel não se mudam pela API: só na aplicação Officegest.

        Args:
            id_colaborador: ID interno do colaborador (campo "id" de
                `procurar_colaboradores`).
            extra: campos a alterar, com os nomes da API (ex. "name",
                "address", "active", "permissions_group"; o significado de
                cada um está em `criar_colaborador`). Sem "email",
                "email_2", "email_3", "mobile_phone" nem "cellphone".
            confirm: só conta quando `extra` muda "permissions_group",
                "login", "password" ou "force_password_change": `False`
                (omissão) só simula; `True` altera.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" (com a password
            ocultada) e "registo_atual" ("id", "name", "permissions_group",
            "login", "email", "force_password_change_at" antes da
            alteração). Sem simulação: o colaborador completo, já
            atualizado.

        Erros:
            Erro local, sem chamar a API, se `extra` tiver email ou
            telemóvel. 404 se não existir colaborador com esse ID; 422 se a
            password for fraca (menos de 8 caracteres, com espaços, fácil
            de adivinhar ou já exposta em fugas de dados).
        """
        contactos = [c for c in _CAMPOS_CONTACTO if c in extra]
        if contactos:
            raise ValueError(
                f"A API do Officegest não deixa mudar {', '.join(contactos)} de um "
                "colaborador: o email e o telemóvel só se alteram na aplicação "
                "Officegest, num dispositivo de confiança. Retira estes campos de "
                "`extra` e indica ao utilizador onde os mudar."
            )
        endpoint = f"/entities/employees/{id_colaborador}"
        mensagem_404 = f"Não existe nenhum colaborador com o ID {id_colaborador} no Officegest."
        campos_acesso = [c for c in _CAMPOS_ACESSO if c in extra]
        if campos_acesso and not confirm:
            try:
                atual = (await client.get(endpoint)).get("data") or {}
            except OfficegestNotFoundError as exc:
                raise nao_encontrado(exc, mensagem_404) from exc
            pedido = {k: ("***" if k == "password" else v) for k, v in extra.items()}
            return simular_escrita(
                f"alterar {', '.join(campos_acesso)} do colaborador {id_colaborador}",
                "PATCH",
                endpoint,
                pedido,
                registo_atual={
                    c: atual.get(c)
                    for c in ("id", "name", "permissions_group", "login", "email", "force_password_change_at")
                },
            )
        try:
            response = await client.patch(endpoint, json=extra)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(exc, mensagem_404) from exc

        return (response or {}).get("data", {})

    async def _ler_grupo(id_grupo: int) -> dict[str, Any]:
        try:
            response = await client.get(f"/tables/privileges/{id_grupo}")
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe nenhum grupo de permissões com o ID {id_grupo} no Officegest."
            ) from exc
        return response.get("data") or {}

    @mcp.tool()
    async def obter_grupo_permissoes(id_grupo: int, prefixo: str | None = None) -> dict[str, Any]:
        """Obtém um grupo de permissões e os códigos do que os colaboradores
        dele podem fazer (`GET /tables/privileges/{id}`). Para a lista de grupos
        usa `listar_tabela_apoio(tabela="grupos_permissao")`. Um grupo pode ter
        mais de mil códigos: usa `prefixo` para ver só uma área.

        Args:
            id_grupo: ID do grupo ("id" da lista de grupos).
            prefixo: só os códigos desta área, com tudo o que está abaixo dela
                (ex. "entidades" ou "entidades:prospect").

        Returns:
            "id", "descricao", "total_permissoes" (do grupo todo),
            "permissoes" (códigos por área, ex. "entidades:prospect:delete";
            no máximo 500; "all" = acesso total, "none" = nenhum) e
            "encontradas" (quantas correspondem ao `prefixo`).

        Erros:
            404 se o grupo não existir.
        """
        grupo = await _ler_grupo(id_grupo)
        todas = [str(codigo) for codigo in grupo.get("privs") or []]
        area = (prefixo or "").strip().rstrip(":")
        escolhidas = [c for c in todas if not area or c == area or c.startswith(f"{area}:")]
        return {
            "id": grupo.get("id"),
            "descricao": grupo.get("description"),
            "total_permissoes": len(todas),
            "encontradas": len(escolhidas),
            "permissoes": escolhidas[:_MAX_PERMISSOES_RESPOSTA],
        }

    @mcp.tool()
    async def criar_grupo_permissoes(
        descricao: str, permissoes: list[str], confirm: bool = False
    ) -> dict[str, Any]:
        """Cria um grupo de permissões (`POST /tables/privileges`), para depois
        o dar a colaboradores com `atualizar_colaborador`. A API não apaga
        grupos: por omissão (`confirm=False`) só simula; mostra o nome e as
        permissões ao utilizador e só depois repete com `confirm=True`.

        Args:
            descricao: nome do grupo (3 caracteres ou mais).
            permissoes: códigos a dar, tal como aparecem num grupo existente
                (`obter_grupo_permissoes`), ex. ["entidades",
                "entidades:prospect"]. A API não verifica se um código existe.
                "all" dá acesso total.
            confirm: `False` (omissão) só simula; `True` cria o grupo.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e, se as permissões
            incluírem "all" ou "none", "aviso_acesso_total" ou
            "aviso_sem_acesso". Com `confirm=True`: "id",
            "descricao" e "total_permissoes" do grupo criado.

        Erros:
            ValueError se faltarem permissões ou o nome for curto; 403 se o
            utilizador não puder gerir grupos de permissões.
        """
        nome = descricao.strip()
        if len(nome) < 3:
            raise ValueError("descricao tem de ter pelo menos 3 caracteres.")
        codigos = _codigos_permissao(permissoes, "permissoes")
        if not codigos:
            raise ValueError('Indica pelo menos uma permissão ("none" para um grupo sem acessos).')
        dados = {"description": nome, "privs": codigos}
        if not confirm:
            return simular_escrita(
                f"criar o grupo de permissões '{nome}' com {len(codigos)} permissão(ões)",
                "POST", "/tables/privileges", dados, **_aviso_permissoes(codigos),
            )
        grupo = ((await client.post("/tables/privileges", json=dados)) or {}).get("data") or {}
        return {
            "id": grupo.get("id"),
            "descricao": grupo.get("description"),
            "total_permissoes": len(grupo.get("privs") or []),
        }

    @mcp.tool()
    async def atualizar_grupo_permissoes(
        id_grupo: int,
        descricao: str | None = None,
        adicionar: list[str] | None = None,
        retirar: list[str] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Muda o nome ou as permissões de um grupo (`PATCH
        /tables/privileges/{id}`). Afeta todos os colaboradores do grupo.
        Indica só o que muda: a tool lê as permissões atuais e mantém as
        restantes. Por omissão (`confirm=False`) só simula; mostra o que entra
        e o que sai ao utilizador e só depois repete com `confirm=True`. Para
        mudar o grupo de um só colaborador usa `atualizar_colaborador`.

        Args:
            id_grupo: ID do grupo ("id" de
                `listar_tabela_apoio(tabela="grupos_permissao")`).
            descricao: nome novo (3 caracteres ou mais).
            adicionar: códigos a dar, tal como aparecem num grupo existente
                (`obter_grupo_permissoes`). A API não verifica se um código
                existe. "all" dá acesso total.
            retirar: códigos a tirar. Cada um tira só esse código, não os que
                estão abaixo dele: indica-os todos.
            confirm: `False` (omissão) só simula; `True` altera o grupo.

        Returns:
            "id", "descricao", "adicionadas" e "retiradas" (o que muda de
            facto) e "total_permissoes" (como fica). Na simulação, também
            "simulacao", "aviso" e, se entrar "all" ou "none",
            "aviso_acesso_total" ou "aviso_sem_acesso".

        Erros:
            404 se o grupo não existir. ValueError se nada mudar, se um código
            a retirar não estiver no grupo, ou se o grupo ficasse vazio.
        """
        novas = _codigos_permissao(adicionar, "adicionar")
        a_retirar = _codigos_permissao(retirar, "retirar")
        nome = descricao.strip() if descricao is not None else None
        if nome is not None and len(nome) < 3:
            raise ValueError("descricao tem de ter pelo menos 3 caracteres.")
        if set(novas) & set(a_retirar):
            raise ValueError(
                f"Os mesmos códigos em adicionar e retirar: {sorted(set(novas) & set(a_retirar))}."
            )
        grupo = await _ler_grupo(id_grupo)
        atuais = [str(codigo) for codigo in grupo.get("privs") or []]
        em_falta = [codigo for codigo in a_retirar if codigo not in atuais]
        if em_falta:
            raise ValueError(f"O grupo {id_grupo} não tem estas permissões, para as retirar: {em_falta}.")
        entram = [codigo for codigo in novas if codigo not in atuais]
        if entram and _SEM_PERMISSOES in atuais and _SEM_PERMISSOES not in a_retirar:
            a_retirar.append(_SEM_PERMISSOES)
        finais = [codigo for codigo in atuais if codigo not in a_retirar] + entram
        mudam = bool(entram or a_retirar)
        dados: dict[str, Any] = {}
        if nome is not None and nome != grupo.get("description"):
            dados["description"] = nome
        if mudam:
            if not finais:
                raise ValueError(
                    'O grupo ficava sem permissões. Para lhe tirar todos os acessos, usa adicionar=["none"].'
                )
            # A API substitui a lista inteira: vai sempre completa.
            dados["privs"] = finais
        if not dados:
            raise ValueError(f"Nada a alterar no grupo {id_grupo}: já está assim.")
        resumo = {
            "id": id_grupo,
            "descricao": dados.get("description", grupo.get("description")),
            "adicionadas": entram,
            "retiradas": a_retirar,
            "total_permissoes": len(finais),
        }
        if not confirm:
            return {
                "simulacao": True,
                "aviso": (
                    "Nenhuma alteração foi feita. Isto é uma simulação de: alterar o grupo de "
                    f"permissões {id_grupo} ('{grupo.get('description')}'), que afeta todos os "
                    "colaboradores dele. Mostra-a ao utilizador e só depois repete com confirm=True."
                ),
                **resumo,
                **_aviso_permissoes(entram),
            }
        await client.patch(f"/tables/privileges/{id_grupo}", json=dados)
        return resumo
