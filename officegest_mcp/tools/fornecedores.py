"""Tools MCP para os fornecedores (`entities/suppliers`).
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
from ..models.entidades import Fornecedor, FornecedorNovo
from ._shared import acrescentar_filtros, parametros_pagina


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def procurar_fornecedores(
        nome: str | None = None,
        nif: str | None = None,
        ativo: bool | None = None,
        pesquisa: str | None = None,
        filtros: dict[str, dict[str, Any]] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Pesquisa fornecedores por nome, NIF, estado ou outros campos, com paginação
        (`GET /entities/suppliers`). Fornecedores são uma tabela separada
        de clientes: para clientes, usa `procurar_clientes`. Para o que
        devemos a cada fornecedor, usa `relatorio_maiores_credores`.

        Args:
            nome: parte do nome ou designação social (pesquisa "contém",
                ao contrário de `procurar_clientes`).
            nif: NIF do fornecedor, exato: devolve todas as fichas com
                esse NIF (pode haver mais de uma) e nenhuma com só parte
                dele.
            ativo: True = só ativos; False = só inativos; omitido =
                todos (a API não exclui os inativos por omissão).
            pesquisa: texto livre (contém) no nome, NIF, email e telefones.
            filtros: {campo: {operador: valor}}, ex. `{"city": {"ct":
                "Leiria"}}`. Texto (name, address, city, postal_code,
                tax_id, phone, mobile_phone, email, notes): eq, like, ct
                (contém), sw, ew. id, classification_code: eq, gt, gte, lt,
                lte, in (lista). active, is_service_provider: eq.
                created_at/updated_at: eq, gte, lte.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            {"fornecedores": [{"id", "name", "tax_id", "address", "city",
            "postal_code", "country_code", "active", "entity_type" ("F"),
            "is_service_provider"}], "pagina", "por_pagina", "tem_mais"}.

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

        response = await client.get("/entities/suppliers", params=params)
        meta = response.get("meta", {})
        fornecedores = [
            Fornecedor(**item).model_dump(exclude_none=True)
            for item in response.get("data", [])
        ]

        return {
            "fornecedores": fornecedores,
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_fornecedor(id_fornecedor: int) -> dict[str, Any]:
        """Detalhes de um fornecedor pelo ID interno (`GET
        /entities/suppliers/{id}`). Para pesquisar por nome ou NIF, usa
        `procurar_fornecedores`.

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).

        Returns:
            O fornecedor, com os campos de `procurar_fornecedores`.

        Erros:
            404 se não existir fornecedor com esse ID.
        """
        try:
            response = await client.get(f"/entities/suppliers/{id_fornecedor}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum fornecedor com o ID {id_fornecedor} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return Fornecedor(**response["data"]).model_dump(exclude_none=True)

    @mcp.tool()
    async def criar_fornecedor(
        nome: str,
        nif: str,
        morada: str,
        codigo_postal: str,
        cidade: str,
        pais: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um fornecedor (`POST /entities/suppliers`). Os seis campos
        abaixo (sem `extra`) são os únicos obrigatórios; não há campo
        "tipo", ao contrário de `criar_cliente` (o endpoint já implica
        `entity_type="F"`).

        Args:
            nome: nome ou designação social do fornecedor.
            nif: NIF do fornecedor; a API valida o dígito de controlo
                (NIF inválido dá 422 "Invalid tax_id").
            morada: morada (rua, número).
            codigo_postal: código postal, sem formato imposto.
            cidade: cidade.
            pais: código de país, nem sempre ISO alfa-2: obtém o código
                exato com `listar_tabela_apoio(tabela="paises")`.
            extra: campos opcionais adicionais, com os nomes da API.

        Returns:
            O fornecedor criado, incluindo o "id" atribuído.

        Erros:
            422 se faltar um campo obrigatório ou se `nif` for inválido
            ("Invalid tax_id").
        """
        dados: dict[str, Any] = {
            "name": nome,
            "tax_id": nif,
            "address": morada,
            "postal_code": codigo_postal,
            "city": cidade,
            "country_code": pais,
        }
        # Só valida a forma dos campos obrigatórios (sem NIF — ver docstring).
        FornecedorNovo(**dados)

        mesclar_extra(dados, extra)

        response = await client.post("/entities/suppliers", json=dados)
        return Fornecedor(**response["data"]).model_dump(exclude_none=True)

    @mcp.tool()
    async def atualizar_fornecedor(
        id_fornecedor: int,
        nome: str | None = None,
        nif: str | None = None,
        morada: str | None = None,
        codigo_postal: str | None = None,
        cidade: str | None = None,
        pais: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Atualiza parcialmente um fornecedor: só envia os campos
        indicados (`PATCH /entities/suppliers/{id}`). Para deixar de usar
        um fornecedor sem o eliminar, envia `extra={"active": false}`.

        Args:
            id_fornecedor: ID interno do fornecedor a atualizar (ver
                `procurar_fornecedores`).
            nome: novo nome ou designação social; omitido = não altera.
            nif: novo NIF; a API valida o dígito de controlo. Omitido =
                não altera.
            morada: nova morada; omitida = não altera.
            codigo_postal: novo código postal; omitido = não altera.
            cidade: nova cidade; omitida = não altera.
            pais: novo código de país (ver `listar_tabela_apoio(tabela="paises")`); omitido =
                não altera.
            extra: outros campos a atualizar, com os nomes da API (ex.
                {"active": false}).

        Returns:
            O fornecedor com o estado atualizado (registo completo).

        Erros:
            404 se não existir fornecedor com esse ID. 422 se `nif` for
            indicado e inválido.
        """
        dados: dict[str, Any] = {}
        if nome is not None:
            dados["name"] = nome
        if nif is not None:
            dados["tax_id"] = nif
        if morada is not None:
            dados["address"] = morada
        if codigo_postal is not None:
            dados["postal_code"] = codigo_postal
        if cidade is not None:
            dados["city"] = cidade
        if pais is not None:
            dados["country_code"] = pais
        mesclar_extra(dados, extra)

        try:
            response = await client.patch(
                f"/entities/suppliers/{id_fornecedor}", json=dados
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum fornecedor com o ID {id_fornecedor} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return Fornecedor(**response["data"]).model_dump(exclude_none=True)

    @mcp.tool()
    async def listar_moradas_fornecedor(
        id_fornecedor: int,
        filtros: dict[str, dict[str, Any]] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Moradas adicionais de um fornecedor (ex. entregas), com
        paginação (`GET /entities/suppliers/{id}/addresses`). A morada
        principal vem no próprio fornecedor (`obter_fornecedor`).

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            filtros: {campo: {operador: valor}}, com os campos e operadores
                de `listar_moradas_cliente`, ex. `{"city": {"eq": "Porto"}}`.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            {"moradas": [{"id" (para `obter_morada_fornecedor` /
            `atualizar_morada_fornecedor`), "description", "address",
            "city", "postal_code", "country_code"}], "pagina",
            "por_pagina", "tem_mais"}.
        """
        params: dict[str, Any] = {}
        acrescentar_filtros(params, filtros)
        params.update(parametros_pagina(limit, page))

        response = await client.get(
            f"/entities/suppliers/{id_fornecedor}/addresses", params=params
        )
        meta = response.get("meta", {})
        return {
            "moradas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_morada_fornecedor(id_fornecedor: int, id_morada: int) -> dict[str, Any]:
        """Detalhes de uma morada adicional de um fornecedor (`GET
        /entities/suppliers/{id}/addresses/{id_morada}`).

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            id_morada: ID interno da morada (ver
                `listar_moradas_fornecedor`).

        Returns:
            A morada, com os campos de `listar_moradas_fornecedor`.

        Erros:
            404 se não existir fornecedor ou morada com esses IDs.
        """
        try:
            response = await client.get(
                f"/entities/suppliers/{id_fornecedor}/addresses/{id_morada}"
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe morada com o ID {id_morada} para o fornecedor "
                    f"{id_fornecedor} no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_morada_fornecedor(
        id_fornecedor: int,
        descricao: str,
        morada: str,
        codigo_postal: str,
        cidade: str,
        pais: str = "PT",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Adiciona uma morada adicional a um fornecedor (`POST
        /entities/suppliers/{id}/addresses`). Mesmos campos obrigatórios
        de `criar_morada_cliente`.

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            descricao: rótulo desta morada (ex. "Entregas").
            morada: morada (rua, número).
            codigo_postal: código postal.
            cidade: cidade.
            pais: código de país (ver `listar_tabela_apoio(tabela="paises")`); omissão "PT".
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

        response = await client.post(f"/entities/suppliers/{id_fornecedor}/addresses", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_morada_fornecedor(
        id_fornecedor: int,
        id_morada: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Atualiza parcialmente uma morada adicional de um fornecedor
        (`PATCH /entities/suppliers/{id}/addresses/{id_morada}`).

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            id_morada: ID interno da morada a atualizar (ver
                `listar_moradas_fornecedor`).
            extra: campos a alterar, com os nomes da API: "description",
                "address", "postal_code", "city", "country_code".

        Returns:
            A morada com o estado atualizado (registo completo).

        Erros:
            404 se não existir fornecedor ou morada com esses IDs.
        """
        try:
            response = await client.patch(
                f"/entities/suppliers/{id_fornecedor}/addresses/{id_morada}", json=extra
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe morada com o ID {id_morada} para o fornecedor "
                    f"{id_fornecedor} no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_contactos_fornecedor(
        id_fornecedor: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Contactos associados a um fornecedor (`GET
        /entities/suppliers/{id}/contacts`). Pode vir vazio; os campos de
        cada contacto não estão documentados.

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            limit: máximo de resultados por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            {"contactos": lista de contactos, tal como devolvidos pela
            API, "pagina", "por_pagina", "tem_mais"}.
        """
        response = await client.get(
            f"/entities/suppliers/{id_fornecedor}/contacts",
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
    async def listar_campos_extra_fornecedor(
        id_fornecedor: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Campos extra (personalizados) configurados para fornecedores,
        com o valor de cada um para este fornecedor (`GET
        /entities/suppliers/{id}/extra-fields`). Equivalente a
        `listar_campos_extra_cliente`, do lado dos fornecedores.

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            limit: máximo de campos por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            {"campos": lista, no formato de
            `listar_campos_extra_cliente`, "pagina", "por_pagina",
            "tem_mais"}.
        """
        response = await client.get(
            f"/entities/suppliers/{id_fornecedor}/extra-fields",
            params=parametros_pagina(limit, page),
        )
        meta = response.get("meta", {})
        return {
            "campos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    async def eliminar_fornecedor(id_fornecedor: int, confirm: bool = False) -> dict[str, Any]:
        """**ELIMINA PERMANENTEMENTE** um fornecedor (`DELETE
        /entities/suppliers/{id}`). Sem `confirm=True` só simula e mostra
        o registo. Exige o privilégio `entidades:fornecedores:delete`. O
        efeito num fornecedor com documentos associados não é conhecido:
        para só deixar de o usar, prefere `atualizar_fornecedor` com
        `extra={"active": false}`.

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            confirm: `False` (omissão) simula e mostra o registo atual;
                `True` elimina a sério.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido",
            "registo_atual"}. Execução: {"eliminado": True}.

        Erros:
            404 se não existir.
        """
        endpoint = f"/entities/suppliers/{id_fornecedor}"
        atual = await obter_ou_404(client, endpoint, f"Não existe nenhum fornecedor com o ID {id_fornecedor}.")
        return await executar_eliminacao(
            client,
            acao="eliminar_fornecedor",
            endpoint=endpoint,
            descricao=f"eliminar o fornecedor {id_fornecedor}",
            confirm=confirm,
            registo_atual=atual,
        )

    registar_tools_eliminacao(mcp, client, eliminar_fornecedor)
