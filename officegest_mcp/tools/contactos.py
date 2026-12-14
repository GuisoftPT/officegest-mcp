"""Tools MCP para os contactos (`entities/contacts`): contactos soltos ou
associados a uma ou mais entidades.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import mesclar_extra
from ..errors import OfficegestNotFoundError


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def procurar_contactos(
        nome: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Pesquisa contactos — pessoas de contacto genéricas (agenda),
        que podem existir soltas ou associadas a clientes, fornecedores,
        prospects, etc. (`GET /entities/contacts`). Não são clientes nem
        leads (`procurar_clientes`, `procurar_prospects`). Os nomes de
        campos deste recurso diferem do resto das entidades ("zipcode",
        "country", "mobilephone", "taxid").

        Args:
            nome: filtra por nome; correspondência EXATA (uma parte do
                nome não encontra nada), ao contrário das outras
                entidades.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "contactos": lista de {"id" (ID interno do contacto, usado
            nas outras tools de contacto), "name", "email", "phone1",
            "mobilephone", "zipcode", "country" (texto simples), "taxid"}.
            "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if nome is not None:
            params["name"] = nome
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/entities/contacts", params=params)
        meta = response.get("meta", {})
        return {
            "contactos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_contacto(id_contacto: int) -> dict[str, Any]:
        """Obtém a ficha de um contacto (pessoa de contacto) pelo ID
        interno, incluindo as entidades a que está associado (`GET
        /entities/contacts/{id}`). Para pesquisar por nome, usa
        `procurar_contactos`.

        Args:
            id_contacto: ID interno do contacto (campo "id" de
                `procurar_contactos`).

        Returns:
            O contacto, com os campos de `procurar_contactos` mais
            "entities" (associações, no formato de
            `listar_entidades_contacto`).

        Erros:
            404 se não existir contacto com esse ID.
        """
        try:
            response = await client.get(f"/entities/contacts/{id_contacto}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum contacto com o ID {id_contacto} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_contacto(
        nome: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um contacto — pessoa de contacto genérica (`POST
        /entities/contacts`); só o nome é obrigatório. Para o ligar a um
        cliente, fornecedor ou prospect, usa depois `associar_contacto`.

        Args:
            nome: nome do contacto.
            extra: campos opcionais, com os nomes próprios deste recurso:
                "address", "city", "zipcode", "country" (texto simples),
                "phone1", "phone2", "mobilephone", "email", "email2",
                "email3", "taxid", "profession_id". "taxid" não é
                validado (aceita NIF inválido): confirma-o antes.

        Returns:
            O contacto criado, incluindo o "id" atribuído.

        Erros:
            422 se `nome` faltar.
        """
        dados: dict[str, Any] = {"name": nome}
        mesclar_extra(dados, extra)

        response = await client.post("/entities/contacts", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_contacto(
        id_contacto: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Atualiza parcialmente um contacto (pessoa de contacto) (`PATCH
        /entities/contacts/{id}`): só os campos enviados mudam. Para o
        associar a uma entidade, usa `associar_contacto`.

        Args:
            id_contacto: ID interno do contacto (campo "id" de
                `procurar_contactos`).
            extra: campos a alterar, com os nomes próprios deste recurso
                (os mesmos de `criar_contacto`, ex. "zipcode",
                "mobilephone", "taxid", não os nomes das outras
                entidades).

        Returns:
            O contacto completo, já atualizado.

        Erros:
            404 se não existir contacto com esse ID.
        """
        try:
            response = await client.patch(f"/entities/contacts/{id_contacto}", json=extra)
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum contacto com o ID {id_contacto} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def associar_contacto(
        id_contacto: int,
        tipo_entidade: str,
        id_entidade: int,
        predefinido: bool = False,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Associa um contacto (pessoa de contacto) a uma entidade, ex.
        um cliente (`POST /entities/contacts/{id}/associate`). Para ver
        as associações existentes, usa `listar_entidades_contacto`.

        Args:
            id_contacto: ID interno do contacto (campo "id" de
                `procurar_contactos`).
            tipo_entidade: tipo da entidade: "C" = Cliente (valor
                garantido; mesmo vocabulário de `criar_anexo`). "F"
                (Fornecedor) e "P" (Prospect) são prováveis, mas não
                garantidos.
            id_entidade: ID interno da entidade do tipo indicado (ex.
                campo "id" de `procurar_clientes` para "C").
            predefinido: True marca esta associação como a predefinida
                (campo "is_default"); omissão False.
            extra: campos opcionais da associação, com os nomes da API
                (ex. "role_id", "department", "extension",
                "observations").

        Returns:
            O contacto atualizado, com "entities" (todas as associações,
            no formato de `listar_entidades_contacto`).

        Erros:
            422 se faltar o tipo ou o ID da entidade. 404 se o contacto
            não existir.
        """
        dados: dict[str, Any] = {
            "entity_type": tipo_entidade,
            "entity_id": id_entidade,
            "is_default": predefinido,
        }
        mesclar_extra(dados, extra)

        try:
            response = await client.post(
                f"/entities/contacts/{id_contacto}/associate", json=dados
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum contacto com o ID {id_contacto} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_entidades_contacto(id_contacto: int) -> dict[str, Any]:
        """Lista as entidades (clientes, fornecedores, etc.) a que um
        contacto está associado (`GET /entities/contacts/{id}/entities`);
        o mesmo conteúdo do campo "entities" de `obter_contacto`. Para
        criar uma associação, usa `associar_contacto`.

        Args:
            id_contacto: ID interno do contacto (campo "id" de
                `procurar_contactos`).

        Returns:
            "entidades": lista de {"entity_id", "entity_type" (ex. "C"
            = Cliente), "role_id", "department", "extension",
            "observations", "is_default"}.
        """
        response = await client.get(f"/entities/contacts/{id_contacto}/entities")
        return {"entidades": response.get("data", [])}

    @mcp.tool()
    async def listar_contactos_relacionados(id_contacto: int) -> dict[str, Any]:
        """Lista outros contactos relacionados com este contacto (`GET
        /entities/contacts/{id}/contacts`). O significado exato da
        relação não está documentado e a lista costuma vir vazia. Para
        as entidades (clientes, fornecedores) do contacto, usa
        `listar_entidades_contacto`.

        Args:
            id_contacto: ID interno do contacto (campo "id" de
                `procurar_contactos`).

        Returns:
            "relacionados": lista de contactos (pode vir vazia).
        """
        response = await client.get(f"/entities/contacts/{id_contacto}/contacts")
        return {"relacionados": response.get("data", [])}

    @mcp.tool()
    async def listar_campos_extra_contacto(id_contacto: int) -> dict[str, Any]:
        """Lista os campos extra (personalizados) definidos para
        contactos, com o valor preenchido neste contacto (`GET
        /entities/contacts/{id}/extra-fields`).

        Args:
            id_contacto: ID interno do contacto (campo "id" de
                `procurar_contactos`).

        Returns:
            "campos": lista no formato de `listar_campos_extra_cliente`.
        """
        response = await client.get(f"/entities/contacts/{id_contacto}/extra-fields")
        return {"campos": response.get("data", [])}
