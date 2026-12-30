"""Tools MCP para os clientes (`entities/customers`): pesquisa, detalhe,
criação, atualização e relatórios por cliente.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import (
    acrescentar_dias_atraso,
    acrescentar_filtros,
    mesclar_extra,
    parametros_pagina,
    simular_escrita,
    validar_data_iso,
)
from ..errors import OfficegestNotFoundError
from ..models.entidades import Cliente, ClienteNovo, nif_pt_valido

_TIPOS_CONTACTO = (
    "phone", "mobile", "fax", "email", "website",
    "linkedin", "facebook", "instagram", "twitter", "youtube",
)
_TIPOS_TELEFONE = ("phone", "mobile", "fax")
_TIPOS_PRINCIPAL = ("email", "phone", "mobile")
_CAMPOS_FIXOS_CONTACTO = (
    "contact_id", "contact_type", "phone", "phone_prefix", "email", "website",
    "social", "description", "address_id", "entity_type", "entity_id",
)

# Campos que `POST`/`PATCH /entities/customers/{id}/addresses` guardam; os
# outros (ex. "contact", que só existe nas moradas de fornecedor e prospect)
# perdem-se sem erro, por isso a tool recusa-os.
_CAMPOS_MORADA_CLIENTE = frozenset({
    "description", "address", "city", "postal_code", "country_code", "phone",
    "fax", "mobile_phone", "address_web_id", "sync_flag", "tax_id",
})


def _recusar_campos_morada(extra: dict[str, Any] | None) -> None:
    ignorados = sorted(set(extra or {}) - _CAMPOS_MORADA_CLIENTE)
    if ignorados:
        dica = (
            " A pessoa de contacto não se guarda na morada de um cliente: usa "
            "criar_contacto_cliente."
            if "contact" in ignorados else ""
        )
        raise ValueError(
            f"extra tem {ignorados}, que a API não guarda numa morada de cliente "
            f"(perdia-se sem erro). Campos aceites: {sorted(_CAMPOS_MORADA_CLIENTE)}.{dica}"
        )


def _dados_contacto(
    tipo: str,
    valor: str,
    indicativo: str,
    descricao: str | None,
    id_morada: int | None,
    extra: dict[str, Any] | None,
) -> dict[str, Any]:
    """Corpo de criação/alteração de um contacto de cliente: o valor vai
    para o campo que a API espera para o tipo indicado."""
    if tipo not in _TIPOS_CONTACTO:
        raise ValueError(
            f"Tipo de contacto '{tipo}' inválido. Usa um de: {', '.join(_TIPOS_CONTACTO)}."
        )
    valor = valor.strip()
    if not valor:
        raise ValueError("Indica o valor do contacto (número, email, endereço ou perfil).")
    dados: dict[str, Any] = {"contact_type": tipo}
    if tipo in _TIPOS_TELEFONE:
        dados["phone_prefix"] = indicativo.strip().lstrip("+")
        dados["phone"] = valor
    elif tipo == "email":
        dados["email"] = valor
    elif tipo == "website":
        dados["website"] = valor
    else:
        dados["social"] = valor
    if descricao is not None:
        dados["description"] = descricao
    if id_morada is not None:
        dados["address_id"] = id_morada
    if extra:
        fixos = sorted(set(extra) & set(_CAMPOS_FIXOS_CONTACTO))
        if fixos:
            raise ValueError(
                f"Os campos {fixos} têm parâmetro próprio ou não se alteram; "
                "retira-os de `extra`."
            )
        dados.update({k: int(v) if isinstance(v, bool) else v for k, v in extra.items()})
    return dados


_USOS_CONTACTO = ("is_billing", "is_commercial", "is_technical", "is_whatsapp", "send_email")


def _separar_telefone(contacto: str) -> tuple[str | None, str]:
    """"+351.211000000" -> ("351", "211000000"); sem indicativo -> (None, valor)."""
    texto = contacto.strip()
    if texto.startswith("+") and "." in texto:
        prefixo, numero = texto[1:].split(".", 1)
        return prefixo, numero
    return None, texto


async def _ler_contactos_cliente(
    client: OfficegestClient, id_cliente: int, tipo: str | None = None
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"limit": 250, "page": 1}
    if tipo is not None:
        params["filter[contact_type]"] = tipo
    contactos: list[dict[str, Any]] = []
    while True:
        resposta = await client.get(f"/entities/customers/{id_cliente}/contacts", params=params)
        if not isinstance(resposta, dict):
            break
        contactos.extend(resposta.get("data", []))
        if not resposta.get("meta", {}).get("has_more") or params["page"] >= 20:
            break
        params["page"] += 1
    return contactos


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def procurar_clientes(
        nome: str | None = None,
        nif: str | None = None,
        email: str | None = None,
        telefone: str | None = None,
        telemovel: str | None = None,
        id_cliente: int | None = None,
        com_moradas: bool | None = None,
        filtro_moradas: dict[str, dict[str, Any]] | None = None,
        excluir_consumidor_final: bool | None = None,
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
            com_moradas: `True` inclui em cada cliente as moradas
                adicionais ("addresses").
            filtro_moradas: só clientes com uma morada adicional que
                cumpra {campo: {operador: valor}}, ex. `{"city": {"eq":
                "Leiria"}}`; campos e operadores de `listar_moradas_cliente`.
                Inclui as moradas na resposta.
            excluir_consumidor_final: `True` deixa de fora o cliente
                genérico "Consumidor Final" configurado na empresa.
            limit: máximo de resultados por página (omissão da API: 15).
            page: número da página, a partir de 1 (omissão: 1).

        Returns:
            "clientes": lista de {"id", "name", "tax_id", "address",
            "city", "postal_code", "country_code", "active", "type" ("E"
            empresa, "I" empresário em nome individual, "P" particular);
            email/phone/mobile_phone só quando preenchidos; "addresses"
            com `com_moradas`}; "pagina", "por_pagina", "tem_mais" (sem
            total de registos).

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
        if filtro_moradas:
            # A API só aplica o filtro das moradas quando as inclui.
            com_moradas = True
            acrescentar_filtros(params, filtro_moradas, "address_filter[filter]")
        if com_moradas is not None:
            params["with_addresses"] = int(com_moradas)
        if excluir_consumidor_final is not None:
            params["exclude_final_customer"] = int(excluir_consumidor_final)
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
    async def listar_campos_obrigatorios_cliente() -> dict[str, Any]:
        """Campos que a criação de um cliente exige nesta empresa (`GET
        /entities/customers/required-fields`): nome e país mais os ativados
        na configuração de campos obrigatórios de clientes, com os nomes da
        API. Consulta antes de `criar_cliente` para pedir ao utilizador o que
        falta.

        Returns:
            {"campos_obrigatorios": ["name", "country_code", ...]}.
        """
        response = await client.get("/entities/customers/required-fields")
        data = response.get("data", {}) if isinstance(response, dict) else {}
        return {"campos_obrigatorios": data.get("required_fields", [])}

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
        inicio: str | None = None,
        fim: str | None = None,
        tipo_documento: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os movimentos de conta corrente de um cliente, documento a
        documento (faturas, recibos, notas de crédito...), do mais recente
        para o mais antigo, com débito, crédito e saldo acumulado (`GET
        /entities/customers/{id}/movements`).

        Para o total vendido por mês, usa `obter_vendas_mensais_cliente`;
        para só os documentos ainda por pagar, `listar_dividas_cliente`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            inicio: só documentos desde este dia, "AAAA-MM-DD".
            fim: só documentos até este dia, "AAAA-MM-DD".
            tipo_documento: só este tipo de documento, ex. "FT", "RE", "NC"
                (o "document_type" da resposta).
            limit: máximo de movimentos por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            "movimentos": lista de {"date", "document_type",
            "document_number", "state", "debit", "credit", "balance",
            "due_date", "total", "is_receipt"}; "saldo" (saldo atual da
            conta, não só da página); "pagina", "por_pagina", "tem_mais".

        Erros:
            404 se não existir cliente com esse ID. `ValueError` se uma
            data não for "AAAA-MM-DD" válida.
        """
        params: dict[str, Any] = {}
        if inicio is not None:
            validar_data_iso(inicio, "inicio")
            params["start_date"] = inicio
        if fim is not None:
            validar_data_iso(fim, "fim")
            params["end_date"] = fim
        if tipo_documento is not None:
            params["type"] = tipo_documento
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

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

        meta = response.get("meta", {})
        return {
            "movimentos": response.get("data", []),
            "saldo": meta.get("balance"),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_moradas_cliente(
        id_cliente: int,
        filtros: dict[str, dict[str, Any]] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as moradas adicionais de um cliente (ex. faturação,
        entrega) (`GET /entities/customers/{id}/addresses`). Não inclui a
        morada principal, que vem em `obter_cliente`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            filtros: {campo: {operador: valor}}, ex. `{"city": {"eq":
                "Leiria"}}`. description, address, city: eq, ct (contém),
                sw, ew; postal_code: eq, sw; country_code: eq, in (lista);
                phone, tax_id, contact: eq, ct; id: eq.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "moradas": lista de {"id" (usa em `obter_morada_cliente`/
            `atualizar_morada_cliente`), "description", "address", "city",
            "postal_code", "country_code", "contact"}; "pagina",
            "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        acrescentar_filtros(params, filtros)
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
                "mobile_phone", "fax", "tax_id" (outros são recusados).

        Returns:
            A morada criada, com o "id" atribuído.

        Erros:
            422 se faltar um campo obrigatório; ValueError se `extra` tiver
            um campo que a API não guarda numa morada de cliente.
        """
        dados: dict[str, Any] = {
            "description": descricao,
            "address": morada,
            "postal_code": codigo_postal,
            "city": cidade,
            "country_code": pais,
        }
        _recusar_campos_morada(extra)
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
                "phone", "mobile_phone", "fax", "tax_id" (outros são
                recusados).

        Returns:
            A morada completa já atualizada.

        Erros:
            404 se não existir o cliente ou a morada; ValueError se `extra`
            tiver um campo que a API não guarda numa morada de cliente.
        """
        _recusar_campos_morada(extra)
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
    async def listar_contactos_cliente(
        id_cliente: int,
        tipo: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os contactos (telefones, emails, sites, redes sociais) de
        um cliente, com o principal de cada tipo e os usos (faturação,
        comercial, técnico, WhatsApp, envio de documentos) (`GET
        /entities/customers/{id}/contacts`). O email e o telefone da
        ficha vêm também em `obter_cliente`; pessoas de contacto são
        outra coisa (`procurar_contactos`).

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            tipo: só contactos deste tipo: "phone", "mobile", "fax",
                "email", "website", "linkedin", "facebook", "instagram",
                "twitter" ou "youtube"; omissão todos.
            limit: máximo por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "contactos": lista de {"id" (usa em
            `atualizar_contacto_cliente`), "contact_type", "contact" (os
            telefones vêm como "+351.211000000"), "description",
            "preferential" (principal do tipo), "address_id" (só nos de
            uma morada), "is_billing", "is_commercial", "is_technical",
            "is_whatsapp", "send_email"}; "pagina", "por_pagina",
            "tem_mais".

        Erros:
            404 se não existir cliente com esse ID.
        """
        params: dict[str, Any] = {}
        if tipo is not None:
            params["filter[contact_type]"] = tipo
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        try:
            response = await client.get(
                f"/entities/customers/{id_cliente}/contacts", params=params
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum cliente com o ID {id_cliente} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        meta = response.get("meta", {})
        return {
            "contactos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def criar_contacto_cliente(
        id_cliente: int,
        tipo: str,
        valor: str,
        descricao: str | None = None,
        indicativo: str = "351",
        id_morada: int | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Acrescenta um contacto (telefone, email, site ou rede social) a
        um cliente (`POST /entities/customers/{id}/contacts`). Sem
        `confirm=True` só simula. A API não deixa apagar contactos: um
        contacto criado por engano só se corrige com
        `atualizar_contacto_cliente`. Um email com "send_email" passa a
        receber os documentos do cliente. Para tornar o contacto o
        principal do tipo, usa depois
        `atualizar_contacto_principal_cliente`.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            tipo: "phone", "mobile", "fax", "email", "website",
                "linkedin", "facebook", "instagram", "twitter" ou
                "youtube".
            valor: o número (sem indicativo), o email, o endereço do site
                ou o perfil da rede social.
            descricao: texto livre (ex. "Contabilidade").
            indicativo: indicativo do país sem "+", só para "phone",
                "mobile" e "fax"; omissão "351".
            id_morada: ID de uma morada do cliente ("id" de
                `listar_moradas_cliente`) a que o contacto pertence;
                omissão: contacto do cliente.
            extra: usos do contacto, com nomes da API e valor true/false:
                "is_billing", "is_commercial", "is_technical",
                "is_whatsapp", "send_email" (enviar documentos para este
                email).
            confirm: True cria de facto; omissão False (só simula).

        Returns:
            Com confirm=False, a simulação ("simulacao", "aviso",
            "pedido"). Com confirm=True, "criado" e "contacto" (o
            contacto criado, como em `listar_contactos_cliente`, ou null
            se não for possível identificá-lo).

        Erros:
            422 se o tipo ou o valor forem inválidos (ex. "Invalid
            Email", "Invalid contact number").
        """
        dados = _dados_contacto(tipo, valor, indicativo, descricao, id_morada, extra)
        endpoint = f"/entities/customers/{id_cliente}/contacts"
        if not confirm:
            return simular_escrita(
                f"acrescentar o contacto {tipo} '{valor}' ao cliente {id_cliente}",
                "POST",
                endpoint,
                dados,
            )
        await client.post(endpoint, json=dados)

        # A resposta não traz o ID do contacto criado: procura-o na lista.
        alvo = valor.strip().replace(" ", "").lower()
        candidatos = [
            c
            for c in await _ler_contactos_cliente(client, id_cliente, tipo)
            if str(c.get("contact", "")).replace(" ", "").lower().endswith(alvo)
        ]
        contacto = max(candidatos, key=lambda c: c.get("id") or 0) if candidatos else None
        return {"criado": True, "contacto": contacto}

    @mcp.tool()
    async def atualizar_contacto_cliente(
        id_cliente: int,
        id_contacto: int,
        valor: str | None = None,
        descricao: str | None = None,
        tipo: str | None = None,
        indicativo: str | None = None,
        id_morada: int | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Altera um contacto de um cliente (`POST
        /entities/customers/{id}/contacts/update`). Sem `confirm=True` só
        simula. Indica só o que muda: o resto é lido do contacto atual e
        reenviado, porque a API substitui o contacto inteiro (o que não
        se envia, como a descrição ou os usos, é apagado). Um contacto
        de outro cliente é recusado.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            id_contacto: ID do contacto ("id" de
                `listar_contactos_cliente`).
            valor: novo número (sem indicativo), email, endereço do site
                ou perfil; omissão: não muda.
            descricao: nova descrição; "" apaga-a; omissão: não muda.
            tipo: novo tipo (valores de `criar_contacto_cliente`); ao
                mudar o tipo, indica também `valor`. Omissão: não muda.
            indicativo: indicativo do país sem "+", só para telefones;
                omissão: o atual (ou "351").
            id_morada: ID da morada do cliente a que o contacto pertence
                ("id" de `listar_moradas_cliente`); omissão: não muda.
            extra: usos a mudar, com nomes da API e valor true/false:
                "is_billing", "is_commercial", "is_technical",
                "is_whatsapp", "send_email"; os não indicados mantêm-se.
            confirm: True altera de facto; omissão False (só simula).

        Returns:
            Com confirm=False, a simulação ("simulacao", "aviso",
            "pedido", "atual"). Com confirm=True, "atualizado" e
            "contacto" (o contacto já alterado, ou null se não aparecer
            na lista).

        Erros:
            403 se o contacto não for deste cliente. 422 se o tipo ou o
            valor forem inválidos.
        """
        try:
            contactos = await _ler_contactos_cliente(client, id_cliente)
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum cliente com o ID {id_cliente} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        atual = next((c for c in contactos if c.get("id") == id_contacto), None)
        if atual is None:
            raise ValueError(
                f"O cliente {id_cliente} não tem nenhum contacto com o ID {id_contacto}. "
                "Vê os contactos em `listar_contactos_cliente`."
            )

        tipo_atual = str(atual.get("contact_type", ""))
        tipo_final = tipo or tipo_atual
        if tipo_final != tipo_atual and valor is None:
            raise ValueError("Ao mudar o tipo do contacto, indica também o novo `valor`.")
        prefixo_atual, valor_atual = (
            _separar_telefone(str(atual.get("contact", "")))
            if tipo_atual in _TIPOS_TELEFONE
            else (None, str(atual.get("contact", "")))
        )
        usos = {k: int(bool(atual.get(k))) for k in _USOS_CONTACTO}
        if extra:
            usos.update(extra)
        dados = {
            "contact_id": id_contacto,
            **_dados_contacto(
                tipo_final,
                valor if valor is not None else valor_atual,
                indicativo or prefixo_atual or "351",
                descricao if descricao is not None else atual.get("description"),
                id_morada if id_morada is not None else atual.get("address_id"),
                usos,
            ),
        }
        endpoint = f"/entities/customers/{id_cliente}/contacts/update"
        if not confirm:
            return simular_escrita(
                f"alterar o contacto {id_contacto} do cliente {id_cliente}",
                "POST",
                endpoint,
                dados,
                atual=atual,
            )
        await client.post(endpoint, json=dados)

        # A resposta só traz um contador de linhas, que pode ser 0 mesmo
        # com a alteração feita: devolve o contacto lido de novo.
        contacto = next(
            (
                c
                for c in await _ler_contactos_cliente(client, id_cliente, tipo_final)
                if c.get("id") == id_contacto
            ),
            None,
        )
        return {"atualizado": True, "contacto": contacto}

    @mcp.tool()
    async def atualizar_contacto_principal_cliente(
        id_cliente: int,
        id_contacto: int,
        id_morada: int | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Torna um contacto o principal do seu tipo no cliente (`POST
        /entities/customers/{id}/contacts/set-main`); o anterior deixa de
        o ser. Só para "email", "phone" e "mobile". Sem `confirm=True` só
        simula. O email principal é, em regra, para onde seguem os
        documentos do cliente.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            id_contacto: ID do contacto ("id" de
                `listar_contactos_cliente`).
            id_morada: ID da morada do contacto, se for de uma morada
                ("address_id" de `listar_contactos_cliente`); omissão:
                contacto do cliente.
            confirm: True altera de facto; omissão False (só simula).

        Returns:
            Com confirm=False, a simulação ("simulacao", "aviso",
            "pedido"). Com confirm=True, {"atualizado": true}.

        Erros:
            403 se o contacto não existir ou for de outro cliente. 422 se
            o contacto não for email, telefone ou telemóvel.
        """
        dados: dict[str, Any] = {"contact_id": id_contacto}
        if id_morada is not None:
            dados["address_id"] = id_morada
        endpoint = f"/entities/customers/{id_cliente}/contacts/set-main"
        if not confirm:
            return simular_escrita(
                f"tornar o contacto {id_contacto} o principal do seu tipo no cliente "
                f"{id_cliente} (só {', '.join(_TIPOS_PRINCIPAL)})",
                "POST",
                endpoint,
                dados,
            )
        await client.post(endpoint, json=dados)
        return {"atualizado": True}

    @mcp.tool()
    async def listar_dividas_cliente(
        id_cliente: int,
        inicio: str | None = None,
        fim: str | None = None,
        filtros: dict[str, dict[str, Any]] | None = None,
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
            inicio: só documentos com data desde este dia, "AAAA-MM-DD".
            fim: só documentos com data até este dia, "AAAA-MM-DD".
            filtros: {campo: {operador: valor}}, ex. `{"days_late":
                {"lte": -30}}`. date, due_date, total, amount_to_pay,
                days_late: eq, gt, gte, lt, lte; type (ex. "FT"),
                document_number, payment_method: eq, ct (contém), sw, ew,
                in (lista).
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

        Erros:
            `ValueError` se uma data não for "AAAA-MM-DD" válida. 422 se um
            campo ou operador de `filtros` não for aceite.
        """
        params: dict[str, Any] = {}
        if inicio is not None:
            validar_data_iso(inicio, "inicio")
            params["filter[start_date]"] = inicio
        if fim is not None:
            validar_data_iso(fim, "fim")
            params["filter[end_date]"] = fim
        acrescentar_filtros(params, filtros)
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
    async def listar_areas_negocio_cliente(
        id_cliente: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as áreas de negócio associadas a um cliente (`GET
        /entities/customers/{id}/business-areas`). Normalmente vem vazia;
        a estrutura de cada área não está documentada.

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            limit: máximo de resultados por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            "areas": lista de áreas de negócio (pode vir vazia);
            "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            f"/entities/customers/{id_cliente}/business-areas",
            params=parametros_pagina(limit, page),
        )
        meta = response.get("meta", {})
        return {
            "areas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_campos_extra_cliente(
        id_cliente: int,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os campos extra (personalizados) definidos para clientes,
        com o valor de cada um neste cliente (`GET
        /entities/customers/{id}/extra-fields`).

        Args:
            id_cliente: ID interno do cliente ("id" de
                `procurar_clientes`).
            limit: máximo de campos por página (omissão da API: 50).
            page: número da página, a partir de 1.

        Returns:
            "campos": lista de {"id", "name", "group", "value" (vazio se
            nunca preenchido), "type_description" (ex. "number",
            "select"), "show_in_bill"}; "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            f"/entities/customers/{id_cliente}/extra-fields",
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
        filtros: dict[str, dict[str, Any]] | None = None,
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
            filtros: {campo: {operador: valor}}, ex. `{"brand_id": {"eq":
                3}}`. family_code, subfamily_code, subsubfamily_code,
                brand_id, article_type ("N"/"S"), payment_method_code,
                currency_code: eq, in (lista); article_id: eq, ct, sw, ew,
                in; value, discount: eq, gt, gte, lt, lte.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "precos": lista de regras (vazia se o cliente não tiver
            preços especiais); "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if id_artigo is not None:
            params["article_id"] = id_artigo
        acrescentar_filtros(params, filtros)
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
        areas_negocio: list[int] | None = None,
        so_consumidor_final: bool | None = None,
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
            areas_negocio: só clientes ligados a alguma destas áreas de
                negócio do CRM (IDs, ver `listar_areas_negocio_cliente`).
            so_consumidor_final: `True` devolve só o cliente genérico
                "Consumidor Final" configurado na empresa.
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
        acrescentar_filtros(params, filtros)
        if pesquisa is not None:
            params["search"] = pesquisa
        if areas_negocio:
            params["filter[business_areas][]"] = list(areas_negocio)
        if so_consumidor_final is not None:
            params["get_final_customer"] = int(so_consumidor_final)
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
