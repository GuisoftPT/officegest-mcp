"""Tools MCP para artigos e stock (`stocks`): pesquisa, detalhe, criação,
preços, famílias, armazéns, kits, lotes e contagens.
"""

from __future__ import annotations

import base64
import datetime
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from .. import audit
from ..client import OfficegestClient
from ._shared import (
    distinguir_linhas_repetidas,
    executar_eliminacao,
    mesclar_extra,
    nao_encontrado,
    normalizar_series_lote,
    obter_ou_404,
    registar_tools_eliminacao,
    segmento_artigo,
    simular_escrita,
    validar_data_iso,
)
from ..errors import OfficegestAPIError, OfficegestNotFoundError
from ..models.artigos import Artigo, ArtigoNovo

# Acima deste número de artigos, `consultar_precos_cliente` usa a variante
# `POST /stocks/pricesbycustomer` (a lista não cabe bem na query string).
_MAX_ARTIGOS_PRECOS_GET = 40

# Máximo de registos por página que a API aceita nas listagens.
_MAX_POR_PAGINA = 250

# As duas listagens da tabela de preços embutem o registo completo do
# colaborador que criou/alterou a regra (morada, contactos, dados bancários e
# de identificação) e a ficha inteira do artigo. O MCP não expõe nada disso:
# fica só o ID do colaborador e, dos outros objetos, id/descrição/nome.
_COLABORADOR_TABELA_PRECOS = ("created_by", "updated_by", "createdBy", "updatedBy")
_CAMPOS_RESUMO_OBJETO = ("id", "description", "name")


def _linha_tabela_precos(linha: Any) -> Any:
    if not isinstance(linha, dict):
        return linha
    limpa: dict[str, Any] = {}
    for chave, valor in linha.items():
        if chave in _COLABORADOR_TABELA_PRECOS:
            if chave in ("created_by", "updated_by"):
                id_colaborador = valor.get("id") if isinstance(valor, dict) else valor
                if id_colaborador is not None:
                    limpa.setdefault(f"{chave}_id", id_colaborador)
            continue
        if isinstance(valor, dict):
            limpa[chave] = {k: valor[k] for k in _CAMPOS_RESUMO_OBJETO if k in valor}
        elif isinstance(valor, list):
            continue
        else:
            limpa[chave] = valor
    return limpa


def _data_hora(valor: str | None, nome: str, hora: str) -> str | None:
    """Data "AAAA-MM-DD" ou data/hora "AAAA-MM-DD HH:MM:SS" no formato que os
    filtros de intervalo da tabela de preços exigem (com hora)."""
    if valor is None:
        return None
    texto = valor.strip()
    if len(texto) == 10:
        validar_data_iso(texto, nome)
        return f"{texto} {hora}"
    try:
        datetime.datetime.strptime(texto, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        raise ValueError(
            f"{nome}={valor!r}: usa \"AAAA-MM-DD\" ou \"AAAA-MM-DD HH:MM:SS\"."
        ) from None
    return texto


def _erro_lote_artigos(exc: OfficegestAPIError, tool_individual: str) -> OfficegestAPIError:
    """Erro claro para a falha conhecida das rotas de artigos em lote (a
    validação da lista não existe na API e recusa todos os pedidos)."""
    if exc.status_code != 422 or "min:1" not in f"{exc} {exc.body}":
        return exc
    return OfficegestAPIError(
        status_code=exc.status_code,
        message=(
            "A versão atual da API recusa sempre esta rota de artigos em lote "
            "(problema conhecido, a corrigir numa versão futura); nada foi gravado. "
            f"Faz um pedido por artigo com `{tool_individual}`."
        ),
        endpoint=exc.endpoint,
        body=exc.body,
    )


def _contagem_sem_linhas_lidas(resultado: dict[str, Any]) -> bool:
    """Resposta de `POST /stocks/recounts/{id}/lines` quando a API não leu a
    lista: nenhuma linha registada e uma só recusa sem artigo, código de
    barras nem quantidade (as linhas enviadas têm sempre artigo ou código de
    barras e quantidade)."""
    erros = resultado.get("lines_error")
    return (
        not resultado.get("lines_success")
        and isinstance(erros, list)
        and len(erros) == 1
        and isinstance(erros[0], dict)
        and all(erros[0].get(campo) is None for campo in ("article_id", "barcode", "quantity"))
    )


def _parametros(**valores: Any) -> dict[str, Any]:
    """Parâmetros de pesquisa sem os omitidos (`None`)."""
    return {chave: valor for chave, valor in valores.items() if valor is not None}


def _linhas_stock(linhas: list[Any]) -> list[Any]:
    """Linhas de movimentos e contagens com os nomes que estas rotas usam:
    "article_id" (aceita "idarticle"), "serial" e "lot" (aceita os nomes das
    compras, "serialnumbers" e "lote")."""
    linhas = [
        {("article_id" if k == "idarticle" and "article_id" not in linha else k): v for k, v in linha.items()}
        if isinstance(linha, dict) else linha
        for linha in linhas
    ]
    return normalizar_series_lote(linhas, "serial", "lot")


def _validar_lista_objetos(valores: list[Any], nome: str, exemplo: str) -> None:
    if not valores:
        raise ValueError(f"{nome} não pode estar vazia; ex. {exemplo}.")
    for indice, valor in enumerate(valores):
        if not isinstance(valor, dict):
            raise ValueError(f"{nome}[{indice}] tem de ser um objeto, ex. {exemplo}.")


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def procurar_artigos(
        texto: str | None = None,
        id_artigo: str | None = None,
        descricao: str | None = None,
        familia_id: str | None = None,
        id_subfamilia: str | None = None,
        codigo_barras: str | None = None,
        tipo_artigo: str | None = None,
        ativo: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Pesquisa artigos por texto parcial (na referência, descrição ou código
        de barras), referência exata, descrição exata, código de barras, família
        ou estado e devolve campos resumidos (`GET /stocks/articles/search`).
        Para a ficha completa (preços, stock, unidade, IVA) usa `obter_artigo`; para
        artigos que são kits, `listar_artigos_kit`; para filtrar por preço, stock,
        marca ou data de alteração, `listar_artigos`.

        Args:
            texto: pesquisa parcial, ex. "filtro" ou "OX11"; encontra o texto na
                referência, na descrição ou no código de barras.
            id_artigo: referência exata do artigo (string, nem sempre numérica, ex.
                "REF-001").
            descricao: descrição COMPLETA do artigo, sem distinguir maiúsculas; uma
                palavra solta não encontra nada (para isso usa `texto`).
            familia_id: código da família (string curta, ex. "01"), campo "id" de
                `listar_familias`.
            id_subfamilia: código da subfamília, campo "id" de `listar_subfamilias`.
            codigo_barras: código de barras exato (ex. lido por um leitor); também
                encontra os códigos de barras adicionais do artigo.
            tipo_artigo: só artigos deste tipo: "S" serviço (ex. mão-de-obra),
                "N" normal (com stock); outros tipos em "article_type" de
                `obter_artigo`.
            ativo: True só ativos, False só inativos; omitido devolve ambos.
            limit: máximo de resultados por página (omissão da API: 15).
            page: número da página, a partir de 1 (omissão: 1).

        Returns:
            "artigos": lista com id (referência, usa nas outras tools), description,
            article_type, active, barcode, barcodes (todos os códigos de barras) e
            use_lots, quando a API os devolve. "pagina",
            "por_pagina", "tem_mais" (sem total).
        """
        params: dict[str, Any] = {}
        if texto is not None:
            # A API exige o texto em Base64 neste filtro.
            params["txt"] = base64.b64encode(texto.encode("utf-8")).decode("ascii")
        if id_artigo is not None:
            params["id"] = id_artigo
        if descricao is not None:
            params["description"] = descricao
        if familia_id is not None:
            params["family_id"] = familia_id
        if id_subfamilia is not None:
            params["sub_family_id"] = id_subfamilia
        if codigo_barras is not None:
            # Como o texto, o código de barras vai em Base64.
            params["barcode"] = base64.b64encode(codigo_barras.encode("utf-8")).decode("ascii")
        if tipo_artigo is not None:
            params["article_type"] = tipo_artigo
        if ativo is not None:
            params["active"] = ativo
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/stocks/articles/search", params=params)
        meta = response.get("meta", {})
        artigos = [
            Artigo(**item).model_dump(exclude_none=True)
            for item in response.get("data", [])
        ]

        return {
            "artigos": artigos,
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_artigo(id_artigo: str) -> dict[str, Any]:
        """Ficha completa de um artigo pela referência: preços, stock total, unidade de
        medida e IVA (`GET /stocks/articles/{id}`).
        Para stock por armazém usa `listar_stock_armazens_artigo`; para o preço de um
        cliente, `consultar_precos_cliente`. Não é garantido se
        `cost_price`/`selling_price` incluem IVA (nos documentos o preço equivalente é
        sem IVA).

        Args:
            id_artigo: referência do artigo (string, ex. "REF-001"), campo "id" de
                `procurar_artigos`.

        Returns:
            id, description, article_type, cost_price, selling_price, stock_quantity,
            measurement_unit_id, vat_id (taxa em `listar_tabela_apoio(tabela="taxas_iva")`), active,
            use_lots, use_serial_numbers, entre outros.

        Erros:
            404 se não existir artigo com essa referência.
        """
        try:
            response = await client.get(f"/stocks/articles/{segmento_artigo(id_artigo)}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum artigo com o ID '{id_artigo}' no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return Artigo(**response["data"]).model_dump(exclude_none=True)

    @mcp.tool()
    async def consultar_stock(
        id_artigo: str | None = None,
        id_armazem: int | None = None,
        codigo_barras: str | None = None,
    ) -> dict[str, Any]:
        """Quantidade em stock de UM artigo, total e por armazém (só IDs de armazém, sem
        nomes), com quantidades encomendadas (`GET /stocks/quantities/search`).
        Para nomes de armazém, mínimos/máximos e localização usa
        `listar_stock_armazens_artigo`; para o stock de vários artigos ou de um
        armazém inteiro, `listar_quantidades_stock`. Artigo inexistente ou sem stock
        dá quantidade_total=0 e armazens=[] (valida com `obter_artigo`).

        Args:
            id_artigo: referência do artigo (string, ex. "REF-001"), de
                `procurar_artigos`. Indica esta ou `codigo_barras`.
            id_armazem: ID numérico do armazém (de `listar_armazens`) para restringir
                a um só; omitido devolve todos os armazéns com stock registado.
            codigo_barras: código de barras do artigo, em vez da referência (inclui
                os códigos adicionais e os prefixos de balança); se for de vários
                artigos, devolve o primeiro com stock.

        Returns:
            "artigo_id", "quantidade_total" e "armazens": lista de {"armazem_id",
            "quantidade", "quantidade_encomendada_cliente",
            "quantidade_encomendada_fornecedor"}.
        """
        if id_artigo is None and codigo_barras is None:
            raise ValueError("Indica id_artigo ou codigo_barras.")
        params: dict[str, Any] = {}
        if id_artigo is not None:
            params["article_id"] = id_artigo
        if codigo_barras is not None:
            # A API exige o código de barras em Base64 neste filtro.
            params["barcode"] = base64.b64encode(codigo_barras.encode("utf-8")).decode("ascii")
        if id_armazem is not None:
            params["warehouse_id"] = id_armazem

        response = await client.get("/stocks/quantities/search", params=params)
        linhas = response.get("data", [])
        if not linhas:
            return {"artigo_id": id_artigo,"quantidade_total": 0, "armazens": []}

        linha = linhas[0]
        armazens = [
            {
                "armazem_id": w.get("warehouse_id"),
                "quantidade": w.get("quantity"),
                "quantidade_encomendada_cliente": w.get("quantity_order_customer"),
                "quantidade_encomendada_fornecedor": w.get("quantity_order_supplier"),
            }
            for w in linha.get("warehouses", [])
        ]

        return {
            "artigo_id": linha.get("article_id", id_artigo),
            "quantidade_total": linha.get("total_quantity"),
            "armazens": armazens,
        }

    @mcp.tool()
    async def criar_artigo(
        id_artigo: str,
        descricao: str,
        tipo_artigo: str,
        vat_id: str,
        unidade_medida_id: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um artigo novo (`POST /stocks/articles`). A referência (`id_artigo`) é
        escolhida por ti, não é atribuída automaticamente; os 5 argumentos nomeados
        são os únicos obrigatórios.
        O stock não se define aqui: `stock_quantity` em `extra` é ignorado e o artigo
        fica com stock 0. Preços negativos em `extra` são aceites sem validação.

        Args:
            id_artigo: referência do novo artigo (ex. "REF-001"), única. Sem "/" nem
                espaços: a API aceita-os, mas o artigo fica inacessível às outras
                tools (o ID vai no caminho do URL); esta tool rejeita-os com
                ValueError.
            descricao: descrição do artigo (é o valor exato que `procurar_artigos`
                pesquisa).
            tipo_artigo: código do tipo de artigo, exatamente 1 carácter (ex. "N"). A
                API trunca valores mais longos ao 1.º carácter sem erro, podendo
                gravar outro tipo; a tool rejeita-os com ValueError.
            vat_id: código de IVA (ex. "N" = taxa normal 23%); vê os códigos do tenant
                em `listar_tabela_apoio(tabela="taxas_iva")`.
            unidade_medida_id: código da unidade de medida (ex. "UN"), campo "id" de
                `listar_unidades_medida`.
            extra: campos opcionais da API (ex. "selling_price", "cost_price",
                "barcode", "family_id"; "sub_family_id" exige "family_id", de
                `listar_familias`/`listar_subfamilias`). Preços negativos são
                aceites sem validação; "stock_quantity" é ignorado.

        Returns:
            O artigo criado, no formato de `obter_artigo`.

        Erros:
            Falha se a referência já existir. 422 se faltar um campo obrigatório ou
            `vat_id`/`unidade_medida_id` forem inválidos. ValueError local se
            `id_artigo` tiver "/" ou espaço, ou `tipo_artigo` não tiver exatamente 1
            carácter.
        """
        if len(tipo_artigo) != 1:
            raise ValueError(
                f"tipo_artigo={tipo_artigo!r} tem {len(tipo_artigo)} "
                "caracteres — a API trunca este campo em silêncio para o "
                "1º caractere, que pode corresponder a outro tipo. Usa "
                "exatamente 1 caractere (ex. 'N')."
            )
        if "/" in id_artigo or " " in id_artigo:
            raise ValueError(
                f"id_artigo={id_artigo!r} contém '/' ou espaço — "
                "a API aceita a criação, mas o artigo fica inacessível "
                "depois (um '/' parte o caminho usado por obter_artigo e "
                "atualizar_artigo; um espaço dá um 403 enganador). Escolhe "
                "um id_artigo sem estes caracteres."
            )

        dados: dict[str, Any] = {
            "id": id_artigo,
            "description": descricao,
            "article_type": tipo_artigo,
            "vat_id": vat_id,
            "measurement_unit_id": unidade_medida_id,
        }
        ArtigoNovo(**dados)

        mesclar_extra(dados, extra)

        response = await client.post("/stocks/articles", json=dados)
        return Artigo(**response["data"]).model_dump(exclude_none=True)

    @mcp.tool()
    async def atualizar_artigo(
        id_artigo: str,
        descricao: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Altera campos de um artigo existente e devolve a ficha completa atualizada
        (`PATCH /stocks/articles/{id}`; a tool faz um GET a seguir, porque o PATCH não
        devolve corpo).
        Para desativar um artigo com histórico usa `extra={"active": false}`; para
        mínimos/máximos por armazém, `atualizar_stock_armazem_artigo`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            descricao: nova descrição; omitida mantém a atual.
            extra: outros campos da API a alterar (ex. "selling_price", "cost_price",
                "barcode", "active", "family_id"; "sub_family_id" exige
                "family_id").

        Returns:
            O artigo completo, no formato de `obter_artigo`.

        Erros:
            404 se não existir artigo com essa referência.
        """
        dados: dict[str, Any] = {}
        if descricao is not None:
            dados["description"] = descricao
        mesclar_extra(dados, extra)

        try:
            await client.patch(f"/stocks/articles/{segmento_artigo(id_artigo)}", json=dados)
            response = await client.get(f"/stocks/articles/{segmento_artigo(id_artigo)}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum artigo com o ID '{id_artigo}' no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return Artigo(**response["data"]).model_dump(exclude_none=True)

    async def _com_nome_atual(endpoint: str, extra: dict[str, Any]) -> dict[str, Any]:
        """Corpo do PATCH de famílias: a API exige "name"; sem ele, usa o atual."""
        dados = dict(extra)
        if "name" not in dados:
            atual = await client.get(endpoint)
            nome = (atual.get("data") or {}).get("name") if isinstance(atual, dict) else None
            if nome is not None:
                dados["name"] = nome
        return dados

    @mcp.tool()
    async def listar_familias(
        pesquisa: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as famílias de artigos, o 1.º nível da hierarquia família >
        subfamília > sub-subfamília (`GET /stocks/families`).
        O "id" de cada família é o `id_familia` de `listar_subfamilias` e o
        `familia_id` de `procurar_artigos`.

        Args:
            pesquisa: texto contido no nome da família (sem distinguir maiúsculas).
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "familias": lista de {"id" (código curto, ex. "01"), "name",
            "commission_percentage", "min_profit_margin"}. "pagina", "por_pagina",
            "tem_mais" (sem total).
        """
        params = _parametros(search=pesquisa, limit=limit, page=page)
        response = await client.get("/stocks/families", params=params)
        meta = response.get("meta", {})
        return {
            "familias": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_familia(id_familia: str) -> dict[str, Any]:
        """Detalhe de uma família de artigos pelo código (`GET /stocks/families/{id}`).
        Para listar todas usa `listar_familias`.

        Args:
            id_familia: código da família (ex. "01"), campo "id" de `listar_familias`.

        Returns:
            "id", "name", "commission_percentage", "min_profit_margin".

        Erros:
            404 se não existir família com esse código.
        """
        try:
            response = await client.get(f"/stocks/families/{id_familia}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma família de artigos com o código '{id_familia}' no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_familia(
        id_familia: str,
        nome: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria uma família de artigos, o 1.º nível da hierarquia (`POST
        /stocks/families`). O código é escolhido por ti, até 3 caracteres (a API
        rejeita códigos maiores com 422).
        Para subníveis usa `criar_subfamilia` e `criar_subsubfamilia`.

        Args:
            id_familia: código da nova família, único, até 3 caracteres (ex. "01").
            nome: nome da família.
            extra: campos opcionais "commission_percentage", "min_profit_margin". Aqui
                a API aceita valores negativos sem validação.

        Returns:
            A família criada.

        Erros:
            422 se faltar um campo obrigatório, o código já existir ou exceder 3
            caracteres.
        """
        dados: dict[str, Any] = {"id": id_familia, "name": nome}
        mesclar_extra(dados, extra)

        response = await client.post("/stocks/families", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_familia(
        id_familia: str,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera o nome ou as percentagens de uma família de artigos existente (`PATCH
        /stocks/families/{id}`). O código ("id") não pode ser alterado. A API exige
        sempre o nome: sem "name" em `extra`, a tool reenvia o nome atual.

        Args:
            id_familia: código da família (ex. "01"), campo "id" de `listar_familias`.
            extra: campos a alterar: "name", "commission_percentage",
                "min_profit_margin".

        Returns:
            A família atualizada.

        Erros:
            404 se não existir família com esse código.
        """
        try:
            dados = await _com_nome_atual(f"/stocks/families/{id_familia}", extra)
            response = await client.patch(f"/stocks/families/{id_familia}", json=dados)
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma família de artigos com o código '{id_familia}' no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_subfamilias(
        id_familia: str,
        pesquisa: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as subfamílias de uma família, o 2.º nível da hierarquia (`GET
        /stocks/families/{id}/subfamilies`).
        O "id" devolvido só identifica a subfamília em conjunto com o código da
        família: usa os dois em `obter_subfamilia`, `atualizar_subfamilia` e
        `listar_subsubfamilias`.

        Args:
            id_familia: código da família-mãe (ex. "01"), campo "id" de
                `listar_familias`.
            pesquisa: texto contido no nome da subfamília.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "subfamilias": lista de {"id", "name", "family_id", "parent_id",
            "min_profit_margin"}. "pagina", "por_pagina", "tem_mais" (sem total).
        """
        params = _parametros(search=pesquisa, limit=limit, page=page)
        response = await client.get(
            f"/stocks/families/{id_familia}/subfamilies", params=params
        )
        meta = response.get("meta", {})
        return {
            "subfamilias": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_subfamilia(id_familia: str, id_subfamilia: str) -> dict[str, Any]:
        """Detalhe de uma subfamília, identificada pelo par família + subfamília (`GET
        /stocks/families/{id}/subfamilies/{sub}`).

        Args:
            id_familia: código da família-mãe, campo "id" de `listar_familias`.
            id_subfamilia: código da subfamília, campo "id" de `listar_subfamilias`.

        Returns:
            A subfamília, com os campos de `listar_subfamilias`.

        Erros:
            404 se a família ou a subfamília não existirem.
        """
        try:
            response = await client.get(
                f"/stocks/families/{id_familia}/subfamilies/{id_subfamilia}"
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe subfamília '{id_subfamilia}' na família "
                    f"'{id_familia}' no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_subfamilia(
        id_familia: str,
        id_subfamilia: str,
        nome: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria uma subfamília dentro de uma família existente, o 2.º nível da hierarquia
        (`POST /stocks/families/{id}/subfamilies`). O código é escolhido por ti.

        Args:
            id_familia: código da família-mãe, que tem de existir (campo "id" de
                `listar_familias`).
            id_subfamilia: código da nova subfamília, único dentro da família.
            nome: nome da subfamília.
            extra: campos opcionais adicionais da API.

        Returns:
            A subfamília criada.

        Erros:
            422 se faltar um campo obrigatório. 404 se a família não existir.
        """
        dados: dict[str, Any] = {"id": id_subfamilia, "name": nome}
        mesclar_extra(dados, extra)

        response = await client.post(
            f"/stocks/families/{id_familia}/subfamilies", json=dados
        )
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_subfamilia(
        id_familia: str,
        id_subfamilia: str,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera uma subfamília existente (`PATCH
        /stocks/families/{id}/subfamilies/{sub}`). O código não pode ser alterado.
        A API exige sempre o nome: sem "name" em `extra`, a tool reenvia o atual.

        Args:
            id_familia: código da família-mãe, campo "id" de `listar_familias`.
            id_subfamilia: código da subfamília, campo "id" de `listar_subfamilias`.
            extra: campos a alterar: "name", "commission_percentage",
                "min_profit_margin".

        Returns:
            A subfamília atualizada.

        Erros:
            404 se a família ou a subfamília não existirem.
        """
        try:
            endpoint = f"/stocks/families/{id_familia}/subfamilies/{id_subfamilia}"
            response = await client.patch(
                endpoint, json=await _com_nome_atual(endpoint, extra)
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe subfamília '{id_subfamilia}' na família "
                    f"'{id_familia}' no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_subsubfamilias(
        id_familia: str,
        id_subfamilia: str,
        pesquisa: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as sub-subfamílias de uma subfamília, o 3.º e último nível da hierarquia
        (`GET /stocks/families/{id}/subfamilies/{sub}/subsubfamilies`).
        Precisa dos códigos da família (de `listar_familias`) e da subfamília (de
        `listar_subfamilias`).

        Args:
            id_familia: código da família-avó, campo "id" de `listar_familias`.
            id_subfamilia: código da subfamília-mãe, campo "id" de
                `listar_subfamilias`.
            pesquisa: texto contido no nome da sub-subfamília.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "subsubfamilias": lista de {"id", "name", "family_id", "sub_family_id",
            "parent_id", "min_profit_margin"}. "sub_family_id" e "parent_id" são a
            concatenação família+subfamília (ex. "AB01"), não o código da subfamília:
            não os uses como `id_subfamilia`. "pagina", "por_pagina", "tem_mais" (sem
            total).
        """
        params = _parametros(search=pesquisa, limit=limit, page=page)
        response = await client.get(
            f"/stocks/families/{id_familia}/subfamilies/{id_subfamilia}/subsubfamilies",
            params=params,
        )
        meta = response.get("meta", {})
        return {
            "subsubfamilias": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_subsubfamilia(
        id_familia: str, id_subfamilia: str, id_subsubfamilia: str
    ) -> dict[str, Any]:
        """Detalhe de uma sub-subfamília, identificada pelos três códigos (`GET
        /stocks/families/{id}/subfamilies/{sub}/subsubfamilies/{subsub}`).

        Args:
            id_familia: código da família-avó, campo "id" de `listar_familias`.
            id_subfamilia: código da subfamília-mãe, campo "id" de
                `listar_subfamilias`.
            id_subsubfamilia: código da sub-subfamília, campo "id" de
                `listar_subsubfamilias`.

        Returns:
            A sub-subfamília, com os campos de `listar_subsubfamilias`.

        Erros:
            404 se algum dos três códigos não existir.
        """
        try:
            response = await client.get(
                f"/stocks/families/{id_familia}/subfamilies/{id_subfamilia}"
                f"/subsubfamilies/{id_subsubfamilia}"
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe sub-subfamília '{id_subsubfamilia}' em "
                    f"'{id_familia}/{id_subfamilia}' no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_subsubfamilia(
        id_familia: str,
        id_subfamilia: str,
        id_subsubfamilia: str,
        nome: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria uma sub-subfamília dentro de uma subfamília existente, o 3.º nível da
        hierarquia (`POST /stocks/families/{id}/subfamilies/{sub}/subsubfamilies`). O
        código é escolhido por ti.

        Args:
            id_familia: código da família-avó, que tem de existir (de
                `listar_familias`).
            id_subfamilia: código da subfamília-mãe, que tem de existir (de
                `listar_subfamilias`).
            id_subsubfamilia: código da nova sub-subfamília, único dentro da
                subfamília.
            nome: nome da sub-subfamília.
            extra: campos opcionais adicionais da API.

        Returns:
            A sub-subfamília criada.

        Erros:
            422 se faltar um campo obrigatório. 404 se a família ou a subfamília não
            existirem.
        """
        dados: dict[str, Any] = {"id": id_subsubfamilia, "name": nome}
        mesclar_extra(dados, extra)

        response = await client.post(
            f"/stocks/families/{id_familia}/subfamilies/{id_subfamilia}/subsubfamilies",
            json=dados,
        )
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_subsubfamilia(
        id_familia: str,
        id_subfamilia: str,
        id_subsubfamilia: str,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera uma sub-subfamília existente (`PATCH
        /stocks/families/{id}/subfamilies/{sub}/subsubfamilies/{subsub}`). O código
        não pode ser alterado. A API exige sempre o nome: sem "name" em `extra`, a
        tool reenvia o atual.

        Args:
            id_familia: código da família-avó, campo "id" de `listar_familias`.
            id_subfamilia: código da subfamília-mãe, campo "id" de
                `listar_subfamilias`.
            id_subsubfamilia: código da sub-subfamília, campo "id" de
                `listar_subsubfamilias`.
            extra: campos a alterar: "name", "commission_percentage",
                "min_profit_margin".

        Returns:
            A sub-subfamília atualizada.

        Erros:
            404 se algum dos três códigos não existir.
        """
        try:
            endpoint = (
                f"/stocks/families/{id_familia}/subfamilies/{id_subfamilia}"
                f"/subsubfamilies/{id_subsubfamilia}"
            )
            response = await client.patch(
                endpoint, json=await _com_nome_atual(endpoint, extra)
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=(
                    f"Não existe sub-subfamília '{id_subsubfamilia}' em "
                    f"'{id_familia}/{id_subfamilia}' no Officegest."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_movimentos_stock(
        tipo_movimento: str | None = None,
        id_armazem_entrada: int | None = None,
        id_armazem_saida: int | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista os cabeçalhos dos movimentos de stock (entradas, saídas,
        transferências), com filtro por tipo, armazém e datas (`GET
        /stocks/movements`). A API não filtra por artigo: as linhas de artigo de
        cada movimento estão em `obter_movimento_stock`; para o significado dos
        códigos de tipo usa `listar_tipos_movimento_stock`.
        Paginação por cursor: repete com `cursor` = "seguinte" enquanto
        "tem_mais" for true.

        Args:
            tipo_movimento: código do tipo ("id" de `listar_tipos_movimento_stock`,
                ex. "ER").
            id_armazem_entrada: só movimentos que entram neste armazém ("id" de
                `listar_armazens`).
            id_armazem_saida: só movimentos que saem deste armazém.
            data_inicio: data do movimento a partir de, "AAAA-MM-DD".
            data_fim: data do movimento até, "AAAA-MM-DD".
            limit: máximo de resultados por página (omissão 50, máximo 250).
            cursor: valor de "seguinte" da página anterior; omite na primeira.

        Returns:
            "movimentos": lista com id (usa em `obter_movimento_stock`), description,
            movement_type ({id, description, type: "E" entrada, "S" saída}),
            warehouse_enter/warehouse_exit (armazém ou null), annulled, date,
            register_date. "seguinte" (cursor da página seguinte ou null),
            "tem_mais", "por_pagina".

        Erros:
            ValueError se uma data não for "AAAA-MM-DD". 422 se o cursor tiver sido
            alterado.
        """
        for valor, nome in ((data_inicio, "data_inicio"), (data_fim, "data_fim")):
            if valor is not None:
                validar_data_iso(valor, nome)
        params = _parametros(
            movement_type_id=tipo_movimento,
            warehouse_enter_id=id_armazem_entrada,
            warehouse_exit_id=id_armazem_saida,
            limit=limit,
            cursor=cursor,
        )
        if data_inicio is not None:
            params["filter[start_date]"] = data_inicio
        if data_fim is not None:
            params["filter[end_date]"] = data_fim

        response = await client.get("/stocks/movements", params=params)
        meta = response.get("meta", {})
        return {
            "movimentos": response.get("data", []),
            "seguinte": meta.get("next"),
            "tem_mais": meta.get("has_more"),
            "por_pagina": meta.get("per_page"),
        }

    @mcp.tool()
    async def listar_armazens(
        id_armazem: int | None = None,
        pesquisa: str | None = None,
        ativo: bool | None = None,
        disponivel_marcacoes: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os armazéns ou, com `id_armazem`, as localizações (prateleiras/zonas)
        dentro de um armazém (`GET /tables/warehouses`).
        Na aplicação o armazém pode aparecer como "Loja": é a mesma entidade. O "id"
        devolvido é o `id_armazem` das tools de stock.

        Args:
            id_armazem: ID numérico de um armazém (campo "id" desta lista). Omitido
                lista os armazéns; indicado lista as localizações desse armazém (`GET
                /tables/warehouses/{id}/locations`).
            pesquisa: texto contido no nome do armazém (ou da localização, com
                `id_armazem`).
            ativo: True só armazéns ativos, False só inativos (ignorado com
                `id_armazem`).
            disponivel_marcacoes: True só armazéns disponíveis para marcações de
                oficina (ignorado com `id_armazem`).
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            Sem `id_armazem`: "armazens": lista de {"id", "name", "address", "city",
            "postal_code", "is_active", "is_available_scheduling"}. Com `id_armazem`:
            "localizacoes": lista de localizações. "pagina", "por_pagina", "tem_mais"
            (sem total).
        """
        if id_armazem is not None:
            response = await client.get(
                f"/tables/warehouses/{id_armazem}/locations",
                params=_parametros(search=pesquisa, limit=limit, page=page),
            )
            meta = response.get("meta", {})
            return {
                "localizacoes": response.get("data", []),
                "pagina": meta.get("current_page"),
                "por_pagina": meta.get("per_page"),
                "tem_mais": meta.get("has_more"),
            }

        params = _parametros(
            search=pesquisa,
            is_active=ativo,
            is_available_scheduling=disponivel_marcacoes,
            limit=limit,
            page=page,
        )
        response = await client.get("/tables/warehouses", params=params)
        meta = response.get("meta", {})
        return {
            "armazens": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def consultar_precos_cliente(
        id_cliente: int,
        ids_artigo: list[str],
    ) -> dict[str, Any]:
        """Preço final que um cliente paga por um ou mais artigos, já com as tabelas de
        preço e descontos atribuídos a esse cliente (`GET
        /stocks/pricesbycustomer/{cliente}`). Usa antes de faturar. Com mais de 40
        artigos, o pedido passa a `POST /stocks/pricesbycustomer` (mesma resposta).
        Para as regras de preço configuradas do cliente usa
        `listar_tabela_precos_cliente`; para as campanhas de um artigo,
        `listar_campanhas_preco_artigo`; preço base em `obter_artigo`.

        Args:
            id_cliente: ID interno numérico do cliente, campo "id" de
                `procurar_clientes`.
            ids_artigo: lista de referências de artigo (ex. ["REF-001", "REF-002"]),
                pelo menos uma.

        Returns:
            "cliente" com nomes internos: "codterc" (= ID), "nome", "st_id_price"
            (tabela especial, ou null). "artigos": lista de {"article_id", "price"
            (para este cliente, sem IVA), "net_price", "vat" (taxa %), "origin"
            ("tabartigos" = preço normal), "discounts" (até 5 níveis)}.

        Erros:
            404 se o cliente não existir. 422 se `ids_artigo` estiver vazio.
        """
        if len(ids_artigo) > _MAX_ARTIGOS_PRECOS_GET:
            response = await client.post(
                "/stocks/pricesbycustomer",
                json={"customer_id": id_cliente, "articles": ids_artigo},
            )
        else:
            response = await client.get(
                f"/stocks/pricesbycustomer/{id_cliente}",
                params={"articles[]": ids_artigo},
            )
        dados = response.get("data", {})
        return {
            "cliente": dados.get("customer", {}),
            "artigos": dados.get("articles", []),
        }

    @mcp.tool()
    async def listar_marcas_artigo(
        pesquisa: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as marcas de artigos (`GET /stocks/brands`). Não inclui marcas de
        viatura, que são outra tabela: para essas usa `listar_marcas_viatura`.

        Args:
            pesquisa: texto contido no nome da marca (ex. "bosch").
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "marcas": lista de {"id" (ID numérico, usa em
            `obter_marca_artigo`/`atualizar_marca_artigo`), "name", "observations",
            "is_exclusive", "min_profit_margin"}. "pagina", "por_pagina", "tem_mais"
            (sem total).
        """
        params = _parametros(search=pesquisa, limit=limit, page=page)
        response = await client.get("/stocks/brands", params=params)
        meta = response.get("meta", {})
        return {
            "marcas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_marca_artigo(id_marca: int) -> dict[str, Any]:
        """Detalhe de uma marca de artigo (`GET /stocks/brands/{id}`). Para marcas de
        viatura usa `listar_marcas_viatura`.

        Args:
            id_marca: ID numérico da marca, campo "id" de `listar_marcas_artigo`.

        Returns:
            A marca, com os campos de `listar_marcas_artigo`.

        Erros:
            404 se não existir marca com esse ID.
        """
        try:
            response = await client.get(f"/stocks/brands/{id_marca}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma marca de artigo com o ID {id_marca} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_marca_artigo(
        nome: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria uma marca de artigos (`POST /stocks/brands`); só o nome é obrigatório.
        Não serve para marcas de viatura (domínio Oficina, sem tool de criação).

        Args:
            nome: nome da marca.
            extra: campos opcionais "observations", "is_exclusive",
                "min_profit_margin" (a API exige 0 a 100).

        Returns:
            A marca criada, com o "id" atribuído.

        Erros:
            422 se faltar o nome.
        """
        dados: dict[str, Any] = {"name": nome}
        mesclar_extra(dados, extra)

        response = await client.post("/stocks/brands", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_marca_artigo(
        id_marca: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera uma marca de artigo existente (`PATCH /stocks/brands/{id}`). A resposta
        traz só os campos alterados mais "id"/"updated_at"; para o registo completo
        usa `obter_marca_artigo`.

        Args:
            id_marca: ID numérico da marca, campo "id" de `listar_marcas_artigo`.
            extra: campos a alterar: "name", "observations", "is_exclusive",
                "min_profit_margin".

        Returns:
            Os campos alterados, "id" e "updated_at".

        Erros:
            404 se não existir marca com esse ID.
        """
        try:
            response = await client.patch(f"/stocks/brands/{id_marca}", json=extra)
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma marca de artigo com o ID {id_marca} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_unidades_medida(
        nome: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as unidades de medida (`GET /stocks/measurement-units`). O "id" de cada
        uma é o `unidade_medida_id` de `criar_artigo`.

        Args:
            nome: texto contido no nome da unidade (ex. "litro").
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "unidades": lista de {"id" (código até 3 caracteres, ex. "UN"), "name"}.
            "pagina", "por_pagina", "tem_mais" (sem total).
        """
        params = _parametros(limit=limit, page=page)
        if nome is not None:
            params["filter[name][like]"] = nome
        response = await client.get("/stocks/measurement-units", params=params)
        meta = response.get("meta", {})
        return {
            "unidades": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_unidade_medida(id_unidade: str) -> dict[str, Any]:
        """Detalhe de uma unidade de medida pelo código (`GET
        /stocks/measurement-units/{id}`). Para listar todas usa
        `listar_unidades_medida`.

        Args:
            id_unidade: código da unidade (ex. "UN", não numérico), campo "id" de
                `listar_unidades_medida`.

        Returns:
            "id", "name".

        Erros:
            404 se não existir unidade com esse código.
        """
        try:
            response = await client.get(f"/stocks/measurement-units/{id_unidade}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma unidade de medida com o código '{id_unidade}' no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_unidade_medida(id_unidade: str, nome: str) -> dict[str, Any]:
        """Cria uma unidade de medida (`POST /stocks/measurement-units`).
        A API trunca em silêncio códigos com mais de 3 bytes (e corrompe caracteres
        multi-byte), gravando um código diferente do pedido; por isso a tool rejeita
        esses códigos antes de chamar a API.

        Args:
            id_unidade: código da nova unidade, até 3 bytes UTF-8; usa só ASCII (ex.
                "UN", "KG", "LT").
            nome: nome da unidade (ex. "Litro").

        Returns:
            A unidade criada.

        Erros:
            ValueError se `id_unidade` exceder 3 bytes UTF-8. 422 se faltar o código
            ou o nome.
        """
        if len(id_unidade.encode("utf-8")) > 3:
            raise ValueError(
                f"id_unidade={id_unidade!r} ocupa "
                f"{len(id_unidade.encode('utf-8'))} bytes UTF-8 — "
                "a API aceita sem erro mas trunca/corrompe o código para "
                "3 bytes ao gravar. Usa um código ASCII de até 3 caracteres."
            )

        response = await client.post(
            "/stocks/measurement-units", json={"id": id_unidade, "name": nome}
        )
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_unidade_medida(id_unidade: str, nome: str) -> dict[str, Any]:
        """Altera o nome de uma unidade de medida existente (`PATCH
        /stocks/measurement-units/{id}`). O código não pode ser alterado.

        Args:
            id_unidade: código da unidade (ex. "UN"), campo "id" de
                `listar_unidades_medida`.
            nome: novo nome.

        Returns:
            A resposta do PATCH.

        Erros:
            404 se não existir unidade com esse código.
        """
        try:
            response = await client.patch(
                f"/stocks/measurement-units/{id_unidade}", json={"name": nome}
            )
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma unidade de medida com o código '{id_unidade}' no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_contagens_stock(
        id_armazem: int | None = None,
        estado: Literal["A", "F"] | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        id_familia: str | None = None,
        id_subfamilia: str | None = None,
        id_marca: str | None = None,
        id_setor: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as contagens de inventário (contagens físicas de stock num armazém) e o
        seu estado, com filtro por armazém, estado, datas e âmbito (`GET
        /stocks/recounts`).
        Para as linhas e o nome do armazém usa `obter_contagem_stock`.

        Args:
            id_armazem: só contagens deste armazém ("id" de `listar_armazens`).
            estado: "A" abertas ou "F" fechadas.
            data_inicio: data da contagem a partir de, "AAAA-MM-DD".
            data_fim: data da contagem até, "AAAA-MM-DD".
            id_familia: só contagens desta família ("id" de `listar_familias`).
            id_subfamilia: só contagens desta subfamília.
            id_marca: só contagens desta marca ("id" de `listar_marcas_artigo`).
            id_setor: só contagens deste setor (empresas com o módulo de setores).
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "contagens": lista de {"id" (usa em `obter_contagem_stock`),
            "description", "date", "status" (ex. "A" aberta, "F" fechada),
            "warehouse_id", "warehouse" (null na listagem), "family_id",
            "sub_family_id", "brand_id", "sector_id", "created_at"}. "pagina",
            "por_pagina", "tem_mais" (sem total).

        Erros:
            ValueError se uma data não for "AAAA-MM-DD".
        """
        for valor, nome in ((data_inicio, "data_inicio"), (data_fim, "data_fim")):
            if valor is not None:
                validar_data_iso(valor, nome)
        params = _parametros(
            warehouse_id=id_armazem,
            status=estado,
            family_id=id_familia,
            sub_family_id=id_subfamilia,
            brand_id=id_marca,
            sector_id=id_setor,
            limit=limit,
            page=page,
        )
        if data_inicio is not None:
            params["filter[start_date]"] = data_inicio
        if data_fim is not None:
            params["filter[end_date]"] = data_fim

        response = await client.get("/stocks/recounts", params=params)
        meta = response.get("meta", {})
        return {
            "contagens": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_contagem_stock(id_contagem: int) -> dict[str, Any]:
        """Detalhe de uma contagem de inventário, com as linhas registadas e o armazém
        preenchido (`GET /stocks/recounts/{id}`).
        Para registar quantidades contadas usa `adicionar_linhas_contagem_stock`.

        Args:
            id_contagem: ID numérico da contagem, campo "id" de
                `listar_contagens_stock`.

        Returns:
            Os campos de `listar_contagens_stock`, mais "lines" (vazia se ainda não
            tiver linhas) e "warehouse" ({"code", "name"}).

        Erros:
            404 se não existir contagem com esse ID.
        """
        try:
            response = await client.get(f"/stocks/recounts/{id_contagem}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhuma contagem de inventário com o ID {id_contagem} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_stock_armazens_artigo(
        id_artigo: str,
        id_armazem: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Recomendada para "qual o stock do artigo em cada armazém?". Stock de um
        artigo em cada armazém, com o nome do armazém e os parâmetros
        operacionais: mínimo, máximo, reposição, localização, fornecedor e setor (`GET
        /stocks/articles/{id}/warehouses`).
        Para só quantidades e total usa `consultar_stock`; para vários artigos ou um
        armazém inteiro, `listar_quantidades_stock`; para alterar,
        `atualizar_stock_armazem_artigo`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            id_armazem: só este armazém ("id" de `listar_armazens`).
            limit: máximo de armazéns por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "armazens": lista de {"warehouse_id", "warehouse_name", "stock_qty",
            "client_ordered_qty", "supplier_ordered_qty", "min_stock", "max_stock",
            "replenishment_qty", "location", "supplier_id", "supplier_name",
            "sector_id", "sector_description"}. "pagina", "por_pagina", "tem_mais"
            (sem total).
        """
        params = _parametros(warehouse_id=id_armazem, limit=limit, page=page)
        response = await client.get(f"/stocks/articles/{segmento_artigo(id_artigo)}/warehouses", params=params)
        meta = response.get("meta", {})
        return {
            "armazens": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def atualizar_stock_armazem_artigo(
        id_artigo: str,
        id_armazem: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera os parâmetros de stock de um artigo num armazém: mínimo, máximo,
        quantidade de reposição e localização (`PATCH
        /stocks/articles/{id}/warehouses/{armazem}`).
        No armazém principal do artigo, também altera `minimum_stock`/`maximum_stock`
        da ficha (`obter_artigo`). A API não valida que o mínimo seja menor que o
        máximo.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            id_armazem: ID numérico do armazém, de `listar_armazens` ou
                `listar_stock_armazens_artigo`.
            extra: campos a alterar: "min_stock", "max_stock", "replenishment_qty"
                (quantidades >= 0), "location".

        Returns:
            "armazens": a lista completa de armazéns do artigo (formato de
            `listar_stock_armazens_artigo`), não só o alterado.
        """
        response = await client.patch(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/warehouses/{id_armazem}", json=extra
        )
        return {"armazens": response.get("data", [])}

    @mcp.tool()
    async def listar_complementares_artigo(
        id_artigo: str,
        id_complementar: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os artigos complementares de um artigo, sugeridos como venda adicional
        (`GET /stocks/articles/{id}/complementaries`).
        Para substitutos usa `listar_equivalentes_artigo`; para os componentes de um
        kit, `listar_kits_artigo`.

        Args:
            id_artigo: referência do artigo principal (ex. "REF-001"), de
                `procurar_artigos`.
            id_complementar: só esta referência de artigo complementar (para ver se
                uma associação já existe).
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "complementares": lista de {"complementary_id" (referência do artigo
            complementar), "quantity", "extra_description", "required",
            "multiple_quantity", "complementary_price"}. "pagina", "por_pagina",
            "tem_mais" (sem total).
        """
        params = _parametros(complementary_id=id_complementar, limit=limit, page=page)
        response = await client.get(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/complementaries", params=params
        )
        meta = response.get("meta", {})
        return {
            "complementares": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def criar_complementar_artigo(
        id_artigo: str,
        id_complementar: str,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Associa um artigo como complementar (venda adicional sugerida) de outro artigo
        (`POST /stocks/articles/{id}/complementaries`).

        A API não permite alterar nem remover a associação depois de criada, por
        isso por omissão (`confirm=False`) só simula: mostra o pedido; mostra-o ao
        utilizador e só depois repete com `confirm=True`. Vê antes com
        `listar_complementares_artigo` se a associação já existe.

        Args:
            id_artigo: referência do artigo principal (ex. "REF-001"), de
                `procurar_artigos`.
            id_complementar: referência do artigo a sugerir como complementar; tem de
                existir.
            extra: campos opcionais "quantity", "required", "multiple_quantity",
                "complementary_price".
            confirm: `False` (omissão) só simula; `True` cria a associação.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`: a
            associação criada, com os campos de `listar_complementares_artigo`.

        Erros:
            422 se `id_complementar` não corresponder a um artigo existente.
        """
        dados: dict[str, Any] = {"complementary_id": id_complementar}
        mesclar_extra(dados, extra)

        if not confirm:
            return simular_escrita(
                f"associar o artigo '{id_complementar}' como complementar de '{id_artigo}'",
                "POST", f"/stocks/articles/{segmento_artigo(id_artigo)}/complementaries", dados,
            )

        response = await client.post(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/complementaries", json=dados
        )
        return response.get("data", {})

    @mcp.tool()
    async def listar_equivalentes_artigo(
        id_artigo: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os artigos equivalentes/substitutos de um artigo (`GET
        /stocks/articles/{id}/equivalents`). Só leitura: a API não permite criar
        equivalências.
        Para vendas adicionais sugeridas usa `listar_complementares_artigo`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            limit: máximo de grupos por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "equivalentes": lista de grupos {"group_id", "articles": [{"article_id",
            "description"}]} (vazia se não houver). "pagina", "por_pagina",
            "tem_mais" (sem total).
        """
        response = await client.get(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/equivalents",
            params=_parametros(limit=limit, page=page),
        )
        meta = response.get("meta", {})
        return {
            "equivalentes": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_composicao_artigo(
        id_artigo: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os conjuntos (sets) em que um artigo entra como componente (`GET
        /stocks/articles/{id}/sets`). Os conjuntos são uma tabela diferente dos kits
        de venda: para os componentes de um kit usa `listar_kits_artigo`; para
        encontrar os artigos que são kits, `listar_artigos_kit`.

        Args:
            id_artigo: referência do artigo componente (ex. "REF-001"), de
                `procurar_artigos`.
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "componentes": lista de relações {"quantity", "mandatory", "type",
            "family_id", ...}; vazia se o artigo não entrar em nenhum conjunto. Os
            registos podem não trazer a referência do outro artigo, só os dados da
            relação. "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/sets", params=_parametros(limit=limit, page=page)
        )
        meta = response.get("meta", {})
        return {
            "componentes": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_kits_artigo(
        id_artigo: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os componentes de um kit de venda (`GET /stocks/articles/{id}/kits`):
        que artigos o formam e em que quantidade. Para encontrar os artigos que são
        kits usa `listar_artigos_kit`; para os conjuntos (sets) em que um artigo
        entra, `listar_composicao_artigo`.

        Args:
            id_artigo: referência do artigo kit (ex. "REF-001"), de `listar_artigos_kit`
                ou `procurar_artigos`.
            limit: máximo de componentes por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "kits": os componentes, cada um {"line" (para `remover_componente_kit`),
            "article_id", "description", "quantity" (por unidade de kit), "unit",
            "selling_price", "cost_price",
            "cost_price_medium", "use_serial_numbers", "use_lots"}; vazia se o artigo
            não for um kit. "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/kits", params=_parametros(limit=limit, page=page)
        )
        meta = response.get("meta", {})
        return {
            "kits": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_lotes_artigo(
        id_artigo: str,
        validade_desde: str | None = None,
        validade_ate: str | None = None,
        limit: int | None = None,
        page: int | None = None,
        id_armazem: int | None = None,
        codigo_lote: str | None = None,
    ) -> dict[str, Any]:
        """Lista os lotes de um artigo (`GET /stocks/articles/{id}/lots`); só se aplica a
        artigos com `use_lots: true` (ver `obter_artigo`). Para registar um lote usa
        `criar_lote_artigo`. Com `id_armazem` mostra só os lotes desse armazém e o
        stock de cada um (o que precisas para escolher o lote num movimento de
        stock, montagem de kit ou contagem); com `codigo_lote` confirma se um lote
        existe.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            validade_desde: só lotes que expiram a partir desta data, "AAAA-MM-DD".
            validade_ate: só lotes que expiram até esta data, "AAAA-MM-DD" (ex. para
                lotes a expirar ou já expirados).
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.
            id_armazem: só lotes deste armazém ("id" de `listar_armazens`); cada lote
                passa a trazer "warehouse_id" e "stock" (quantidade nesse armazém).
            codigo_lote: só o lote com este código exato (campo "id").

        Returns:
            "lotes": lista de {"id", "description", "entry_date",
            "expiration_date", ...; com `id_armazem`, "warehouse_id" e "stock"}
            (vazia se não houver). "pagina", "por_pagina", "tem_mais".

        Erros:
            ValueError se uma data não for "AAAA-MM-DD". 422 se o armazém não
            existir.
        """
        params = _parametros(
            warehouse_id=id_armazem, id=codigo_lote, limit=limit, page=page
        )
        if validade_desde is not None:
            validar_data_iso(validade_desde, "validade_desde")
            params["filter[expiration_date][gte]"] = validade_desde
        if validade_ate is not None:
            validar_data_iso(validade_ate, "validade_ate")
            params["filter[expiration_date][lte]"] = validade_ate

        response = await client.get(f"/stocks/articles/{segmento_artigo(id_artigo)}/lots", params=params)
        meta = response.get("meta", {})
        return {
            "lotes": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def criar_lote_artigo(
        id_artigo: str,
        id_lote: str,
        descricao: str,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista um lote novo num artigo (`POST /stocks/articles/{id}/lots`).
        Só funciona se o artigo tiver `use_lots: true` (ver `obter_artigo`); caso
        contrário a API devolve 422 "Article does not use lots". Ativa essa opção na
        aplicação Officegest (ou tenta `atualizar_artigo` com `extra={"use_lots":
        true}`, não verificado).

        A API não permite alterar nem apagar um lote depois de criado, por isso por
        omissão (`confirm=False`) só simula: mostra o pedido; mostra-o ao
        utilizador e só depois repete com `confirm=True`. Vê antes com
        `listar_lotes_artigo` se o lote já existe.

        Args:
            id_artigo: referência de um artigo com `use_lots: true` (ex. "REF-001").
            id_lote: código do lote, escolhido por ti.
            descricao: descrição do lote.
            extra: campos opcionais adicionais da API.
            confirm: `False` (omissão) só simula; `True` cria o lote.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`: o lote
            criado.

        Erros:
            422 se faltar um campo obrigatório ou o artigo não usar lotes.
        """
        dados: dict[str, Any] = {"id": id_lote, "description": descricao}
        mesclar_extra(dados, extra)

        if not confirm:
            return simular_escrita(
                f"registar o lote '{id_lote}' no artigo '{id_artigo}'",
                "POST", f"/stocks/articles/{segmento_artigo(id_artigo)}/lots", dados,
            )

        response = await client.post(f"/stocks/articles/{segmento_artigo(id_artigo)}/lots", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def listar_numeros_serie_artigo(
        id_artigo: str,
        em_stock: bool | None = None,
        numero_serie: str | None = None,
        id_armazem: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os números de série de um artigo (`GET
        /stocks/articles/{id}/serial-numbers`); só se aplica a artigos com
        `use_serial_numbers: true` (ver `obter_artigo`).
        Só leitura: os números de série não se criam diretamente (parecem resultar dos
        movimentos de stock).

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            em_stock: True só números de série em stock; False só os que já saíram.
            numero_serie: número de série exato.
            id_armazem: só números de série deste armazém ("id" de
                `listar_armazens`).
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "numeros_serie": lista. "pagina", "por_pagina", "tem_mais" (sem total).
        """
        params = _parametros(
            in_stock=em_stock,
            serial_number=numero_serie,
            warehouse_id=id_armazem,
            limit=limit,
            page=page,
        )

        response = await client.get(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/serial-numbers", params=params
        )
        meta = response.get("meta", {})
        return {
            "numeros_serie": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_fornecedores_artigo(
        id_artigo: str,
        id_fornecedor: int | None = None,
        limit: int | None = None,
        page: int | None = None,
        codigo_no_fornecedor: str | None = None,
        nome_fornecedor: str | None = None,
    ) -> dict[str, Any]:
        """Lista os fornecedores associados a um artigo, com a referência do artigo
        em cada fornecedor e o preço de compra (`GET
        /stocks/articles/{id}/suppliers`). Usa para comparar preços de compra e
        para validar, antes de uma encomenda ou compra, se o artigo está associado
        a um fornecedor e com que referência: com `id_fornecedor` e/ou
        `codigo_no_fornecedor`, uma lista vazia quer dizer que o artigo existe mas
        não está associado (ou tem outra referência nesse fornecedor); um artigo
        que não existe dá 404. Para associar, alterar ou retirar um fornecedor:
        `criar_fornecedor_artigo`, `atualizar_fornecedor_artigo`,
        `eliminar_fornecedor_artigo`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            id_fornecedor: só este fornecedor (ID numérico, "id" de
                `procurar_fornecedores`).
            limit: máximo de fornecedores por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.
            codigo_no_fornecedor: só associações com esta referência exata do
                artigo no fornecedor (campo "supplier_article_code").
            nome_fornecedor: só fornecedores cujo nome contenha este texto.

        Returns:
            "fornecedores": lista de {"supplier_id", "supplier_name",
            "unit", "supplier_article_code" (referência do artigo no
            fornecedor, quando existe), "price", "agreed_price", "currency_id",
            "discount1" a "discount5", "preferential"} (vazia se não houver).
            "pagina", "por_pagina", "tem_mais".

        Erros:
            404 se o artigo não existir.
        """
        params = _parametros(
            supplier_id=id_fornecedor,
            supplier_article_code=codigo_no_fornecedor,
            limit=limit,
            page=page,
        )
        if nome_fornecedor is not None:
            params["filter[supplier_name][like]"] = nome_fornecedor
        response = await client.get(f"/stocks/articles/{segmento_artigo(id_artigo)}/suppliers", params=params)
        meta = response.get("meta", {})
        return {
            "fornecedores": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_notas_artigo(
        id_artigo: str,
        assunto: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as notas internas de um artigo (`GET /stocks/articles/{id}/notes`). Só
        leitura: a API não permite criar notas.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            assunto: texto contido no assunto da nota.
            limit: máximo de notas por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "notas": lista de {"id", "subject", "text", "notify_sale",
            "notify_purchase", ...} (vazia se não houver). "pagina", "por_pagina",
            "tem_mais".
        """
        params = _parametros(subject=assunto, limit=limit, page=page)
        response = await client.get(f"/stocks/articles/{segmento_artigo(id_artigo)}/notes", params=params)
        meta = response.get("meta", {})
        return {
            "notas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def obter_configuracao_precos_artigo(
        id_artigo: str,
        classificacao: str | None = None,
        condicao_pagamento: str | None = None,
        data: str | None = None,
        id_tipo_desconto: str | None = None,
    ) -> dict[str, Any]:
        """Regra da tabela de preços que vale para um artigo, por omissão a geral
        e, com classificação, condição de pagamento ou data, a desse contexto
        (`GET /stocks/articles/{id}/prices-config`); null se nenhuma se aplicar.
        Para todas as campanhas/descontos do artigo usa
        `listar_campanhas_preco_artigo`; para o preço final de um cliente,
        `consultar_precos_cliente`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            classificacao: código da classificação de cliente (ver
                `listar_tabela_apoio(tabela="classificacoes_entidade")`).
            condicao_pagamento: código da condição de pagamento (ver
                `listar_tabela_apoio(tabela="condicoes_pagamento")`).
            data: data de referência, "AAAA-MM-DD"; omissão: hoje.
            id_tipo_desconto: tipo de desconto a usar quando o artigo não tem regra
                própria (campo "discount_type" de `listar_tabela_precos`).

        Returns:
            "configuracao": {"id", "type", "description", "price", "discount_perc" a
            "discount_perc5", ...}, ou null se nenhuma regra se aplicar (vale o
            preço de `obter_artigo`; não dá 404).
        """
        if data is not None:
            validar_data_iso(data, "data")
        params = _parametros(
            classification_id=classificacao,
            payment_method_id=condicao_pagamento,
            date=data,
            id_discount_type=id_tipo_desconto,
        )
        response = await client.get(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/prices-config", params=params
        )
        return {"configuracao": response.get("data")}

    @mcp.tool()
    async def obter_foto_artigo(id_artigo: str, incluir_imagem: bool = False) -> dict[str, Any]:
        """Foto de um artigo: link direto, tipo e tamanho (`GET
        /stocks/articles/{id}/image`). Por omissão não devolve a imagem em si
        (o base64 ocupa muito contexto): para "o artigo tem foto?" ou para dar o
        link basta isto; pede `incluir_imagem=True` só quando precisares mesmo do
        conteúdo. Para carregar ou substituir a foto usa `atualizar_foto_artigo`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            incluir_imagem: `True` devolve também a imagem em base64 em "base64";
                `False` (omissão) só o link, o tipo e o tamanho.

        Returns:
            "tipo" (ex. "image/png"), "url", "tamanho_base64" (número de
            caracteres do base64), "base64" (a imagem, ou null sem
            `incluir_imagem=True`) e "nota" (como pedir a imagem, quando
            omitida).

        Erros:
            404 se o artigo não tiver foto.
        """
        try:
            response = await client.get(f"/stocks/articles/{segmento_artigo(id_artigo)}/image")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"O artigo '{id_artigo}' não tem nenhuma foto associada no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        data = response.get("data", {})
        conteudo = data.get("base64")
        return {
            "tipo": data.get("type"),
            "url": data.get("url"),
            "tamanho_base64": len(conteudo) if isinstance(conteudo, str) else None,
            "base64": conteudo if incluir_imagem else None,
            "nota": None if incluir_imagem or not conteudo else (
                "Imagem omitida; repete com incluir_imagem=True para a receber em base64."
            ),
        }

    @mcp.tool()
    async def atualizar_foto_artigo(
        id_artigo: str,
        conteudo_base64: str,
        tipo_mime: str | None = None,
        base64_url_safe: bool = False,
    ) -> dict[str, Any]:
        """Carrega ou substitui a foto de um artigo (`POST /stocks/articles/{id}/photo`).
        A imagem vai como texto base64 em JSON (não multipart, ao contrário de
        `criar_anexo`). Formatos aceites: JPEG, PNG, WebP.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            conteudo_base64: imagem codificada em base64, com ou sem o prefixo
                "data:image/png;base64,".
            tipo_mime: ignorado (a API não precisa do tipo); podes omitir.
            base64_url_safe: True se o base64 usar a variante para URLs ("-" e "_"
                em vez de "+" e "/").

        Returns:
            "article_id", "image_url", "stored_at".

        Erros:
            422 se o conteúdo não for base64 válido. 415 se não for uma imagem JPEG,
            PNG ou WebP.
        """
        dados: dict[str, Any] = {"image": conteudo_base64}
        if base64_url_safe:
            dados["url_safe"] = True
        response = await client.post(f"/stocks/articles/{segmento_artigo(id_artigo)}/photo", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def gerar_codigo_barras_artigo(
        id_artigo: str,
        aplicar: bool = False,
    ) -> dict[str, Any]:
        """Gera um código de barras principal novo e único para um artigo e, com
        `aplicar=True`, grava-o na ficha (`PATCH
        /stocks/articles/{id}/generate-barcode`).
        A API só gera o código: sem `aplicar` o artigo fica inalterado. Para um código
        secundário usa `gerar_codigo_barras_extra_artigo`.

        Com `aplicar=True` o código atual do artigo é substituído: a resposta
        traz-o em "codigo_anterior", para o poderes repor com
        `atualizar_artigo(extra={"barcode": ...})` se for preciso.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            aplicar: True grava o código gerado no campo "barcode" do artigo (PATCH
                adicional); False (omissão) só gera e devolve, sem alterar nada.

        Returns:
            "codigo_barras" (o valor gerado), "aplicado" (`True` só se o código
            foi gerado e gravado no artigo) e "codigo_anterior" (o código que o
            artigo tinha; null sem `aplicar`).

        Erros:
            404 se não existir artigo com essa referência (com `aplicar=True`).
        """
        codigo_anterior = None
        if aplicar:
            atual = await obter_ou_404(
                client,
                f"/stocks/articles/{segmento_artigo(id_artigo)}",
                f"Não existe nenhum artigo com o ID '{id_artigo}' no Officegest.",
            )
            codigo_anterior = (atual or {}).get("barcode")

        response = await client.patch(f"/stocks/articles/{segmento_artigo(id_artigo)}/generate-barcode", json={})
        codigo = response.get("data", {}).get("barcode")

        aplicado = False
        if aplicar and codigo:
            await client.patch(f"/stocks/articles/{segmento_artigo(id_artigo)}", json={"barcode": codigo})
            aplicado = True

        return {"codigo_barras": codigo, "aplicado": aplicado, "codigo_anterior": codigo_anterior}

    @mcp.tool()
    async def gerar_codigo_barras_extra_artigo(id_artigo: str) -> dict[str, Any]:
        """Gera um código de barras EXTRA (secundário) novo e único para um artigo, sem o
        gravar (`PATCH /stocks/articles/{id}/generate-extra-barcode`).
        Não há forma conhecida de o gravar pela API (o campo "extra_barcode" não
        persiste); grava-o na aplicação Officegest. Para o código principal usa
        `gerar_codigo_barras_artigo`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.

        Returns:
            "codigo_barras_extra": o valor gerado (não aplicado).
        """
        response = await client.patch(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/generate-extra-barcode", json={}
        )
        return {"codigo_barras_extra": response.get("data", {}).get("barcode")}

    @mcp.tool()
    async def listar_prefixos_codigo_barras(
        tipo: Literal["P", "Q"] | None = None,
        prefixo: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os prefixos de código de barras configurados, usados para gerar códigos
        internos por categoria/série de artigos (`GET /stocks/barcode-prefixes`).

        Args:
            tipo: "P" prefixos de preço ou "Q" de quantidade (códigos de balança).
            prefixo: prefixo exato (ex. "21").
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "prefixos": lista (pode vir vazia). "pagina", "por_pagina", "tem_mais".
        """
        params = _parametros(type=tipo, prefix=prefixo, limit=limit, page=page)
        response = await client.get("/stocks/barcode-prefixes", params=params)
        meta = response.get("meta", {})
        return {
            "prefixos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_tipos_movimento_stock(
        tipo: Literal["E", "S", "T"] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Tabela de tipos de movimento de stock: traduz o código de `movement_type` de
        `listar_movimentos_stock`/`obter_movimento_stock` (`GET /stocks/movements-types`).
        Não lista movimentos.

        Args:
            tipo: só tipos de entrada ("E"), saída ("S") ou transferência ("T").
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "tipos": lista de {"id" (código curto, ex. "ECP"), "description", "type"
            ("E" entrada, "S" saída, "T" transferência; pode vir vazio, ex. "tea"
            Transf. entre armazéns)}. "pagina", "por_pagina", "tem_mais".
        """
        params = _parametros(type=tipo, limit=limit, page=page)
        response = await client.get("/stocks/movements-types", params=params)
        meta = response.get("meta", {})
        return {
            "tipos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_modelos_etiqueta() -> dict[str, Any]:
        """Lista os modelos de etiqueta para impressão de códigos de barras de artigos
        (`GET /stocks/label-templates`). Para margens e orientação usa
        `obter_modelo_etiqueta`.

        Returns:
            "modelos": lista de {"id" (usa em
            `obter_modelo_etiqueta`/`atualizar_modelo_etiqueta`), "name", "width",
            "height", "barcode_type" (ex. "EAN-13", "CODE128"), "sort_order",
            "json_layout" (layout em JSON como string, pode ser null)}.
        """
        response = await client.get("/stocks/label-templates")
        return {"modelos": response.get("data", [])}

    @mcp.tool()
    async def obter_modelo_etiqueta(id_modelo: int) -> dict[str, Any]:
        """Detalhe completo de um modelo de etiqueta (`GET
        /stocks/label-templates/{id}`), com mais campos que `listar_modelos_etiqueta`.

        Args:
            id_modelo: ID numérico do modelo, campo "id" de `listar_modelos_etiqueta`.

        Returns:
            Os campos da listagem, mais "orientation", "margin_left", "margin_top",
            "layout_file", "is_osv".

        Erros:
            404 se não existir modelo com esse ID.
        """
        try:
            response = await client.get(f"/stocks/label-templates/{id_modelo}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum modelo de etiqueta com o ID {id_modelo} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def criar_modelo_etiqueta(
        nome: str,
        largura: float,
        altura: float,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cria um modelo de etiqueta para impressão de códigos de barras (`POST
        /stocks/label-templates`).
        A API não valida as dimensões: aceita zero ou negativos, por isso confere os
        valores antes.

        Args:
            nome: nome do modelo.
            largura: largura da etiqueta (campo "width"), em mm como nos modelos
                existentes (ex. 50); maior que zero.
            altura: altura da etiqueta (campo "height"), em mm; maior que zero.
            extra: campos opcionais "barcode_type" (ex. "EAN-13", "CODE128"),
                "sort_order", "json_layout".

        Returns:
            O modelo criado, com o "id" atribuído.

        Erros:
            422 se faltar um campo obrigatório.
        """
        dados: dict[str, Any] = {"name": nome, "width": largura, "height": altura}
        mesclar_extra(dados, extra)

        response = await client.post("/stocks/label-templates", json=dados)
        return response.get("data", {})

    @mcp.tool()
    async def atualizar_modelo_etiqueta(
        id_modelo: int,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        """Altera um modelo de etiqueta existente (`PATCH /stocks/label-templates/{id}`).
        A resposta traz só os campos alterados mais "id"/"updated_at"; para o registo
        completo usa `obter_modelo_etiqueta`.

        Args:
            id_modelo: ID numérico do modelo, campo "id" de `listar_modelos_etiqueta`.
            extra: campos a alterar: "name", "width", "height", "barcode_type",
                "sort_order", "json_layout".

        Returns:
            Os campos alterados, "id" e "updated_at".

        Erros:
            404 se não existir modelo com esse ID.
        """
        try:
            response = await client.patch(f"/stocks/label-templates/{id_modelo}", json=extra)
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum modelo de etiqueta com o ID {id_modelo} no Officegest.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc

        return response.get("data", {})

    @mcp.tool()
    async def listar_campanhas_preco_artigo(
        id_artigo: str,
        tipo: str | None = None,
        data: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as campanhas/regras de preço especiais de um artigo: preços fixos ou
        descontos sobre o preço base, gerais ou por classificação de cliente e
        condição de pagamento (`GET /stocks/articles/{id}/prices-table`).
        Para criar ou editar usa `criar_campanha_preco`; para a configuração de preços
        do artigo, `obter_configuracao_precos_artigo`; para o preço final de um
        cliente, `consultar_precos_cliente`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            tipo: só campanhas deste tipo (campo "type"; as criadas pela API têm "D").
            data: só campanhas válidas nesta data, "AAAA-MM-DD".
            limit: máximo de campanhas por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "campanhas": lista de {"id", "type", "description", "article_id",
            "classification_id", "payment_method_id" (com o artigo, identificam a
            regra em `criar_campanha_preco`), "price", "discount_perc" a
            "discount_perc5", "start_date", "end_date"}. "pagina", "por_pagina",
            "tem_mais".
        """
        if data is not None:
            validar_data_iso(data, "data")
        params = _parametros(price_type=tipo, date=data, limit=limit, page=page)
        response = await client.get(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/prices-table", params=params
        )
        meta = response.get("meta", {})
        return {
            "campanhas": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def criar_campanha_preco(
        id_artigo: str,
        preco: float,
        descricao: str | None = None,
        extra: dict[str, Any] | None = None,
        desconto_percentagem: float | None = None,
        id_classificacao: str | None = None,
        id_condicao_pagamento: str | None = None,
        data_inicio: str | None = None,
        data_fim: str | None = None,
    ) -> dict[str, Any]:
        """Cria OU substitui uma regra de preço (campanha) de um artigo (`POST
        /stocks/prices-table`). A regra é identificada pelo artigo + classificação
        de cliente + condição de pagamento (omitidas = regra geral do artigo): se
        já existir uma regra com essa combinação, é SUBSTITUÍDA por inteiro (preço,
        desconto, descrição e datas; os campos omitidos ficam vazios), sem erro;
        as datas não distinguem regras. Para uma campanha adicional usa outra
        classificação ou condição de pagamento. Vê antes as regras com
        `listar_campanhas_preco_artigo`; a resposta indica em "campanha_anterior"
        a regra substituída.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            preco: preço da regra (campo "price", >= 0).
            descricao: descrição da regra.
            extra: só "discount_perc" (o mesmo que `desconto_percentagem`); a API
                não guarda "type" nem "discount_perc2" a "discount_perc5".
            desconto_percentagem: desconto em %, de 0 a 100.
            id_classificacao: código da classificação de cliente a que a regra se
                aplica (omitido = todos os clientes).
            id_condicao_pagamento: código da condição de pagamento a que a regra
                se aplica (omitido = todas).
            data_inicio: início da validade, "AAAA-MM-DD".
            data_fim: fim da validade, "AAAA-MM-DD" (inclusive).

        Returns:
            "campanha": a regra gravada, com os campos de
            `listar_campanhas_preco_artigo`. "criada": true se é nova, false se
            substituiu outra. "campanha_anterior": a regra substituída (ou null).

        Erros:
            ValueError se `extra` tiver outro campo ou uma data não for
            "AAAA-MM-DD". 422 se o artigo, a classificação ou a condição de
            pagamento não existirem, ou o preço for negativo.
        """
        dados: dict[str, Any] = {"article_id": id_artigo, "price": preco}
        opcionais = {
            "description": descricao,
            "discount_perc": desconto_percentagem,
            "classification_id": id_classificacao,
            "payment_method_id": id_condicao_pagamento,
            "start_date": data_inicio,
            "end_date": data_fim,
        }
        dados.update({k: v for k, v in opcionais.items() if v is not None})
        for valor, nome in ((data_inicio, "data_inicio"), (data_fim, "data_fim")):
            if valor is not None:
                validar_data_iso(valor, nome)
        recusados = sorted(set(extra or {}) - {"discount_perc"})
        if recusados:
            raise ValueError(
                f"extra tem campos que a API não guarda nesta rota: {recusados}. "
                "Usa os parâmetros da tool (desconto_percentagem, id_classificacao, "
                "id_condicao_pagamento, data_inicio, data_fim); a regra não tem "
                "tipo nem descontos 2 a 5."
            )
        mesclar_extra(dados, extra)

        regras: list[Any] = []
        for pagina in range(1, 21):
            try:
                atuais = await client.get(
                    f"/stocks/articles/{segmento_artigo(id_artigo)}/prices-table",
                    params={"limit": _MAX_POR_PAGINA, "page": pagina},
                )
            except OfficegestNotFoundError as exc:
                raise nao_encontrado(
                    exc, f"Não existe nenhum artigo com o código '{id_artigo}'."
                ) from exc
            dados_pagina = atuais.get("data") or []
            regras += dados_pagina if isinstance(dados_pagina, list) else []
            if not (atuais.get("meta") or {}).get("has_more") or not dados_pagina:
                break
        anterior = next(
            (
                regra for regra in regras
                if isinstance(regra, dict)
                and regra.get("classification_id") == dados.get("classification_id")
                and regra.get("payment_method_id") == dados.get("payment_method_id")
            ),
            None,
        )
        response = await client.post("/stocks/prices-table", json=dados)
        return {
            "campanha": response.get("data", {}),
            "criada": anterior is None,
            "campanha_anterior": anterior,
        }

    async def eliminar_modelo_etiqueta(id_modelo: int, confirm: bool = False) -> dict[str, Any]:
        """ELIMINA PERMANENTEMENTE um modelo de etiqueta (`DELETE
        /stocks/label-templates/{id}`). Por omissão (`confirm=False`) só simula
        e mostra o modelo; passa `confirm=True` para apagar. Afeta só o layout
        de impressão, sem ligação a stock, artigos ou documentos.

        Args:
            id_modelo: ID numérico do modelo, campo "id" de `listar_modelos_etiqueta`.
            confirm: `False` (omissão) só simula; `True` elimina a sério.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "registo_atual". Com
            `confirm=True`: {"eliminado": True}.

        Erros:
            404 se não existir modelo com esse ID.
        """
        endpoint = f"/stocks/label-templates/{id_modelo}"
        atual = await obter_ou_404(
            client, endpoint, f"Não existe nenhum modelo de etiqueta com o ID {id_modelo}."
        )
        return await executar_eliminacao(
            client,
            acao="eliminar_modelo_etiqueta",
            endpoint=endpoint,
            descricao=f"eliminar o modelo de etiqueta {id_modelo}",
            confirm=confirm,
            registo_atual=atual,
        )

    @mcp.tool()
    async def listar_quantidades_stock(
        id_artigo: str | None = None,
        id_armazem: int | None = None,
        incluir_stock_zero: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Stock atual por par artigo/armazém, filtrável e paginado, com quantidades
        encomendadas (`GET /stocks/quantities`). Usa para o stock de um armazém
        inteiro ou de vários artigos.
        Para um só artigo com total usa `consultar_stock`; para
        mínimos/máximos/localização, `listar_stock_armazens_artigo`. Por omissão só
        devolve stock positivo; sem resultados devolve lista vazia (não 404).

        Args:
            id_artigo: referência do artigo (ex. "REF-001") para filtrar; omitido
                inclui todos.
            id_armazem: ID numérico do armazém (de `listar_armazens`) para filtrar;
                omitido inclui todos.
            incluir_stock_zero: True inclui também linhas com stock zero; omitido só
                stock positivo.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "quantidades": lista de {"article_id", "article" (descrição),
            "warehouse_id", "warehouse", "quantity", "quantity_order_customer",
            "quantity_order_supplier"}. "pagina", "por_pagina", "tem_mais" (sem
            total).
        """
        params: dict[str, Any] = {}
        if id_artigo is not None:
            params["article_id"] = id_artigo
        if id_armazem is not None:
            params["warehouse_id"] = id_armazem
        if incluir_stock_zero is not None:
            params["include_zero_stock"] = int(incluir_stock_zero)
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        response = await client.get("/stocks/quantities", params=params)
        meta = response.get("meta", {})
        return {
            "quantidades": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_artigos_kit(
        descricao: str | None = None,
        id_familia: str | None = None,
        ativo: bool | None = None,
        extra: dict[str, Any] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Pesquisa no catálogo os artigos que SÃO kits (artigo "pai" de um kit de venda)
        (`GET /stocks/articles/kits`).
        Para os componentes de um kit usa `listar_kits_artigo`.

        Args:
            descricao: texto contido na descrição do kit (sem distinguir
                maiúsculas).
            id_familia: código da família (ex. "01"), campo "id" de `listar_familias`.
            ativo: True só kits ativos, False só inativos; omitido devolve ambos.
            extra: outros filtros da API como parâmetros de pesquisa, ex.
                {"id": "KIT-001", "article_type": "S", "brand_id": "3"}.
            limit: máximo de resultados por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "artigos": lista com os campos base de `procurar_artigos`. "pagina",
            "total_paginas", "total".
        """
        params = _parametros(
            family_id=id_familia, active=ativo, limit=limit, page=page
        )
        if descricao is not None:
            # `description` sozinho só encontra a descrição exata.
            params["filter[description][ct]"] = descricao
        mesclar_extra(params, extra)
        response = await client.get("/stocks/articles/kits", params=params)
        meta = response.get("meta", {})
        return {
            "artigos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "total_paginas": meta.get("last_page"),
            "total": meta.get("total"),
        }

    @mcp.tool()
    async def obter_movimento_stock(id_movimento: int) -> dict[str, Any]:
        """Detalhe de um movimento de stock com todas as linhas de artigo (`GET
        /stocks/movements/{id}`). Para listar ou filtrar movimentos usa
        `listar_movimentos_stock`.

        Args:
            id_movimento: ID numérico do movimento, campo "id" de `listar_movimentos_stock`.

        Returns:
            "id", "description", "movement_type" ({"id", "description", "type"}),
            "warehouse_enter", "warehouse_exit", "annulled", "date", "register_date" e
            as linhas.

        Erros:
            404 se não existir movimento com esse ID.
        """
        try:
            response = await client.get(f"/stocks/movements/{id_movimento}")
        except OfficegestNotFoundError as exc:
            raise OfficegestNotFoundError(
                status_code=exc.status_code,
                message=f"Não existe nenhum movimento de stock com o ID {id_movimento}.",
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        return response.get("data", {})

    @mcp.tool()
    async def criar_movimento_stock(
        descricao: str,
        tipo_movimento: str,
        linhas: list[dict[str, Any]],
        id_armazem_entrada: int | None = None,
        id_armazem_saida: int | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista um movimento de stock — entrada, saída ou transferência entre
        armazéns (`POST /stocks/movements`). Muda o stock de imediato e a API
        não permite desfazê-lo, por isso por omissão (`confirm=False`) só
        simula: mostra o tipo de movimento e o pedido; mostra-os ao utilizador
        e só depois repete com `confirm=True`.

        Não há forma de definir diretamente a quantidade em stock: para acertar
        o stock de um artigo num armazém para um valor, vê o stock atual com
        `consultar_stock` e regista aqui a diferença (entrada se faltar, saída
        se sobrar). `atualizar_stock_armazem_artigo` só muda mínimo, máximo,
        reposição e localização, não a quantidade.

        O tipo de movimento decide os armazéns: entrada ("E") exige
        `id_armazem_entrada`, saída ("S") `id_armazem_saida`, transferência
        ("T") os dois. Só artigos do tipo normal ("N"); lote e número de série
        são obrigatórios nos artigos que os usam. Linhas iguais juntam-se numa
        só, com a quantidade somada (a API descartaria a repetição).

        Args:
            descricao: descrição do movimento.
            tipo_movimento: código do tipo ("id" de `listar_tipos_movimento_stock`,
                ex. "ER"); o campo "type" desse tipo diz se é E, S ou T.
            linhas: lista de {"article_id", "quantity" (> 0)} e, opcionais,
                "lot" (lote existente, ver `listar_lotes_artigo`), "serial"
                (lista com um número de série por unidade, ex. ["SN1", "SN2"]),
                "cost_center", "value" (valor unitário; omitido = preço de custo
                calculado pelo sistema).
            id_armazem_entrada: armazém que recebe ("id" de `listar_armazens`).
            id_armazem_saida: armazém de onde sai.
            confirm: `False` (omissão) só simula; `True` regista o movimento.

        Returns:
            Simulação: "simulacao", "aviso", "pedido" e "tipo_movimento". Com
            `confirm=True`: o movimento criado (mesmo formato de
            `obter_movimento_stock`). Nos dois, "linhas_repetidas" se houve
            linhas juntas.

        Erros:
            422 se faltar o armazém exigido pelo tipo, o artigo não for normal,
            faltar lote/nº de série ou a quantidade não for positiva.
        """
        _validar_lista_objetos(linhas, "linhas", '[{"article_id": "REF-001", "quantity": 1}]')
        linhas, repetidas = distinguir_linhas_repetidas(_linhas_stock(linhas), ())
        dados: dict[str, Any] = {
            "description": descricao,
            "movement_type_id": tipo_movimento,
            "lines": linhas,
        }
        if id_armazem_entrada is not None:
            dados["warehouse_enter_id"] = id_armazem_entrada
        if id_armazem_saida is not None:
            dados["warehouse_exit_id"] = id_armazem_saida
        if not confirm:
            tipos = await client.get("/stocks/movements-types")
            tipo = next(
                (t for t in (tipos or {}).get("data", []) if t.get("id") == tipo_movimento),
                None,
            )
            if tipo is None:
                raise ValueError(
                    f"Não existe o tipo de movimento '{tipo_movimento}' "
                    "(ver listar_tipos_movimento_stock)."
                )
            return simular_escrita(
                f"registar o movimento de stock '{descricao}' ({tipo.get('description')})",
                "POST", "/stocks/movements", dados, tipo_movimento=tipo, **repetidas,
            )
        response = await client.post("/stocks/movements", json=dados)
        return {**(response or {}).get("data", {}), **repetidas}

    @mcp.tool()
    async def obter_regra_preco_artigo(
        id_artigo: str,
        classificacao: str | None = None,
        condicao_pagamento: str | None = None,
        data: str | None = None,
        id_tipo_desconto: str | None = None,
    ) -> dict[str, Any]:
        """Regra de preço que se aplica a um artigo num contexto — classificação
        do cliente, condição de pagamento e data (`POST
        /stocks/prices-table-for-article`, só leitura): preço e até 5 descontos.
        Usa para "que preço tem este artigo para clientes da classificação X?"
        sem indicar um cliente concreto; para o preço de um cliente, usa
        `consultar_precos_cliente`.

        Args:
            id_artigo: referência do artigo.
            classificacao: código da classificação de cliente (ver
                `listar_tabela_apoio(tabela="classificacoes_entidade")`).
            condicao_pagamento: código da condição de pagamento (ver
                `listar_tabela_apoio(tabela="condicoes_pagamento")`).
            data: data de referência, "AAAA-MM-DD"; omissão: hoje.
            id_tipo_desconto: tipo de desconto a usar quando o artigo não tem regra
                própria (campo "discount_type" de `listar_tabela_precos`).

        Returns:
            {"regra": {"id", "type", "description", "price", "discount_perc" a
            "discount_perc5", "start_date", "end_date", ...}}, ou "regra": None
            quando nenhuma regra se aplica (vale o preço normal de `obter_artigo`).
        """
        dados: dict[str, Any] = {"article_id": id_artigo}
        if classificacao is not None:
            dados["classification_id"] = classificacao
        if condicao_pagamento is not None:
            dados["payment_method_id"] = condicao_pagamento
        if data is not None:
            validar_data_iso(data, "data")
            dados["date"] = data
        if id_tipo_desconto is not None:
            dados["id_discount_type"] = id_tipo_desconto
        response = await client.post("/stocks/prices-table-for-article", json=dados)
        return {"regra": (response or {}).get("data")}

    @mcp.tool()
    async def listar_campos_extra_artigo(
        id_artigo: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Grupos de campos extra de um artigo e o valor de cada campo (`GET
        /stocks/articles/{id}/extra-fields`). Exige os módulos CamposExtra e STOCKS.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            limit: máximo de grupos por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "campos": lista de grupos {"id", "name", "fields": [{"id", "name",
            "value"}]} (vazia se o artigo não tiver campos extra). "pagina",
            "por_pagina", "tem_mais".
        """
        response = await client.get(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/extra-fields",
            params=_parametros(limit=limit, page=page),
        )
        meta = response.get("meta", {})
        return {
            "campos": response.get("data", []),
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def associar_grupo_campos_extra_artigo(id_artigo: str, id_grupo: int) -> dict[str, Any]:
        """Liga um grupo de campos extra a um artigo e cria os campos desse
        grupo vazios (`POST /stocks/articles/{id}/extra-fields`). Se o grupo já
        estiver ligado, não muda nada. Para preencher os valores, usa depois
        `atualizar_campos_extra_artigo`; para desligar o grupo,
        `remover_grupo_campos_extra_artigo`. Exige os módulos CamposExtra e
        STOCKS.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            id_grupo: ID do grupo de campos extra (o "id" de um grupo em
                `listar_campos_extra_artigo` de outro artigo que já o tenha).
                A API não lista os grupos existentes: se nenhum artigo o
                tiver, pergunta o ID ao utilizador (está na configuração de
                campos extra do Officegest).

        Returns:
            "campos": os grupos do artigo depois da ligação (formato de
            `listar_campos_extra_artigo`).

        Erros:
            404 se o artigo não existir. 422 se o grupo não existir.
        """
        try:
            await client.post(
                f"/stocks/articles/{segmento_artigo(id_artigo)}/extra-fields", json={"group_id": id_grupo}
            )
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(exc, f"Não existe nenhum artigo com a referência '{id_artigo}'.") from exc
        response = await client.get(f"/stocks/articles/{segmento_artigo(id_artigo)}/extra-fields")
        return {"campos": response.get("data", [])}

    @mcp.tool()
    async def atualizar_campos_extra_artigo(
        id_artigo: str,
        valores: dict[str, str],
    ) -> dict[str, Any]:
        """Preenche ou altera campos extra (personalizados) de um artigo
        (`PATCH /stocks/articles/{id}/extra-fields`). Só mexe nos campos
        indicados, que têm de pertencer a um grupo já ligado ao artigo (ver
        `associar_grupo_campos_extra_artigo`). Cada valor é validado pelo tipo
        do campo (número, texto, seleção, caixa): os inválidos não são gravados
        e vêm em "valores_invalidos" com os valores aceites — a API responde
        "sucesso" mesmo assim. Texto vazio é recusado. Grava logo, sem
        simulação: confirma o valor com o utilizador antes.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            valores: {ID do campo (o "id" dentro de "fields" em
                `listar_campos_extra_artigo`): valor em texto}, ex. {"1": "Mercadoria"}.

        Returns:
            {"atualizados": [{"id", "value", "article_id"}], "valores_invalidos":
            [{"id", "value", "type", "valid_values"}]}.

        Erros:
            404 se um campo não existir no artigo ou se o artigo não existir. 422
            se um valor vier vazio.
        """
        if not valores:
            raise ValueError("Indica pelo menos um campo extra a alterar.")
        if any(not str(v) for v in valores.values()):
            raise ValueError("Os valores não podem ser texto vazio (a API recusa-os).")
        response = await client.patch(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/extra-fields",
            json={"extrafields": [{"id": str(i), "value": str(v)} for i, v in valores.items()]},
        )
        dados = (response or {}).get("data", {})
        return {
            "atualizados": dados.get("updated_values", []),
            "valores_invalidos": dados.get("wrong_values", []),
        }

    async def eliminar_marca_artigo(id_marca: int, confirm: bool = False) -> dict[str, Any]:
        """ELIMINA PERMANENTEMENTE uma marca de artigo (`DELETE /stocks/brands/{id}`).
        Sem `confirm=True` só simula e mostra a marca atual.

        Args:
            id_marca: ID numérico da marca, campo "id" de `listar_marcas_artigo`.
            confirm: False (omissão) simula; True elimina de forma irreversível.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido", "registo_atual"}.
            Execução: {"eliminado": True}.

        Erros:
            404 se a marca não existir.
        """
        endpoint = f"/stocks/brands/{id_marca}"
        atual = await obter_ou_404(client, endpoint, f"Não existe nenhuma marca com o ID {id_marca}.")
        return await executar_eliminacao(
            client,
            acao="eliminar_marca_artigo",
            endpoint=endpoint,
            descricao=f"eliminar a marca {id_marca}",
            confirm=confirm,
            registo_atual=atual,
        )

    async def eliminar_unidade_medida(id_unidade: str, confirm: bool = False) -> dict[str, Any]:
        """ELIMINA PERMANENTEMENTE uma unidade de medida (`DELETE
        /stocks/measurement-units/{id}`). Sem `confirm=True` só simula.
        A API recusa (409) se algum artigo usar a unidade.

        Args:
            id_unidade: código da unidade (ex. "UN"), campo "id" de
                `listar_unidades_medida`.
            confirm: False (omissão) simula; True elimina de forma irreversível.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido", "registo_atual"}.
            Execução: {"eliminado": True}.

        Erros:
            404 se a unidade não existir. 409 "Measurement unit is already in use by
            an article." se estiver em uso.
        """
        endpoint = f"/stocks/measurement-units/{id_unidade}"
        atual = await obter_ou_404(
            client, endpoint, f"Não existe nenhuma unidade de medida com o código '{id_unidade}'."
        )
        return await executar_eliminacao(
            client,
            acao="eliminar_unidade_medida",
            endpoint=endpoint,
            descricao=f"eliminar a unidade de medida '{id_unidade}'",
            confirm=confirm,
            registo_atual=atual,
        )

    async def eliminar_artigo(id_artigo: str, confirm: bool = False) -> dict[str, Any]:
        """ELIMINA PERMANENTEMENTE um artigo (`DELETE /stocks/articles/{id}`). Sem
        `confirm=True` só simula e mostra o artigo atual. Exige o privilégio
        `stocks:artigos:delete`.
        A API recusa (409) se o artigo tiver movimentos ou documentos; para deixar de
        usar um artigo com histórico, desativa-o com `atualizar_artigo`
        (`extra={"active": false}`).

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            confirm: False (omissão) simula; True elimina de forma irreversível.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido", "registo_atual"}.
            Execução: {"eliminado": True}.

        Erros:
            404 se o artigo não existir. 409 "Article has transactions" se tiver
            movimentos.
        """
        endpoint = f"/stocks/articles/{segmento_artigo(id_artigo)}"
        atual = await obter_ou_404(client, endpoint, f"Não existe nenhum artigo com o código '{id_artigo}'.")
        return await executar_eliminacao(
            client,
            acao="eliminar_artigo",
            endpoint=endpoint,
            descricao=f"eliminar o artigo '{id_artigo}'",
            confirm=confirm,
            registo_atual=atual,
        )

    async def remover_grupo_campos_extra_artigo(
        id_artigo: str, id_grupo: int, confirm: bool = False
    ) -> dict[str, Any]:
        """Desassocia um grupo de campos extra de um artigo e APAGA os valores desses
        campos nesse artigo (`DELETE /stocks/articles/{id}/extra-fields/{grupo}`). Sem
        `confirm=True` só simula. Exige os módulos CamposExtra e STOCKS.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            id_grupo: ID numérico do GRUPO de campos extra (não de um campo
                individual), de `listar_campos_extra_artigo`.
            confirm: False (omissão) simula e mostra os campos extra atuais; True
                remove de forma irreversível.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido", "registo_atual"}.
            Execução: {"eliminado": True, "resposta_api"}.

        Erros:
            404 se o artigo não existir ou o grupo não estiver associado (também ao
            repetir).
        """
        atuais = await obter_ou_404(
            client,
            f"/stocks/articles/{segmento_artigo(id_artigo)}/extra-fields",
            f"Não existe nenhum artigo com o código '{id_artigo}'.",
        )
        return await executar_eliminacao(
            client,
            acao="remover_grupo_campos_extra_artigo",
            endpoint=f"/stocks/articles/{segmento_artigo(id_artigo)}/extra-fields/{id_grupo}",
            descricao=f"remover o grupo de campos extra {id_grupo} do artigo '{id_artigo}'",
            confirm=confirm,
            registo_atual=atuais,
        )

    @mcp.tool()
    async def listar_artigos(
        descricao: str | None = None,
        referencia: str | None = None,
        codigo_barras: str | None = None,
        id_familia: str | None = None,
        id_subfamilia: str | None = None,
        id_subsubfamilia: str | None = None,
        id_marca: str | None = None,
        tipo_artigo: Literal["N", "S", "O"] | None = None,
        ativo: bool | None = None,
        conjunto: bool | None = None,
        preco_venda_min: float | None = None,
        preco_venda_max: float | None = None,
        stock_min: float | None = None,
        stock_max: float | None = None,
        atualizado_desde: str | None = None,
        ordenar: str | None = None,
        todos_campos: bool = False,
        extra: dict[str, Any] | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista o catálogo de artigos com filtros por preço de venda, stock, marca,
        família, tipo, estado ou data de alteração (`GET /stocks/articles`). Usa
        para percorrer o catálogo inteiro (ex. sincronizar artigos alterados desde
        uma data) ou responder a "artigos com stock abaixo de X". Para pesquisar
        por texto parcial na referência, descrição e código de barras usa
        `procurar_artigos`; para a ficha completa, `obter_artigo`.
        Paginação por cursor: repete com `cursor` = "seguinte" enquanto
        "tem_mais" for true.

        Args:
            descricao: texto contido na descrição (sem distinguir maiúsculas).
            referencia: início da referência do artigo, ex. "REF-" (para a
                referência exata usa `obter_artigo`).
            codigo_barras: código de barras exato.
            id_familia: código da família, campo "id" de `listar_familias`.
            id_subfamilia: código da subfamília, de `listar_subfamilias`.
            id_subsubfamilia: código da sub-subfamília, de `listar_subsubfamilias`.
            id_marca: ID da marca, campo "id" de `listar_marcas_artigo`.
            tipo_artigo: "N" normal (com stock), "S" serviço, "O" outro.
            ativo: True só ativos, False só inativos; omitido devolve ambos.
            conjunto: True só artigos marcados como conjunto (campo "is_set");
                False só os que não são. Não filtra kits: para esses usa
                `listar_artigos_kit`.
            preco_venda_min: preço de venda mínimo (sem IVA).
            preco_venda_max: preço de venda máximo (sem IVA).
            stock_min: stock total mínimo (todos os armazéns).
            stock_max: stock total máximo; ex. 0 para artigos sem stock.
            atualizado_desde: só artigos alterados a partir desta data/hora,
                "AAAA-MM-DD" ou "AAAA-MM-DD HH:MM:SS".
            ordenar: campo de ordenação, com "-" à frente para descendente (ex.
                "-updated_at", "description"); omissão: referência.
            todos_campos: True acrescenta os campos adicionais (custo médio e
                último, margem, lotes, números de série, quantidades encomendadas,
                ...); a API não aceita escolher campos adicionais um a um.
            extra: outros filtros da API como parâmetros de pesquisa, ex.
                {"vat_id": "N", "filter[part_number][sw]": "AB", "is_tire": true,
                "active_for_web": true}.
            limit: máximo de artigos por página (omissão 50, máximo 250).
            cursor: valor de "seguinte" da página anterior; omite na primeira.

        Returns:
            "artigos": lista de {"id" (referência), "description", "article_type",
            "cost_price", "selling_price", "vat_id", "measurement_unit_id",
            "stock_quantity", "active", "is_set", "updated_at", ...}. "seguinte"
            (cursor da página seguinte ou null), "tem_mais", "por_pagina".

        Erros:
            422 se um filtro tiver um valor inválido (ex. `tipo_artigo`) ou o cursor
            tiver sido alterado.
        """
        filtros = {
            "filter[description][ct]": descricao,
            "filter[id][sw]": referencia,
            "filter[barcode][eq]": codigo_barras,
            "family_id": id_familia,
            "sub_family_id": id_subfamilia,
            "sub_sub_family_id": id_subsubfamilia,
            "brand_id": id_marca,
            "article_type": tipo_artigo,
            "active": ativo,
            "is_set": conjunto,
            "filter[selling_price][gte]": preco_venda_min,
            "filter[selling_price][lte]": preco_venda_max,
            "filter[stock_quantity][gte]": stock_min,
            "filter[stock_quantity][lte]": stock_max,
            "filter[updated_at][gte]": atualizado_desde,
            "sort": ordenar,
            "limit": limit,
            "cursor": cursor,
        }
        params: dict[str, Any] = {k: v for k, v in filtros.items() if v is not None}
        if todos_campos:
            params["additional_fields_all"] = True
        mesclar_extra(params, extra)

        response = await client.get("/stocks/articles", params=params)
        meta = response.get("meta", {})
        return {
            "artigos": response.get("data", []),
            "seguinte": meta.get("next"),
            "tem_mais": meta.get("has_more"),
            "por_pagina": meta.get("per_page"),
        }

    @mcp.tool()
    async def listar_tabela_precos(
        ids_artigo: list[str] | None = None,
        classificacoes: list[str] | None = None,
        atualizado_desde: str | None = None,
        atualizado_ate: str | None = None,
        criado_desde: str | None = None,
        criado_ate: str | None = None,
        detalhada: bool = True,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista as regras da tabela de preços e descontos de TODOS os artigos, com
        filtro por artigos, classificações de cliente ou datas (`GET
        /stocks/articles/prices-table`; com `detalhada=False`, `GET
        /stocks/prices-table`). Usa para rever ou exportar campanhas e descontos em
        vigor. Para as regras de um só artigo usa `listar_campanhas_preco_artigo`;
        para o preço final de um cliente, `consultar_precos_cliente`; para criar ou
        editar uma regra, `criar_campanha_preco`.
        Os dados do colaborador que criou ou alterou cada regra ficam reduzidos ao
        ID ("created_by_id", "updated_by_id").

        Args:
            ids_artigo: só regras destes artigos (referências, ex. ["REF-001"]).
            classificacoes: só regras destas classificações de cliente (códigos,
                ex. ["01"]).
            atualizado_desde: alteradas a partir de, "AAAA-MM-DD HH:MM:SS" ou
                "AAAA-MM-DD" (desde o início desse dia).
            atualizado_ate: alteradas até, "AAAA-MM-DD HH:MM:SS" ou "AAAA-MM-DD"
                (até ao fim desse dia).
            criado_desde: criadas a partir de, no mesmo formato.
            criado_ate: criadas até, no mesmo formato.
            detalhada: True (omissão) inclui classificação, forma de pagamento,
                datas de validade ("start_date", "end_date") e tipo de desconto;
                False devolve só preço e descontos de cada regra.
            limit: máximo de regras por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            "regras": lista de {"id", "type", "description", "article_id", "price",
            "discount_perc" a "discount_perc5", "created_by_id", "updated_by_id"};
            com `detalhada`, também "classification_id", "payment_method_id",
            "start_date", "end_date", "label", "discount_type", "article" e
            "classification" (só id e descrição). "pagina", "por_pagina",
            "tem_mais" (sem total).

        Erros:
            ValueError se uma data não tiver um dos formatos indicados.
        """
        filtros = {
            "articles[]": ids_artigo or None,
            "classifications[]": classificacoes or None,
            "updated_at[from]": _data_hora(atualizado_desde, "atualizado_desde", "00:00:00"),
            "updated_at[to]": _data_hora(atualizado_ate, "atualizado_ate", "23:59:59"),
            "created_at[from]": _data_hora(criado_desde, "criado_desde", "00:00:00"),
            "created_at[to]": _data_hora(criado_ate, "criado_ate", "23:59:59"),
            "limit": limit,
            "page": page,
        }
        params: dict[str, Any] = {k: v for k, v in filtros.items() if v is not None}
        endpoint = "/stocks/articles/prices-table" if detalhada else "/stocks/prices-table"
        response = await client.get(endpoint, params=params)
        meta = response.get("meta", {})
        return {
            "regras": [_linha_tabela_precos(linha) for linha in response.get("data", [])],
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def listar_stock_detalhado_armazens_artigo(
        id_artigo: str,
        ids_armazem: list[int] | None = None,
        atualizado_desde: str | None = None,
    ) -> dict[str, Any]:
        """Stock de um artigo em cada armazém com quantidade disponível, reservada e
        outras métricas de stock (`GET /stocks/articles/{id}/warehouses-stock`).
        Nas empresas com o módulo de setores ativo a API responde com erro interno
        (500); nesse caso usa `listar_stock_armazens_artigo` (stock, mínimos,
        localização por armazém) ou `consultar_stock` (só quantidades e total).

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            ids_armazem: só estes armazéns (campo "id" de `listar_armazens`).
            atualizado_desde: só registos alterados a partir desta data,
                "AAAA-MM-DD".

        Returns:
            "armazens": lista com uma entrada por armazém (armazém, quantidades
            disponível e reservada, ...).

        Erros:
            404 se o artigo não existir. 500 nas empresas com o módulo de setores.
        """
        params: dict[str, Any] = {}
        if ids_armazem:
            if len(ids_armazem) == 1:
                params["filter[warehouse_id][eq]"] = ids_armazem[0]
            else:
                params["filter[warehouse_id][in]"] = ",".join(str(i) for i in ids_armazem)
        if atualizado_desde is not None:
            params["filter[updated_at][gte]"] = atualizado_desde
        endpoint = f"/stocks/articles/{segmento_artigo(id_artigo)}/warehouses-stock"
        try:
            response = await client.get(endpoint, params=params)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe nenhum artigo com o código '{id_artigo}'."
            ) from exc
        except OfficegestAPIError as exc:
            if exc.status_code < 500:
                raise
            raise OfficegestAPIError(
                status_code=exc.status_code,
                message=(
                    "A API não conseguiu devolver o stock detalhado deste artigo (erro "
                    "interno, comum nas empresas com o módulo de setores). Usa "
                    "listar_stock_armazens_artigo ou consultar_stock."
                ),
                endpoint=exc.endpoint,
                body=exc.body,
            ) from exc
        return {"armazens": response.get("data", [])}

    @mcp.tool()
    async def adicionar_componente_kit(
        id_artigo: str,
        id_componente: str,
        quantidade: float,
        unidade: str | None = None,
    ) -> dict[str, Any]:
        """Acrescenta um componente a um kit de venda (`POST
        /stocks/articles/{id}/kits`), na linha livre seguinte. Não mexe em stock;
        desfaz-se com `remover_componente_kit`. Para ver os componentes atuais usa
        `listar_kits_artigo`; para montar kits com movimentos de stock,
        `criar_montagem_kit`.

        Args:
            id_artigo: referência do artigo kit (ex. "KIT-001"), de
                `listar_artigos_kit`.
            id_componente: referência do artigo componente (ex. "REF-001"); tem de
                existir, ser diferente do kit e ainda não estar no kit.
            quantidade: quantidade do componente por unidade de kit (> 0).
            unidade: código da unidade de medida (de `listar_unidades_medida`);
                omissão: a unidade do componente.

        Returns:
            "componente": a linha criada, devolvida pela API.

        Erros:
            422 se o componente não existir, for o próprio kit, já estiver no kit
            ou a quantidade não for positiva. 403 sem o privilégio de kits.
        """
        if quantidade <= 0:
            raise ValueError("quantidade tem de ser maior que 0.")
        dados: dict[str, Any] = {"article_id": id_componente, "quantity": quantidade}
        if unidade is not None:
            dados["unit"] = unidade
        response = await client.post(f"/stocks/articles/{segmento_artigo(id_artigo)}/kits", json=dados)
        return {"componente": (response or {}).get("data")}

    async def remover_componente_kit(
        id_artigo: str, linha: int, confirm: bool = False
    ) -> dict[str, Any]:
        """Remove uma linha de componente de um kit de venda (`DELETE
        /stocks/articles/{id}/kits/{linha}`). Sem `confirm=True` só simula e mostra
        o componente dessa linha. Não mexe em stock; volta-se a acrescentar com
        `adicionar_componente_kit`.

        Args:
            id_artigo: referência do artigo kit (ex. "KIT-001").
            linha: número da linha, campo "line" de `listar_kits_artigo`.
            confirm: False (omissão) simula; True remove a linha.

        Returns:
            Simulação: {"simulacao": True, "aviso", "pedido", "registo_atual"}.
            Execução: {"eliminado": True}.

        Erros:
            404 se o artigo não existir. `ValueError` se o kit não tiver essa
            linha. 409 se houver mais do que um componente com o mesmo número de
            linha.
        """
        componentes = await _componentes_kit(id_artigo)
        atual = next(
            (
                c for c in (componentes if isinstance(componentes, list) else [])
                if isinstance(c, dict) and str(c.get("line")) == str(linha)
            ),
            None,
        )
        if atual is None:
            raise ValueError(
                f"O kit '{id_artigo}' não tem a linha {linha}; vê as linhas em "
                "listar_kits_artigo."
            )
        return await executar_eliminacao(
            client,
            acao="remover_componente_kit",
            endpoint=f"/stocks/articles/{segmento_artigo(id_artigo)}/kits/{linha}",
            descricao=f"remover a linha {linha} do kit '{id_artigo}'",
            confirm=confirm,
            registo_atual=atual,
        )

    async def _componentes_kit(id_artigo: str) -> Any:
        # A lista é paginada (50 por omissão): pede o máximo para ter todas as linhas.
        try:
            response = await client.get(
                f"/stocks/articles/{segmento_artigo(id_artigo)}/kits", params={"limit": _MAX_POR_PAGINA}
            )
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe nenhum artigo com o código '{id_artigo}'."
            ) from exc
        return response.get("data", []) if isinstance(response, dict) else response

    async def _movimento_kit(
        operacao: Literal["compose", "decompose"],
        id_artigo: str,
        quantidade: float,
        id_armazem: int,
        componentes: list[dict[str, Any]] | None,
        lote: str | None,
        numeros_serie: list[str] | None,
        confirm: bool,
    ) -> dict[str, Any]:
        if quantidade <= 0:
            raise ValueError("quantidade tem de ser maior que 0.")
        endpoint = f"/stocks/articles/{segmento_artigo(id_artigo)}/kits/{operacao}"
        componentes_kit: Any = None
        if componentes is None or not confirm:
            componentes_kit = await _componentes_kit(id_artigo)
            if not componentes_kit:
                raise ValueError(
                    f"O artigo '{id_artigo}' não tem componentes de kit (ver "
                    "listar_kits_artigo)."
                )
        if componentes is None:
            componentes = [
                {"article_id": c.get("article_id"), "warehouse_id": id_armazem}
                for c in componentes_kit
                if isinstance(c, dict)
            ]
        else:
            _validar_lista_objetos(
                componentes, "componentes", '[{"article_id": "REF-001", "warehouse_id": 1}]'
            )
        dados: dict[str, Any] = {
            "quantity": quantidade,
            "warehouse_id": id_armazem,
            "components": componentes,
        }
        if lote is not None:
            dados["lot"] = lote
        if numeros_serie is not None:
            dados["serial_numbers"] = numeros_serie
        if not confirm:
            acao = "montar" if operacao == "compose" else "desmontar"
            return simular_escrita(
                f"{acao} {quantidade} unidade(s) do kit '{id_artigo}' no armazém {id_armazem}",
                "POST", endpoint, dados, componentes_kit=componentes_kit,
            )
        response = await client.post(endpoint, json=dados)
        return {"resultado": (response or {}).get("data")}

    @mcp.tool()
    async def criar_montagem_kit(
        id_artigo: str,
        quantidade: float,
        id_armazem: int,
        componentes: list[dict[str, Any]] | None = None,
        lote: str | None = None,
        numeros_serie: list[str] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Monta unidades de um kit a partir dos componentes em stock (`POST
        /stocks/articles/{id}/kits/compose`): uma saída de stock por armazém de
        componente e uma entrada do kit, valorizado pelo custo médio dos
        componentes, tudo numa só transação. Muda o stock e a API não a desfaz
        (o inverso é `criar_desmontagem_kit`), por isso por omissão
        (`confirm=False`) só simula e mostra os componentes do kit; mostra a
        simulação ao utilizador e só depois repete com `confirm=True`.

        Args:
            id_artigo: referência do artigo kit (ex. "KIT-001"), de
                `listar_artigos_kit`.
            quantidade: unidades de kit a montar (> 0).
            id_armazem: armazém que recebe os kits ("id" de `listar_armazens`).
            componentes: uma entrada por componente do kit, todos incluídos:
                {"article_id", "warehouse_id" (de onde sai)} e, quando o componente
                os usa, "lot" e "serial_numbers" (quantidade x quantidade por kit).
                Omitido: todos os componentes saem de `id_armazem`, sem lote.
            lote: lote do kit, obrigatório (e existente) se o kit usar lotes.
            numeros_serie: números de série do kit, obrigatórios se o kit os usar:
                exatamente `quantidade` valores ainda sem stock.
            confirm: False (omissão) só simula; True regista os movimentos.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "componentes_kit". Com
            `confirm=True`: "resultado" com os movimentos criados.

        Erros:
            422 se faltar um componente, não houver stock, ou faltar lote ou
            número de série. 404 se o artigo não existir.
        """
        return await _movimento_kit(
            "compose", id_artigo, quantidade, id_armazem, componentes, lote,
            numeros_serie, confirm,
        )

    @mcp.tool()
    async def criar_desmontagem_kit(
        id_artigo: str,
        quantidade: float,
        id_armazem: int,
        componentes: list[dict[str, Any]] | None = None,
        lote: str | None = None,
        numeros_serie: list[str] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Desmonta unidades de um kit nos seus componentes (`POST
        /stocks/articles/{id}/kits/decompose`): uma saída de stock do kit e uma
        entrada por armazém de componente, numa só transação. Muda o stock e a API
        não a desfaz (o inverso é `criar_montagem_kit`), por isso por omissão
        (`confirm=False`) só simula e mostra os componentes do kit; mostra a
        simulação ao utilizador e só depois repete com `confirm=True`.

        Args:
            id_artigo: referência do artigo kit (ex. "KIT-001"), de
                `listar_artigos_kit`.
            quantidade: unidades de kit a desmontar (> 0, até ao stock do kit no
                armazém).
            id_armazem: armazém de onde saem os kits ("id" de `listar_armazens`).
            componentes: uma entrada por componente do kit, todos incluídos:
                {"article_id", "warehouse_id" (que o recebe)} e, quando o componente
                os usa, "lot" (existente) e "serial_numbers" (ainda sem stock).
                Omitido: todos os componentes entram em `id_armazem`, sem lote.
            lote: lote do kit com stock no armazém, se o kit usar lotes.
            numeros_serie: números de série do kit em stock no armazém, se o kit
                os usar (`quantidade` valores).
            confirm: False (omissão) só simula; True regista os movimentos.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "componentes_kit". Com
            `confirm=True`: "resultado" com os movimentos criados.

        Erros:
            422 se a quantidade passar o stock do kit, faltar um componente, lote
            ou número de série. 404 se o artigo não existir.
        """
        return await _movimento_kit(
            "decompose", id_artigo, quantidade, id_armazem, componentes, lote,
            numeros_serie, confirm,
        )

    @mcp.tool()
    async def criar_varios_artigos(
        artigos: list[dict[str, Any]],
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria vários artigos num só pedido (`POST /stocks/articles/bulk/create`),
        com o resultado de cada um (criado ou erro). Por omissão (`confirm=False`)
        só simula; mostra a lista ao utilizador e só depois repete com
        `confirm=True`. ATENÇÃO: a versão atual da API recusa qualquer lista nesta
        rota (problema conhecido, a corrigir numa versão futura) e nada é criado;
        a tool devolve então um erro claro. Até lá cria os artigos um a um com
        `criar_artigo`.

        Args:
            artigos: lista de artigos com os campos de `criar_artigo` em nomes da
                API, ex. [{"id": "REF-001", "description": "Filtro de óleo",
                "article_type": "N", "vat_id": "N", "measurement_unit_id": "UN"}].
            confirm: False (omissão) só simula; True cria os artigos.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "numero_artigos". Com
            `confirm=True`: "resultado" com o estado de cada artigo.

        Erros:
            422 se faltarem campos obrigatórios ou a API recusar a lista (com a
            versão atual, sempre).
        """
        _validar_lista_objetos(artigos, "artigos", '[{"id": "REF-001", "description": "..."}]')
        dados = {"articles": artigos}
        if not confirm:
            return simular_escrita(
                f"criar {len(artigos)} artigo(s)",
                "POST", "/stocks/articles/bulk/create", dados, numero_artigos=len(artigos),
            )
        try:
            response = await client.post("/stocks/articles/bulk/create", json=dados)
        except OfficegestAPIError as exc:
            raise _erro_lote_artigos(exc, "criar_artigo") from exc
        return {"resultado": (response or {}).get("data")}

    @mcp.tool()
    async def atualizar_varios_artigos(
        artigos: list[dict[str, Any]],
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Altera vários artigos num só pedido (`POST /stocks/articles/bulk/update`),
        com o resultado de cada um. Por omissão (`confirm=False`) só simula; mostra
        a lista ao utilizador e só depois repete com `confirm=True`. ATENÇÃO: a
        versão atual da API recusa qualquer lista nesta rota (problema conhecido, a
        corrigir numa versão futura) e nada é alterado; a tool devolve então um
        erro claro. Até lá altera os artigos um a um com `atualizar_artigo`.

        Args:
            artigos: lista de {"id" (referência do artigo), campos a alterar com os
                nomes da API}, ex. [{"id": "REF-001", "selling_price": 12.5}].
            confirm: False (omissão) só simula; True altera os artigos.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "numero_artigos". Com
            `confirm=True`: "resultado" com o estado de cada artigo.

        Erros:
            `ValueError` se um artigo não tiver "id". 422 se um campo for inválido
            ou a API recusar a lista (com a versão atual, sempre).
        """
        _validar_lista_objetos(artigos, "artigos", '[{"id": "REF-001", "selling_price": 12.5}]')
        sem_id = [i for i, artigo in enumerate(artigos) if not artigo.get("id")]
        if sem_id:
            raise ValueError(
                f"artigos{sem_id} não têm 'id' (referência do artigo a alterar)."
            )
        dados = {"articles": artigos}
        if not confirm:
            return simular_escrita(
                f"alterar {len(artigos)} artigo(s)",
                "POST", "/stocks/articles/bulk/update", dados, numero_artigos=len(artigos),
            )
        try:
            response = await client.post("/stocks/articles/bulk/update", json=dados)
        except OfficegestAPIError as exc:
            raise _erro_lote_artigos(exc, "atualizar_artigo") from exc
        return {"resultado": (response or {}).get("data")}

    @mcp.tool()
    async def adicionar_linhas_contagem_stock(
        id_contagem: int,
        linhas: list[dict[str, Any]],
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista quantidades contadas numa contagem de inventário aberta (`POST
        /stocks/recounts/{id}/lines`). A quantidade SOMA-SE à já registada para o
        mesmo artigo e lote, e a API não permite retirar linhas, por isso por
        omissão (`confirm=False`) só simula e mostra o estado da contagem; mostra a
        simulação ao utilizador e só depois repete com `confirm=True`. A API
        responde com sucesso mesmo quando recusa linhas: vê sempre
        "linhas_recusadas". Linhas iguais juntam-se numa só, com a quantidade
        somada (a API descartaria a repetição). ATENÇÃO: a versão atual da API
        não regista nenhuma linha (problema conhecido, a corrigir numa versão
        futura); a tool deteta-o e devolve um erro claro: regista as contagens
        na aplicação Officegest.

        Args:
            id_contagem: ID numérico da contagem, campo "id" de
                `listar_contagens_stock` (tem de estar aberta, "status" "A").
            linhas: lista de {"quantity"} com "article_id" (referência) ou
                "barcode" e, nos artigos com lotes, "lot"; ex. [{"article_id":
                "REF-001", "quantity": 5}].
            confirm: False (omissão) só simula; True regista as linhas.

        Returns:
            Simulação: "simulacao", "aviso", "pedido", "contagem" (estado e
            armazém). Com `confirm=True`: "linhas_registadas" e "linhas_recusadas"
            (cada uma com o motivo em "type", ex. "Article not found"). Nos
            dois, "linhas_repetidas" se houve linhas juntas.

        Erros:
            404 se a contagem não existir. 422 "Recount is not open" se estiver
            fechada; 422 se faltar "quantity". `ValueError` se uma linha não tiver
            "article_id" nem "barcode". Erro da API (problema conhecido) se as
            linhas não forem registadas.
        """
        _validar_lista_objetos(linhas, "linhas", '[{"article_id": "REF-001", "quantity": 5}]')
        linhas = _linhas_stock(linhas)
        for indice, linha in enumerate(linhas):
            if not (linha.get("article_id") or linha.get("barcode")):
                raise ValueError(f"linhas[{indice}] precisa de 'article_id' ou 'barcode'.")
            quantidade = linha.get("quantity")
            if isinstance(quantidade, bool) or not isinstance(quantidade, (int, float)):
                raise ValueError(f"linhas[{indice}].quantity tem de ser um número.")
        linhas, repetidas = distinguir_linhas_repetidas(linhas, ())
        endpoint = f"/stocks/recounts/{id_contagem}/lines"
        dados = {"lines": linhas}
        if not confirm:
            contagem = await obter_ou_404(
                client,
                f"/stocks/recounts/{id_contagem}",
                f"Não existe nenhuma contagem de inventário com o ID {id_contagem}.",
            )
            resumo = (
                {k: contagem.get(k) for k in ("id", "description", "status", "warehouse")}
                if isinstance(contagem, dict) else contagem
            )
            return simular_escrita(
                f"registar {len(linhas)} linha(s) na contagem {id_contagem}",
                "POST", endpoint, dados, contagem=resumo, **repetidas,
            )
        response = await client.post(endpoint, json=dados)
        resultado = response.get("data", response) if isinstance(response, dict) else {}
        if not isinstance(resultado, dict):
            resultado = {}
        if _contagem_sem_linhas_lidas(resultado):
            raise OfficegestAPIError(
                status_code=200,
                message=(
                    "A API respondeu com sucesso mas não registou nenhuma linha: a "
                    "versão atual não lê a lista de linhas (problema conhecido da "
                    "API, a corrigir numa versão futura). A contagem ficou igual. "
                    "Regista as quantidades na aplicação Officegest."
                ),
                endpoint=endpoint,
                body=response,
            )
        return {
            "linhas_registadas": resultado.get("lines_success", []),
            "linhas_recusadas": resultado.get("lines_error", []),
            **repetidas,
        }

    @mcp.tool()
    async def listar_codigos_barras_artigo(
        id_artigo: str, limit: int | None = None, page: int | None = None
    ) -> dict[str, Any]:
        """Códigos de barras de um artigo (`GET /stocks/articles/{id}/barcodes`):
        primeiro o principal ("is_main" true, se o artigo tiver), depois os
        secundários por ordem. Para procurar um artigo pelo código de barras,
        usa `procurar_artigos`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001"), de `procurar_artigos`.
            limit: códigos por página (omissão 50, máximo 250).
            page: número da página, a partir de 1.

        Returns:
            {"codigos_barras": [{"barcode", "is_main"}], "tem_mais"}.

        Erros:
            404 se o artigo não existir.
        """
        response = await client.get(
            f"/stocks/articles/{segmento_artigo(id_artigo)}/barcodes",
            params=_parametros(limit=limit, page=page),
        )
        return {
            "codigos_barras": response.get("data", []),
            "tem_mais": response.get("meta", {}).get("has_more"),
        }

    @mcp.tool()
    async def adicionar_codigos_barras_artigo(id_artigo: str, codigos: list[str]) -> dict[str, Any]:
        """Acrescenta códigos de barras secundários a um artigo (`POST
        /stocks/articles/{id}/barcodes`), com a mesma verificação da ficha do
        artigo: um código já usado por outro artigo (como referência, código
        principal ou secundário) é recusado. Todos são verificados antes de
        gravar: ou ficam todos ou nenhum. Retira-se com
        `eliminar_codigo_barras_artigo`. O código principal muda-se com
        `atualizar_artigo` ou `gerar_codigo_barras_artigo`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001").
            codigos: um ou mais códigos de barras, ex. ["5601234567890"].

        Returns:
            {"codigos_barras": [{"barcode", "is_main"}]} com os acrescentados.

        Erros:
            409 se um código já pertencer a outro artigo. 404 se o artigo não
            existir. ValueError se a lista vier vazia.
        """
        limpos = [str(c).strip() for c in codigos if str(c).strip()]
        if not limpos:
            raise ValueError("Indica pelo menos um código de barras em 'codigos'.")
        corpo: dict[str, Any] = {"barcode": limpos[0]} if len(limpos) == 1 else {"barcodes": limpos}
        response = await client.post(f"/stocks/articles/{segmento_artigo(id_artigo)}/barcodes", json=corpo)
        return {"codigos_barras": response.get("data", []) if isinstance(response, dict) else []}

    async def eliminar_codigo_barras_artigo(
        id_artigo: str, codigo: str, confirm: bool = False
    ) -> dict[str, Any]:
        """Retira um código de barras secundário de um artigo (`DELETE
        /stocks/articles/{id}/barcodes`). O principal não se retira aqui:
        muda-se na ficha (`atualizar_artigo`).

        Por omissão (`confirm=False`) só simula; passa `confirm=True` para
        retirar.

        Args:
            id_artigo: referência do artigo (ex. "REF-001").
            codigo: o código de barras secundário a retirar (ver
                `listar_codigos_barras_artigo`).
            confirm: `False` (omissão) só simula; `True` retira a sério.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`:
            {"eliminado": true}.

        Erros:
            404 se o artigo ou o código não existirem; 422 se for o principal.
        """
        codificado = base64.b64encode(codigo.strip().encode()).decode()
        segmento = segmento_artigo(id_artigo)
        if not confirm:
            return await executar_eliminacao(
                client, acao="eliminar_codigo_barras_artigo",
                endpoint=f"/stocks/articles/{segmento}/barcodes",
                descricao=f"retirar o código de barras '{codigo}' do artigo '{id_artigo}'",
                confirm=False, corpo={"barcode": codigo.strip()},
            )
        await client.delete(f"/stocks/articles/{segmento}/barcodes", params={"barcode": codificado})
        audit.registar(
            "eliminar_codigo_barras_artigo",
            utilizador_id=await client.ensure_user_id(),
            detalhe={"artigo": id_artigo, "codigo": codigo.strip()},
        )
        return {"eliminado": True}

    _CAMPOS_FORNECEDOR_ARTIGO = (
        "unit", "preferential", "supplier_article_code", "supplier_barcode", "price",
        "agreed_price", "currency_id", "rappel", "min_order_qty", "order_multiple",
        "supint_stock", "discount1", "discount2", "discount3", "discount4", "discount5",
    )

    def _dados_fornecedor_artigo(
        referencia: str | None, preco: float | None, preferencial: bool | None,
        extra: dict[str, Any] | None, permitidos: tuple[str, ...],
    ) -> dict[str, Any]:
        dados = _parametros(supplier_article_code=referencia, price=preco, preferential=preferencial)
        mesclar_extra(dados, extra)
        desconhecidos = sorted(set(dados) - set(permitidos))
        if desconhecidos:
            raise ValueError(
                f"Campos não aceites: {desconhecidos}. Aceites: {sorted(permitidos)}."
            )
        return dados

    @mcp.tool()
    async def criar_fornecedor_artigo(
        id_artigo: str,
        id_fornecedor: int,
        referencia_fornecedor: str | None = None,
        preco: float | None = None,
        preferencial: bool | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Associa um fornecedor a um artigo (`POST
        /stocks/articles/{id}/suppliers`), como no separador Fornecedores da
        ficha do artigo. A unidade é, por omissão, a do artigo e os descontos
        não indicados ficam 0. Com `preferencial=True`, os outros fornecedores
        do artigo deixam de ser preferenciais. Altera-se com
        `atualizar_fornecedor_artigo` e retira-se com `eliminar_fornecedor_artigo`.

        Args:
            id_artigo: referência do artigo (ex. "REF-001").
            id_fornecedor: ID do fornecedor ("id" de `procurar_fornecedores`).
            referencia_fornecedor: referência do artigo no fornecedor.
            preco: preço de compra (sem IVA).
            preferencial: True para ficar o fornecedor preferencial.
            extra: outros campos: "unit", "supplier_barcode", "agreed_price",
                "currency_id" (ex. "EUR"), "rappel", "min_order_qty",
                "order_multiple", "supint_stock", "discount1" a "discount5" (%).

        Returns:
            A associação criada: "supplier_id", "supplier_name", "unit",
            "preferential", "supplier_article_code", "price", "discount1" a
            "discount5", etc.

        Erros:
            409 se o artigo já tiver este fornecedor nesta unidade (usa
            `atualizar_fornecedor_artigo`). 404 se o artigo não existir; 422
            se o fornecedor não existir.
        """
        dados = _dados_fornecedor_artigo(
            referencia_fornecedor, preco, preferencial, extra, _CAMPOS_FORNECEDOR_ARTIGO
        )
        dados = {"supplier_id": id_fornecedor, **dados}
        response = await client.post(f"/stocks/articles/{segmento_artigo(id_artigo)}/suppliers", json=dados)
        return response.get("data", {}) if isinstance(response, dict) else {}

    @mcp.tool()
    async def atualizar_fornecedor_artigo(
        id_artigo: str,
        id_fornecedor: int,
        referencia_fornecedor: str | None = None,
        preco: float | None = None,
        preferencial: bool | None = None,
        unidade: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Altera a associação de um fornecedor a um artigo (`PATCH
        /stocks/articles/{id}/suppliers/{fornecedor}`): só muda o que enviares;
        um desconto não enviado mantém-se (envia 0 para o limpar). Com
        `preferencial=True`, os outros fornecedores deixam de ser preferenciais.

        Args:
            id_artigo: referência do artigo (ex. "REF-001").
            id_fornecedor: ID do fornecedor associado (ver
                `listar_fornecedores_artigo`).
            referencia_fornecedor: nova referência do artigo no fornecedor.
            preco: novo preço de compra (sem IVA).
            preferencial: True/False para (des)marcar como preferencial.
            unidade: unidade da associação; obrigatória só quando o artigo tem
                este fornecedor em mais de uma unidade.
            extra: outros campos: "supplier_barcode", "agreed_price",
                "currency_id", "rappel", "min_order_qty", "order_multiple",
                "supint_stock", "discount1" a "discount5".

        Returns:
            A associação atualizada (mesmos campos de `criar_fornecedor_artigo`).

        Erros:
            404 se o artigo não tiver este fornecedor; 422 se faltar `unidade`
            quando é precisa. ValueError se não houver nada para alterar.
        """
        permitidos = tuple(c for c in _CAMPOS_FORNECEDOR_ARTIGO if c != "unit")
        dados = _dados_fornecedor_artigo(referencia_fornecedor, preco, preferencial, extra, permitidos)
        if not dados:
            raise ValueError("Indica pelo menos um campo a alterar.")
        params = _parametros(unit=unidade)
        response = await client.request(
            "PATCH", f"/stocks/articles/{segmento_artigo(id_artigo)}/suppliers/{id_fornecedor}",
            params=params or None, json=dados,
        )
        corpo = response.json() if response.content else {}
        return corpo.get("data", {}) if isinstance(corpo, dict) else {}

    async def eliminar_fornecedor_artigo(
        id_artigo: str, id_fornecedor: int, unidade: str | None = None, confirm: bool = False
    ) -> dict[str, Any]:
        """Retira a associação de um fornecedor a um artigo (`DELETE
        /stocks/articles/{id}/suppliers/{fornecedor}`). O fornecedor e o artigo
        mantêm-se; só desaparece a referência e o preço desse fornecedor.

        Por omissão (`confirm=False`) só simula; passa `confirm=True` para
        retirar.

        Args:
            id_artigo: referência do artigo (ex. "REF-001").
            id_fornecedor: ID do fornecedor associado.
            unidade: unidade da associação; obrigatória só quando o artigo tem
                este fornecedor em mais de uma unidade (só essa é retirada).
            confirm: `False` (omissão) só simula; `True` retira a sério.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`:
            {"eliminado": true}.

        Erros:
            404 se o artigo não tiver este fornecedor; 422 se faltar `unidade`.
        """
        endpoint = f"/stocks/articles/{segmento_artigo(id_artigo)}/suppliers/{id_fornecedor}"
        descricao = f"retirar o fornecedor {id_fornecedor} do artigo '{id_artigo}'"
        if not confirm:
            return await executar_eliminacao(
                client, acao="eliminar_fornecedor_artigo", endpoint=endpoint,
                descricao=descricao + (f" (unidade {unidade})" if unidade else ""), confirm=False,
            )
        await client.delete(endpoint, params=_parametros(unit=unidade) or None)
        audit.registar(
            "eliminar_fornecedor_artigo",
            utilizador_id=await client.ensure_user_id(),
            detalhe={"endpoint": endpoint, "unidade": unidade},
        )
        return {"eliminado": True}

    registar_tools_eliminacao(
        mcp,
        client,
        eliminar_codigo_barras_artigo,
        eliminar_fornecedor_artigo,
        eliminar_marca_artigo,
        eliminar_unidade_medida,
        eliminar_artigo,
        remover_grupo_campos_extra_artigo,
        eliminar_modelo_etiqueta,
        remover_componente_kit,
    )
