"""Tools MCP para os clientes (`entities/customers`): pesquisa, detalhe,
criação, atualização e relatórios por cliente.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import acrescentar_dias_atraso, mesclar_extra, validar_data_iso
from ..errors import OfficegestNotFoundError
from ..models.entidades import Cliente, ClienteNovo, nif_pt_valido


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def procurar_clientes(
        nome: str | None = None,
        nif: str | None = None,
        email: str | None = None,
        telefone: str | None = None,
        telemovel: str | None = None,
        id_cliente: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Pesquisa clientes por nome, NIF, email, telefone ou ID e devolve
        o `id` interno a usar nas restantes tools de cliente (`GET
        /entities/customers/search`).

        Os filtros combinam-se; nome e NIF exigem correspondência exata.
        Para pesquisa parcial ("contém") ou outros campos (cidade, datas),
        usa `listar_clientes`; para os detalhes de um cliente cujo `id` já
        conheces, `obter_cliente`.

        Args:
            nome: nome ou designação social exatos, tal como registados.
            nif: NIF do cliente, exato.
            email: email do cliente; tem de ser um endereço válido.
            telefone: telefone fixo.
            telemovel: telemóvel.
            id_cliente: ID interno do cliente. Não existe um código de
                cliente separado do ID.
            limit: máximo de resultados por página (omissão da API: 15).
            page: número da página, a partir de 1 (omissão: 1).

        Returns:
            "clientes": lista de {"id", "name", "tax_id", "address",
            "city", "postal_code", "country_code", "active", "type" ("E"
            empresa, "I" empresário em nome individual, "P" particular);
            email/phone/mobile_phone só quando preenchidos}; "pagina",
            "por_pagina", "tem_mais" (sem total de registos).

        Erros:
            422 se `email` não for um endereço válido.
        """
        params: dict[str, Any] = {}
        if nome is not None:
            params["name"] = nome
        if nif is not None:
            params["tax_id"] = nif
        if email is not None:
            params["email"] = email
        if telefone is not None:
            params["phone"] = telefone
        if telemovel is not None:
            params["mobile_phone"] = telemovel
        if id_cliente is not None:
            params["id"] = id_cliente
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/entities/customers/search", params=params)
        meta = response.get("meta", {})
        clientes = [
            Cliente(**item).model_dump(exclude_none=True)
            for item in response.get("data", [])
        ]

        return {
            "clientes": clientes,
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_cliente(id_cliente: int) -> dict[str, Any]:
        """Devolve a ficha de um cliente pelo ID interno, com a morada
        principal (`GET /entities/customers/{id}`). Para encontrar o ID a
        partir do nome ou NIF, usa `procurar_clientes`; para moradas
        adicionais, `listar_moradas_cliente`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).

        Returns:
            Os campos de `procurar_clientes`: "id", "name", "tax_id",
            morada, "country_code", "active", "type" e, quando
            preenchidos, "email", "phone", "mobile_phone", "ceiling".

        Erros:
            404 se não existir cliente com esse ID.
        """
        try:
            response = await client.get(f"/entities/customers/{id_cliente}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum cliente com o ID {id_cliente} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return Cliente(**response["data"]).model_dump(exclude_none=True)

    @mcp.tool()
    async def criar_cliente(
        nome: str,
        nif: str,
        morada: str,
        codigo_postal: str,
        cidade: str,
        pais: str,
        tipo: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um cliente novo (`POST /entities/customers`). Confirma
        antes com `procurar_clientes` (por NIF) que o cliente ainda não
        existe; para alterar um existente usa `atualizar_cliente`.

        Os 7 argumentos posicionais são os únicos obrigatórios (telefone
        e email são opcionais, via `extra`). Emoji e outros caracteres
        fora do plano básico Unicode em nome/morada são gravados como
        "????"; acentos e caracteres CJK ficam intactos. O NIF português
        (`pais`="PT") é validado localmente, porque a API não verifica o
        dígito de controlo.

        Args:
            nome: nome ou designação social do cliente. Evita emoji (são
                gravados como "????").
            nif: NIF do cliente, até 20 caracteres. Com `pais`="PT" tem
                de ter 9 dígitos e dígito de controlo válido (validado
                antes de enviar); com outro país qualquer valor é aceite.
            morada: morada principal. Evita emoji (são gravados como
                "????").
            codigo_postal: código postal, formato livre ("1000-001" ou
                "1000001").
            cidade: cidade, até 254 caracteres.
            pais: código de país do Officegest ("country_code" de
                `listar_tabela_apoio(tabela="paises")`); "PT" para Portugal. Nem sempre é ISO
                alfa-2: Espanha é "ESP", não "ES".
            tipo: "E" (empresa), "I" (empresário em nome individual) ou
                "P" (particular).
            extra: campos opcionais com nomes da API, ex. {"phone": ...,
                "mobile_phone": ..., "email": ..., "address2": ...}.

        Returns:
            O cliente criado, com o "id" atribuído e os campos de
            `obter_cliente`.

        Erros:
            Erro local, sem chamar a API, se `tipo` não for E/I/P ou o NIF
            português for inválido. 422 se faltar um campo, se exceder um
            limite de tamanho ou se `pais` não existir em `listar_tabela_apoio(tabela="paises")`
            (neste caso a API responde só "Customer not created").
        """
        dados: dict[str, Any] = {
            "name": nome,
            "tax_id": nif,
            "address": morada,
            "postal_code": codigo_postal,
            "city": cidade,
            "country_code": pais,
            "type": tipo,
        }
        # Valida (incluindo o NIF português) antes de gastar um pedido à API.
        ClienteNovo(**dados)

        mesclar_extra(dados, extra)

        response = await client.post("/entities/customers", json=dados)
        return Cliente(**response["data"]).model_dump(exclude_none=True)

    @mcp.tool()
    async def atualizar_cliente(
        id_cliente: int,
        nome: str | None = None,
        nif: str | None = None,
        morada: str | None = None,
        codigo_postal: str | None = None,
        cidade: str | None = None,
        pais: str | None = None,
        tipo: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Altera parcialmente a ficha de um cliente existente (`PATCH
        /entities/customers/{id}`). Para moradas adicionais usa
        `atualizar_morada_cliente`.

        Só os campos indicados mudam; uma chamada sem campos não faz
        nada. Nomes desconhecidos em `extra` são ignorados pela API sem
        erro. Não é possível ativar/desativar um cliente pela API: a API
        ignora `active` e esta tool rejeita `active`/`is_active`/`status`
        em `extra`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            nome: novo nome ou designação social; evita emoji (são
                gravados como "????").
            nif: novo NIF. Se não indicares `pais` na mesma chamada, é
                validado como NIF português; para um cliente estrangeiro
                passa também `pais` com o valor atual (de `obter_cliente`).
                Um "tax_id" em `extra` é validado da mesma forma.
            morada: nova morada principal.
            codigo_postal: novo código postal, formato livre.
            cidade: nova cidade, até 254 caracteres.
            pais: novo código de país ("country_code" de
                `listar_tabela_apoio(tabela="paises")`; Espanha é "ESP").
            tipo: novo tipo: "E" (empresa), "I" (empresário em nome
                individual) ou "P" (particular).
            extra: outros campos com nomes da API, ex. {"phone": ...,
                "email": ...}. Não aceita `active`/`is_active`/`status`.

        Returns:
            O cliente completo já atualizado, no formato de
            `obter_cliente`.

        Erros:
            404 se não existir cliente com esse ID. 422 se `tipo` não for
            E/I/P. Erro local se o NIF português for inválido ou `extra`
            tiver `active`/`is_active`/`status`.
        """
        if extra and ({"active", "is_active", "status"} & set(extra)):
            raise ValueError(
                "extra contém 'active'/'is_active'/'status' — a API IGNORA "
                "este campo em silêncio ao atualizar clientes (responde 200 "
                "sem alterar nada). Não há forma de (des)ativar um cliente "
                "através desta API; faz isso na aplicação Officegest."
            )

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
        if tipo is not None:
            dados["type"] = tipo
        mesclar_extra(dados, extra)

        # O NIF pode vir em `nif` ou em extra["tax_id"] (e o país em
        # extra["country_code"]): valida o que vai de facto no pedido.
        nif_enviado = dados.get("tax_id")
        if nif_enviado is not None:
            pais_efetivo = dados.get("country_code", "PT")
            if pais_efetivo == "PT" and not nif_pt_valido(str(nif_enviado)):
                raise ValueError(
                    f"NIF português inválido: '{nif_enviado}'. Tem de ter 9 "
                    "dígitos com um dígito de controlo válido. Se este "
                    "cliente é estrangeiro, indica também `pais` (com o "
                    "valor atual do cliente, obtido por obter_cliente) "
                    "para não disparar esta validação."
                )

        try:
            response = await client.patch(
                f"/entities/customers/{id_cliente}", json=dados
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum cliente com o ID {id_cliente} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return Cliente(**response["data"]).model_dump(exclude_none=True)

    @mcp.tool()
    async def obter_saldo_cliente(id_cliente: int) -> dict[str, Any]:
        """Saldo total de conta corrente de um cliente
        (`GET /entities/customers/{id}/balance`): positivo = o cliente deve
        à empresa; negativo = saldo a favor do cliente (ex. notas de crédito
        por usar). "situacao" já traduz o sinal.

        Para saber que documentos estão por pagar e com quantos dias de
        atraso, usa `listar_dividas_cliente`; para todos os clientes de
        uma vez, `relatorio_maiores_devedores`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).

        Returns:
            {"saldo": número, "situacao": "cliente_deve" |
            "saldo_a_favor_do_cliente" | "saldado"}.

        Erros:
            404 se não existir cliente com esse ID.
        """
        try:
            response = await client.get(f"/entities/customers/{id_cliente}/balance")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum cliente com o ID {id_cliente} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        saldo = response["data"]["balance"]
        if saldo > 0:
            situacao = "cliente_deve"
        elif saldo < 0:
            situacao = "saldo_a_favor_do_cliente"
        else:
            situacao = "saldado"
        return {"saldo": saldo, "situacao": situacao}

    @mcp.tool()
    async def listar_historico_documentos_cliente(
        id_cliente: int,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Lista os movimentos de conta corrente de um cliente, documento a
        documento (faturas, recibos, notas de crédito...), com débito,
        crédito e saldo acumulado (`GET
        /entities/customers/{id}/movements`).

        Para o total vendido por mês, usa `obter_vendas_mensais_cliente`;
        para só os documentos ainda por pagar, `listar_dividas_cliente`.
        Sem paginação nem indicação de que há mais: a lista pode estar
        incompleta. Se vierem tantos movimentos como o `limit` pedido,
        repete com um `limit` maior.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            limit: máximo de movimentos a devolver (omissão definida pela
                API).

        Returns:
            "movimentos": lista de {"date", "document_type",
            "document_number", "state", "debit", "credit", "balance",
            "due_date", "total", "is_receipt"}.

        Erros:
            404 se não existir cliente com esse ID.
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit

        try:
            response = await client.get(
                f"/entities/customers/{id_cliente}/movements", params=params
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum cliente com o ID {id_cliente} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return {"movimentos": response.get("data", [])}

    @mcp.tool()
    async def listar_moradas_cliente(
        id_cliente: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as moradas adicionais de um cliente (ex. faturação,
        entrega) (`GET /entities/customers/{id}/addresses`). Não inclui a
        morada principal, que vem em `obter_cliente`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "moradas": lista de {"id" (usa em `obter_morada_cliente`/
            `atualizar_morada_cliente`), "description", "address", "city",
            "postal_code", "country_code", "contact"}; "pagina",
            "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get(f"/entities/customers/{id_cliente}/addresses", params=params)
        meta = response.get("meta", {})
        return {
            "moradas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_morada_cliente(id_cliente: int, id_morada: int) -> dict[str, Any]:
        """Devolve uma morada adicional de um cliente (`GET
        /entities/customers/{id}/addresses/{id_morada}`). Para ver todas,
        usa `listar_moradas_cliente`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            id_morada: ID da morada ("id" de `listar_moradas_cliente`).

        Returns:
            A morada, com os campos de `listar_moradas_cliente`.

        Erros:
            404 se não existir o cliente ou a morada.
        """
        try:
            response = await client.get(
                f"/entities/customers/{id_cliente}/addresses/{id_morada}"
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe morada com o ID {id_morada} para o cliente "
                    f"{id_cliente} no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_morada_cliente(
        id_cliente: int,
        descricao: str,
        morada: str,
        codigo_postal: str,
        cidade: str,
        pais: str = "PT",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Adiciona uma morada adicional (ex. de entrega) a um cliente
        existente (`POST /entities/customers/{id}/addresses`). Não altera
        a morada principal: para essa usa `atualizar_cliente`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            descricao: rótulo livre da morada (ex. "Faturação",
                "Entrega").
            morada: rua e número.
            codigo_postal: código postal.
            cidade: cidade.
            pais: código de país ("country_code" de `listar_tabela_apoio(tabela="paises")`);
                omissão "PT".
            extra: campos opcionais com nomes da API: "phone",
                "mobile_phone", "contact", "tax_id".

        Returns:
            A morada criada, com o "id" atribuído.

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

        response = await client.post(f"/entities/customers/{id_cliente}/addresses", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_morada_cliente(
        id_cliente: int,
        id_morada: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera parcialmente uma morada adicional de um cliente (`PATCH
        /entities/customers/{id}/addresses/{id_morada}`). Só os campos
        indicados mudam. Para a morada principal usa `atualizar_cliente`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            id_morada: ID da morada ("id" de `listar_moradas_cliente`).
            extra: campos a alterar, com nomes da API: "description",
                "address", "postal_code", "city", "country_code",
                "phone", "mobile_phone", "contact", "tax_id".

        Returns:
            A morada completa já atualizada.

        Erros:
            404 se não existir o cliente ou a morada.
        """
        try:
            response = await client.patch(
                f"/entities/customers/{id_cliente}/addresses/{id_morada}", json=extra
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe morada com o ID {id_morada} para o cliente "
                    f"{id_cliente} no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_dividas_cliente(
        id_cliente: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os documentos por pagar de um cliente, com valor em falta e
        dias de atraso (`GET /entities/customers/{id}/debits`). É a tool
        para "o que deve este cliente e desde quando".

        Para só o total, usa `obter_saldo_cliente`. Para todos os
        clientes: `relatorio_faturas_clientes_por_liquidar` (por fatura),
        `relatorio_maiores_devedores` (total por cliente) ou
        `listar_pagamentos_pendentes` (lista completa com saldo por moeda).

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "dividas": lista de {"document_number", "date", "due_date",
            "dias_atraso" (dias desde o vencimento: positivo = vencida há N
            dias; negativo = faltam N dias), "total", "amount_paid",
            "amount_to_pay", "days_late" (valor original da API, com o sinal
            ao contrário de "dias_atraso": negativo = vencida; usa
            "dias_atraso"), "payment_method", "litigious"}; "pagina",
            "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get(f"/entities/customers/{id_cliente}/debits", params=params)
        meta = response.get("meta", {})
        return {
            "dividas": acrescentar_dias_atraso(response.get("data", [])),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_areas_negocio_cliente(id_cliente: int) -> dict[str, Any]:
        """Lista as áreas de negócio associadas a um cliente (`GET
        /entities/customers/{id}/business-areas`). Normalmente vem vazia;
        a estrutura de cada área não está documentada.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).

        Returns:
            "areas": lista de áreas de negócio (pode vir vazia).
        """
        response = await client.get(f"/entities/customers/{id_cliente}/business-areas")
        return {"areas": response.get("data", [])}

    @mcp.tool()
    async def listar_campos_extra_cliente(id_cliente: int) -> dict[str, Any]:
        """Lista os campos extra (personalizados) definidos para clientes,
        com o valor de cada um neste cliente (`GET
        /entities/customers/{id}/extra-fields`). Sem paginação.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).

        Returns:
            "campos": lista de {"id", "name", "group", "value" (vazio se
            nunca preenchido), "type_description" (ex. "number",
            "select"), "show_in_bill"}.
        """
        response = await client.get(f"/entities/customers/{id_cliente}/extra-fields")
        return {"campos": response.get("data", [])}

    @mcp.tool()
    async def atualizar_campos_extra_cliente(
        id_cliente: int,
        valores: dict[str, str],
    ) -> dict[str, Any]:
        """Preenche ou altera campos extra (personalizados) de um cliente
        (`PATCH /entities/customers/{id}/extra-fields`). Só mexe nos campos
        indicados. Cada valor é validado pelo tipo do campo (número, texto,
        seleção, caixa); os inválidos não são gravados e vêm em
        "valores_invalidos". Um campo numérico já preenchido não se esvazia
        (texto vazio é recusado): usa "0". Exige o módulo CamposExtra.

        Args:
            id_cliente: ID interno do cliente ("id" de `procurar_clientes`).
            valores: {ID do campo (campo "id" de `listar_campos_extra_cliente`):
                valor em texto}, ex. {"5": "12"}.

        Returns:
            {"atualizados": [{"id", "value", "entity_id"}], "valores_invalidos":
            [{"id", "value", "type", "valid_values"}]}.

        Erros:
            403 sem o módulo CamposExtra. 422 se o cliente não existir.
            `ValueError` se uma chave de `valores` não for um ID numérico.
        """
        if not valores:
            raise ValueError("Indica pelo menos um campo extra a alterar.")
        invalidas = [i for i in valores if not str(i).strip().isdigit()]
        if invalidas:
            raise ValueError(
                f"As chaves de `valores` têm de ser IDs numéricos de campos extra "
                f"(campo \"id\" de listar_campos_extra_cliente); recebido: {invalidas}."
            )
        response = await client.patch(
            f"/entities/customers/{id_cliente}/extra-fields",
            json={"extra_fields": [{"id": int(i), "value": v} for i, v in valores.items()]},
        )
        dados = (response or {}).get("data", {})
        return {
            "atualizados": dados.get("updated_values", []),
            "valores_invalidos": dados.get("wrong_values", []),
        }

    @mcp.tool()
    async def listar_tabela_precos_cliente(
        id_cliente: int,
        id_artigo: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as regras de preço especiais configuradas para um cliente
        (preços ou descontos por artigo, família, marca ou condição de
        pagamento) (`GET /entities/customers/{id}/prices`).

        Para o preço final que o cliente pagaria por um artigo, usa
        `consultar_precos_cliente`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            id_artigo: só as regras deste artigo (código do artigo, ver
                `procurar_artigos`).
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "precos": lista de regras (vazia se o cliente não tiver
            preços especiais); "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if id_artigo is not None:
            params["article_id"] = id_artigo
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        response = await client.get(f"/entities/customers/{id_cliente}/prices", params=params)
        meta = response.get("meta", {})
        return {
            "precos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_vendas_mensais_cliente(
        id_cliente: int,
        ano: int | None = None,
    ) -> dict[str, Any]:
        """Devolve o total vendido a um cliente em cada mês de um ano,
        pronto para gráfico (`GET
        /entities/customers/{id}/graphs/sales_per_month`).

        Para os documentos individuais, usa
        `listar_historico_documentos_cliente`; para os artigos mais
        comprados pelo cliente, `relatorio_artigos_mais_comprados_cliente`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            ano: ano com quatro dígitos (ex. 2026); omissão: ano corrente.

        Returns:
            {"selected_year", "series": [{"name", "data": [{"name" (mês),
            "y" (valor)}]}]}.
        """
        params: dict[str, Any] = {}
        if ano is not None:
            params["year"] = ano
        response = await client.get(
            f"/entities/customers/{id_cliente}/graphs/sales_per_month", params=params
        )
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_artigos_mais_comprados_cliente(
        id_cliente: int,
        inicio: str | None = None,
        fim: str | None = None,
        tipo_artigo: Literal["N", "S"] | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Artigos mais comprados por um cliente num período, do maior para o
        menor, com o valor do gráfico da ficha do cliente (`GET
        /entities/customers/{id}/graphs/best_sellers`). Para o total
        vendido por mês, usa `obter_vendas_mensais_cliente`; para os mais
        vendidos a todos os clientes, `relatorio_artigos_mais_vendidos`.

        Args:
            id_cliente: ID interno do cliente ("id" de `procurar_clientes`).
            inicio: primeiro dia, "AAAA-MM-DD"; omissão: 1 de janeiro do ano
                corrente.
            fim: último dia, "AAAA-MM-DD"; omissão: 31 de dezembro do ano
                corrente.
            tipo_artigo: "N" artigos normais (com stock, omissão) ou "S"
                serviços (ex. mão-de-obra).
            limit: máximo de artigos devolvidos (omissão 20).

        Returns:
            {"inicio", "fim", "tipo_artigo", "artigos": [{"artigo"
            (descrição), "valor"}] só com valores diferentes de zero,
            "total_artigos" (quantos tinham valor)}.

        Erros:
            404 se o cliente não existir. `ValueError` se uma data não for
            "AAAA-MM-DD" válida.
        """
        params: dict[str, Any] = {}
        if inicio is not None:
            validar_data_iso(inicio, "inicio")
            params["start_date"] = inicio
        if fim is not None:
            validar_data_iso(fim, "fim")
            params["end_date"] = fim
        if tipo_artigo is not None:
            params["article_type"] = tipo_artigo
        try:
            response = await client.get(
                f"/entities/customers/{id_cliente}/graphs/best_sellers", params=params
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum cliente com o ID {id_cliente} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        dados = response.get("data", {})
        pares = [
            {"artigo": artigo, "valor": valor}
            for artigo, valor in zip(
                dados.get("ticks") or [], dados.get("values") or [], strict=False
            )
            if valor
        ]
        pares.sort(key=lambda par: par["valor"], reverse=True)
        return {
            "inicio": dados.get("start_date"),
            "fim": dados.get("end_date"),
            "tipo_artigo": dados.get("article_type"),
            "artigos": pares[: max(limit, 1)],
            "total_artigos": len(pares),
        }

    @mcp.tool()
    async def listar_clientes(
        filtros: dict[str, dict[str, Any]] | None = None,
        pesquisa: str | None = None,
        ordenar_por: str | None = None,
        cursor: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Lista clientes com filtros por campo e operador — pesquisa parcial
        ("contém", "começa por"), intervalos de datas, listas de IDs —, por
        nome (`GET /entities/customers`). Usa-a quando `procurar_clientes`,
        que só faz correspondência exata, não chega (ex. "clientes de
        Leiria", "nome contém Silva", "criados este mês"). Pagina por cursor.

        Args:
            filtros: {campo: {operador: valor}}, ex. `{"name": {"ct":
                "Silva"}, "city": {"eq": "Leiria"}}`. Texto (name, address,
                city, postal_code, tax_id, phone, mobile_phone, email):
                eq, like, ct (contém), sw (começa), ew (acaba). Códigos (id,
                vendor_code, classification_code, campaign_code,
                activity_sector_id, client_manager_id): eq, gt, gte, lt,
                lte, in (lista). created_at/updated_at: eq, gte, lte.
                active, type ("E"/"I"/"P"): eq.
            pesquisa: texto livre a procurar em vários campos.
            ordenar_por: campo de ordenação, com "-" à frente para
                descendente (ex. "-created_at"); omissão: nome.
            cursor: valor de "cursor_seguinte" de uma chamada anterior;
                omite na primeira página.
            limit: máximo de resultados por página (omissão 50, máximo 250).

        Returns:
            "clientes": lista com os campos de `procurar_clientes`;
            "cursor_seguinte", "cursor_anterior", "tem_mais".

        Erros:
            422 se um campo ou operador não for aceite (a mensagem diz quais
            são) ou o cursor for inválido.
        """
        params: dict[str, Any] = {}
        for campo, operadores in (filtros or {}).items():
            if not isinstance(operadores, dict) or not operadores:
                raise ValueError(
                    f"O filtro '{campo}' tem de ser {{operador: valor}}, ex. "
                    '{"ct": "Silva"}.'
                )
            for operador, valor in operadores.items():
                if isinstance(valor, bool):
                    valor = int(valor)
                elif isinstance(valor, (list, tuple)):
                    valor = ",".join(str(v) for v in valor)
                params[f"filter[{campo}][{operador}]"] = valor
        if pesquisa is not None:
            params["search"] = pesquisa
        if ordenar_por is not None:
            params["sort"] = ordenar_por
        if cursor is not None:
            params["cursor"] = cursor
        if limit is not None:
            params["limit"] = limit
        response = await client.get("/entities/customers", params=params)
        meta = response.get("meta", {})
        return {
            "clientes": [
                Cliente(**item).model_dump(exclude_none=True)
                for item in response.get("data", [])
            ],
            "cursor_seguinte": meta.get("next"),
            "cursor_anterior": meta.get("previous"),
            "tem_mais": meta.get("has_more"),
        }
