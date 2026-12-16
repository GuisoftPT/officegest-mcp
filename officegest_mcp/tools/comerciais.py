"""Tools MCP para os comerciais (`entities/sellers`): vendedores e agentes
comerciais, distintos de clientes, fornecedores, colaboradores e prospects.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import (
    executar_eliminacao,
    mesclar_extra,
    obter_ou_404,
    registar_tools_eliminacao,
)
from ..errors import OfficegestNotFoundError
from ._shared import acrescentar_filtros, parametros_pagina


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def procurar_comerciais(
        nome: str | None = None,
        ativo: bool | None = None,
        pesquisa: str | None = None,
        filtros: dict[str, dict[str, Any]] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Pesquisa comerciais — vendedores/agentes comerciais a quem se
        atribuem vendas e zonas (`GET /entities/sellers`). Não são
        funcionários em geral (usa `procurar_colaboradores`) nem clientes
        ou leads (`procurar_clientes`, `procurar_prospects`).

        Args:
            nome: filtra por nome; correspondência parcial (ex. um
                primeiro nome encontra o nome completo).
            ativo: True só ativos, False só inativos; omitido devolve
                ambos.
            pesquisa: texto livre (contém) no nome, email, NIF e telefones.
            filtros: {campo: {operador: valor}}, ex. `{"tax_number": {"eq":
                "123456789"}}`. Operadores: eq, neq, gt, gte, lt, lte, like,
                ct (contém), nlike, sw, ew, in, nin (lista). Campos: name,
                email, tax_number, locale, postal_code, phone, cellphone,
                team_code, classification_code, campaign_code,
                commission_type_code, created_at; active: eq, neq.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "comerciais": lista de {"id" (ID interno do comercial, usado
            nas outras tools de comercial), "name", "email", "locale"
            (zona/localidade), "tax_number" (NIF; nome diferente do
            "tax_id" de outras entidades), "active"}. "pagina",
            "por_pagina", "tem_mais".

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

        response = await client.get("/entities/sellers", params=params)
        meta = response.get("meta", {})
        return {
            "comerciais": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_comercial(id_comercial: int) -> dict[str, Any]:
        """Obtém a ficha de um comercial (vendedor/agente) pelo ID
        interno (`GET /entities/sellers/{id}`). Para pesquisar por nome,
        usa `procurar_comerciais`.

        Args:
            id_comercial: ID interno do comercial (campo "id" de
                `procurar_comerciais`).

        Returns:
            O comercial, com os mesmos campos de `procurar_comerciais`.

        Erros:
            404 se não existir comercial com esse ID.
        """
        try:
            response = await client.get(f"/entities/sellers/{id_comercial}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum comercial com o ID {id_comercial} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_comercial(
        nome: str,
        morada: str,
        codigo_postal: str,
        email: str,
        localidade: str,
        pais: str = "PT",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um comercial — vendedor/agente comercial (`POST
        /entities/sellers`). Para um funcionário que não vende, usa
        `criar_colaborador`. Todos os parâmetros sem omissão são
        obrigatórios na API; NIF e cidade são opcionais aqui.

        Args:
            nome: nome do comercial.
            morada: morada (campo "address").
            codigo_postal: código postal (ex. "4000-001").
            email: email, no máximo 30 caracteres (422 se exceder).
            localidade: zona/localidade do comercial em texto livre (campo
                "locale"; ex. "Zona Norte"); não é um código de idioma.
            pais: código de país; omissão "PT" (ver `listar_tabela_apoio(tabela="paises")`).
            extra: campos opcionais, com os nomes da API. O NIF vai em
                "tax_number" (não "tax_id"); a API valida o dígito de
                controlo (422 "Invalid tax_number").

        Returns:
            O comercial criado, incluindo o "id" atribuído.

        Erros:
            422 se faltar um campo obrigatório, se `email` exceder 30
            caracteres ou se o NIF for inválido.
        """
        dados: dict[str, Any] = {
            "name": nome,
            "address": morada,
            "postal_code": codigo_postal,
            "country_code": pais,
            "email": email,
            "locale": localidade,
        }
        mesclar_extra(dados, extra)

        response = await client.post("/entities/sellers", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_comercial(
        id_comercial: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Atualiza parcialmente um comercial (vendedor/agente) (`PATCH
        /entities/sellers/{id}`): só os campos enviados mudam. Para
        desativar sem eliminar, envia `{"active": false}`.

        Args:
            id_comercial: ID interno do comercial (campo "id" de
                `procurar_comerciais`).
            extra: campos a alterar, com os nomes da API: "name",
                "address", "postal_code", "country_code", "email" (máx.
                30 caracteres), "locale", "tax_number", "active".

        Returns:
            O comercial completo, já atualizado.

        Erros:
            404 se não existir comercial com esse ID.
        """
        try:
            response = await client.patch(f"/entities/sellers/{id_comercial}", json=extra)
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum comercial com o ID {id_comercial} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_zonas_comercial(
        id_comercial: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as zonas geográficas atribuídas a um comercial (`GET
        /entities/sellers/{id}/zones`). Pode vir vazia. A designação
        livre de zona/localidade do comercial é outra coisa: está no
        campo "locale" da ficha (`obter_comercial`).

        Args:
            id_comercial: ID interno do comercial (campo "id" de
                `procurar_comerciais`).
            limit: máximo de resultados por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            "zonas": lista de zonas (pode vir vazia); "pagina", "por_pagina",
            "tem_mais".

        Erros:
            404 se não existir comercial com esse ID.
        """
        response = await client.get(
            f"/entities/sellers/{id_comercial}/zones",
            params=parametros_pagina(limit, page),
        )
        meta = response.get("meta", {})
        return {
            "zonas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_contactos_comercial(
        id_comercial: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os meios de contacto (telefones, emails) registados na
        ficha de um comercial (`GET /entities/sellers/{id}/contacts`).
        Não são as pessoas de contacto do domínio Contactos (usa
        `procurar_contactos`).

        Args:
            id_comercial: ID interno do comercial (campo "id" de
                `procurar_comerciais`).
            limit: máximo de resultados por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            "contactos": lista de {"id", "contact_type", "contact" (o
            valor), "preferential"}, no formato de
            `listar_contactos_colaborador`; "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            f"/entities/sellers/{id_comercial}/contacts",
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
    async def listar_campos_extra_comercial(
        id_comercial: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os campos extra (personalizados) definidos para
        comerciais, com o valor preenchido neste comercial (`GET
        /entities/sellers/{id}/extra-fields`).

        Args:
            id_comercial: ID interno do comercial (campo "id" de
                `procurar_comerciais`).
            limit: máximo de campos por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            "campos": lista no formato de `listar_campos_extra_cliente`;
            "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            f"/entities/sellers/{id_comercial}/extra-fields",
            params=parametros_pagina(limit, page),
        )
        meta = response.get("meta", {})
        return {
            "campos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    async def eliminar_comercial(id_comercial: int, confirm: bool = False) -> dict[str, Any]:
        """Elimina PERMANENTEMENTE um comercial (vendedor/agente)
        (`DELETE /entities/sellers/{id}`); é irreversível. Por omissão só
        simula e mostra o registo. Exige o privilégio
        `entidades:comerciais:delete`. Para deixar de o usar sem perder o
        histórico, prefere `atualizar_comercial` com `{"active": false}`.

        Args:
            id_comercial: ID interno do comercial (campo "id" de
                `procurar_comerciais`).
            confirm: False (omissão) só simula e devolve o registo atual;
                True elimina de facto.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido",
            "registo_atual"}. Execução: {"eliminado": True}.

        Erros:
            404 se não existir comercial com esse ID.
        """
        endpoint = f"/entities/sellers/{id_comercial}"
        atual = await obter_ou_404(client, endpoint, f"Não existe nenhum comercial com o ID {id_comercial}.")
        return await executar_eliminacao(
            client,
            acao="eliminar_comercial",
            endpoint=endpoint,
            descricao=f"eliminar o comercial {id_comercial}",
            confirm=confirm,
            registo_atual=atual,
        )

    registar_tools_eliminacao(mcp, client, eliminar_comercial)
