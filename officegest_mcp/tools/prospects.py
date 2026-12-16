"""Tools MCP para os prospects (`entities/prospects`): potenciais clientes,
distintos de clientes e fornecedores.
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
    async def procurar_prospects(
        nome: str | None = None,
        nif: str | None = None,
        ativo: bool | None = None,
        pesquisa: str | None = None,
        filtros: dict[str, dict[str, Any]] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Pesquisa prospects — potenciais clientes (leads) ainda sem
        ficha de cliente (`GET /entities/prospects`). Não inclui clientes
        já existentes: para esses, usa `procurar_clientes`; para pessoas
        de contacto genéricas, `procurar_contactos`.

        Args:
            nome: filtra por nome; correspondência parcial (ex. "Silva"
                encontra "João Silva").
            nif: NIF do prospect (campo "tax_id"), exato.
            ativo: True só ativos, False só inativos; omitido devolve
                ambos.
            pesquisa: texto livre (contém) no nome, NIF, email, cidade e
                telemóvel.
            filtros: {campo: {operador: valor}}, ex. `{"city": {"ct":
                "Porto"}}`. Operadores: eq, neq, gt, gte, lt, lte, like, ct
                (contém), nlike, sw, ew, in, nin (lista). Campos: name,
                tax_id, email, address, city, district_id, postal_code,
                country_code, phone, mobile_phone, seller_code (comercial),
                created_at; active: eq, neq.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "prospects": lista de {"id" (ID interno do prospect, usado
            nas outras tools de prospect), "name", "tax_id", "email",
            "mobile_phone", "city", "active"}. "pagina", "por_pagina",
            "tem_mais".

        Erros:
            422 se um campo ou operador de `filtros` não for aceite.
        """
        params: dict[str, Any] = {}
        if nome is not None:
            params["name"] = nome
        if nif is not None:
            # Sem operador, a API procura o NIF por "contém".
            params["filter[tax_id][eq]"] = nif
        if ativo is not None:
            params["active"] = ativo
        if pesquisa is not None:
            params["search"] = pesquisa
        acrescentar_filtros(params, filtros)
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/entities/prospects", params=params)
        meta = response.get("meta", {})
        return {
            "prospects": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_prospect(id_prospect: int) -> dict[str, Any]:
        """Obtém a ficha de um prospect (lead) pelo ID interno (`GET
        /entities/prospects/{id}`). Para pesquisar por nome ou NIF, usa
        `procurar_prospects`.

        Args:
            id_prospect: ID interno do prospect (campo "id" de
                `procurar_prospects`).

        Returns:
            O prospect, com os mesmos campos de `procurar_prospects`.

        Erros:
            404 se não existir prospect com esse ID.
        """
        try:
            response = await client.get(f"/entities/prospects/{id_prospect}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum prospect com o ID {id_prospect} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_prospect(
        nome: str,
        nif: str,
        morada: str,
        codigo_postal: str,
        cidade: str,
        email: str,
        telemovel: str,
        pais: str = "PT",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um prospect — potencial cliente (lead) (`POST
        /entities/prospects`). Para um cliente que já compra, usa
        `criar_cliente`. Todos os parâmetros sem omissão são
        obrigatórios na API.

        Args:
            nome: nome do prospect.
            nif: NIF do prospect (campo "tax_id").
            morada: morada (campo "address").
            codigo_postal: código postal (ex. "4000-001").
            cidade: cidade.
            email: email; a API valida o formato.
            telemovel: telemóvel (campo "mobile_phone"). A API não valida
                o formato: confirma que é um número antes de enviar.
            pais: código de país; omissão "PT". Para outro país, obtém o
                código em `listar_tabela_apoio(tabela="paises")` (nem sempre é ISO alfa-2).
            extra: campos opcionais adicionais, com os nomes da API.

        Returns:
            O prospect criado, incluindo o "id" atribuído.

        Erros:
            422 se faltar um campo obrigatório.
        """
        dados: dict[str, Any] = {
            "name": nome,
            "tax_id": nif,
            "address": morada,
            "postal_code": codigo_postal,
            "city": cidade,
            "country_code": pais,
            "email": email,
            "mobile_phone": telemovel,
        }
        mesclar_extra(dados, extra)

        response = await client.post("/entities/prospects", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_prospect(
        id_prospect: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Atualiza parcialmente um prospect (lead) (`PATCH
        /entities/prospects/{id}`): só os campos enviados mudam. Para
        desativar um prospect sem o eliminar, envia `{"active": false}`.

        Args:
            id_prospect: ID interno do prospect (campo "id" de
                `procurar_prospects`).
            extra: campos a alterar, com os nomes da API: "name",
                "tax_id", "address", "postal_code", "city",
                "country_code", "email", "mobile_phone", "active".

        Returns:
            O prospect completo, já atualizado.

        Erros:
            404 se não existir prospect com esse ID.
        """
        try:
            response = await client.patch(f"/entities/prospects/{id_prospect}", json=extra)
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum prospect com o ID {id_prospect} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_moradas_prospect(
        id_prospect: int,
        filtros: dict[str, dict[str, Any]] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as moradas adicionais de um prospect (lead), além da
        morada principal da ficha (`GET /entities/prospects/{id}/addresses`).
        Para clientes, usa `listar_moradas_cliente`.

        Args:
            id_prospect: ID interno do prospect (campo "id" de
                `procurar_prospects`).
            filtros: {campo: {operador: valor}}, com os campos e operadores
                de `listar_moradas_cliente` (sem tax_id), ex. `{"city":
                {"eq": "Porto"}}`.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "moradas": lista de {"id" (ID interno da morada), "description",
            "address", "city", "postal_code", "country_code"}. "pagina",
            "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        acrescentar_filtros(params, filtros)
        params.update(parametros_pagina(limit, page))

        response = await client.get(
            f"/entities/prospects/{id_prospect}/addresses", params=params
        )
        meta = response.get("meta", {})
        return {
            "moradas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_morada_prospect(id_prospect: int, id_morada: int) -> dict[str, Any]:
        """Obtém uma morada adicional de um prospect (`GET
        /entities/prospects/{id}/addresses/{id_morada}`). Para ver todas,
        usa `listar_moradas_prospect`.

        Args:
            id_prospect: ID interno do prospect (campo "id" de
                `procurar_prospects`).
            id_morada: ID interno da morada (campo "id" de
                `listar_moradas_prospect`).

        Returns:
            A morada, com os mesmos campos de `listar_moradas_prospect`.

        Erros:
            404 se não existir o prospect ou a morada.
        """
        try:
            response = await client.get(
                f"/entities/prospects/{id_prospect}/addresses/{id_morada}"
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe morada com o ID {id_morada} para o prospect "
                    f"{id_prospect} no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_morada_prospect(
        id_prospect: int,
        descricao: str,
        morada: str,
        codigo_postal: str,
        cidade: str,
        pais: str = "PT",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Adiciona uma morada adicional a um prospect (`POST
        /entities/prospects/{id}/addresses`), com os mesmos campos de
        `criar_morada_cliente`. Para mudar a morada principal, usa
        `atualizar_prospect`.

        Args:
            id_prospect: ID interno do prospect (campo "id" de
                `procurar_prospects`).
            descricao: rótulo da morada (ex. "Armazém").
            morada: morada (campo "address").
            codigo_postal: código postal (ex. "4000-001").
            cidade: cidade.
            pais: código de país; omissão "PT" (ver `listar_tabela_apoio(tabela="paises")`).
            extra: campos opcionais adicionais, com os nomes da API.

        Returns:
            A morada criada, incluindo o "id" atribuído.

        Erros:
            422 se faltar um campo obrigatório.
        """
        dados: dict[str, Any] = {
            "description": descricao,
            "address": morada,
            "postal_code": codigo_postal,
            "city": cidade,
            "country_code": pais,
        }
        mesclar_extra(dados, extra)

        response = await client.post(
            f"/entities/prospects/{id_prospect}/addresses", json=dados
        )
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_morada_prospect(
        id_prospect: int,
        id_morada: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Atualiza parcialmente uma morada adicional de um prospect
        (`PATCH /entities/prospects/{id}/addresses/{id_morada}`): só os
        campos enviados mudam.

        Args:
            id_prospect: ID interno do prospect (campo "id" de
                `procurar_prospects`).
            id_morada: ID interno da morada (campo "id" de
                `listar_moradas_prospect`).
            extra: campos a alterar, com os nomes da API: "description",
                "address", "postal_code", "city", "country_code".

        Returns:
            A morada completa, já atualizada.

        Erros:
            404 se não existir o prospect ou a morada.
        """
        try:
            response = await client.patch(
                f"/entities/prospects/{id_prospect}/addresses/{id_morada}", json=extra
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe morada com o ID {id_morada} para o prospect "
                    f"{id_prospect} no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_contactos_prospect(
        id_prospect: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os meios de contacto (telefones, emails) registados na
        ficha de um prospect (`GET /entities/prospects/{id}/contacts`).
        Não são as pessoas de contacto do domínio Contactos: para essas,
        usa `procurar_contactos`.

        Args:
            id_prospect: ID interno do prospect (campo "id" de
                `procurar_prospects`).
            limit: máximo de resultados por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            "contactos": lista de {"id", "contact_type" (ex. "email",
            "mobile"), "contact" (o valor), "preferential"}, no formato
            de `listar_contactos_colaborador`; "pagina", "por_pagina",
            "tem_mais".
        """
        response = await client.get(
            f"/entities/prospects/{id_prospect}/contacts",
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
    async def listar_campos_extra_prospect(
        id_prospect: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os campos extra (personalizados) definidos para
        prospects, com o valor preenchido neste prospect (`GET
        /entities/prospects/{id}/extra-fields`).

        Args:
            id_prospect: ID interno do prospect (campo "id" de
                `procurar_prospects`).
            limit: máximo de campos por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            "campos": lista no formato de `listar_campos_extra_cliente`;
            "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            f"/entities/prospects/{id_prospect}/extra-fields",
            params=parametros_pagina(limit, page),
        )
        meta = response.get("meta", {})
        return {
            "campos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    async def eliminar_prospect(id_prospect: int, confirm: bool = False) -> dict[str, Any]:
        """Elimina PERMANENTEMENTE um prospect (lead) (`DELETE
        /entities/prospects/{id}`); é irreversível. Por omissão só simula
        e mostra o registo. Exige o privilégio
        `entidades:prospect:delete`. Para deixar de o usar sem perder o
        histórico, prefere `atualizar_prospect` com `{"active": false}`.

        Args:
            id_prospect: ID interno do prospect (campo "id" de
                `procurar_prospects`).
            confirm: False (omissão) só simula e devolve o registo atual;
                True elimina de facto.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido",
            "registo_atual"}. Execução: {"eliminado": True}.

        Erros:
            404 se não existir prospect com esse ID.
        """
        endpoint = f"/entities/prospects/{id_prospect}"
        atual = await obter_ou_404(client, endpoint, f"Não existe nenhum prospect com o ID {id_prospect}.")
        return await executar_eliminacao(
            client,
            acao="eliminar_prospect",
            endpoint=endpoint,
            descricao=f"eliminar o prospect {id_prospect}",
            confirm=confirm,
            registo_atual=atual,
        )

    registar_tools_eliminacao(mcp, client, eliminar_prospect)
