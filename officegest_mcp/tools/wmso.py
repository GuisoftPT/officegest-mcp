"""Tools MCP para o módulo WMSO (armazém externo) da API v2.

Rotas usadas por um WMS externo para espelhar artigos, entidades e stock do
Officegest e devolver-lhe estados e quantidades. Notas internas (não vão
para o agente):

- `GET /wmso/articles` pagina por `page`/`limit` (`meta.current_page`,
  `per_page`, `has_more`); aceita `warehouse_id` (armazém da classe ABC e
  dos limites de stock).
- `GET /wmso/articles/{article}` descodifica o identificador quando é base64
  válido; um código simples que por acaso seja base64 válido seria
  descodificado — por isso a tool envia sempre o código em base64 (a não ser
  que o resultado tenha `/`). Artigo inexistente: `200` com `data: []`.
- `GET /wmso/articles/{barcode}/barcode`: só procura nos códigos de barras;
  inexistente dá `404`.
- `GET /wmso/customers/{code.address}` e `/wmso/suppliers/{...}`: sem `.`
  dá `400 "Invalid customer id"`; inexistente (ou inativo) dá `200` com
  `data: null`.
- `GET /wmso/stocks/check-diff/{warehouse}`: filtro opcional `article[]`;
  sem ele compara todos os artigos. Devolve só divergências (diff != 0) e
  os emails técnicos dos colaboradores a notificar desse armazém.
- `POST /wmso/documents` é uma leitura (só consulta): documentos de guia
  do dia corrente, exige também o módulo RWM (sem ele, lista vazia).
  Filtros no corpo: `warehouse_id`, `entity_ids`, `routes`.
- Escritas (`PATCH /wmso/users/warehouse`, `POST /wmso/processes/status/
  store-entry`, `POST /wmso/stocks`): corpo vazio dá `422` com os
  obrigatórios; simulam por omissão.
"""

from __future__ import annotations

import base64
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ..errors import OfficegestNotFoundError
from ._shared import mesclar_extra, simular_escrita


def _segmento_base64(valor: str) -> str:
    """Codifica `valor` em base64 para o caminho; devolve o valor original se
    a codificação tiver `/` (mudaria o caminho)."""
    codificado = base64.b64encode(valor.encode("utf-8")).decode("ascii")
    return valor if "/" in codificado else codificado


def _paginacao(response: Any) -> dict[str, Any]:
    meta = response.get("meta", {}) if isinstance(response, dict) else {}
    return {
        "pagina": meta.get("current_page"),
        "por_pagina": meta.get("per_page"),
        "tem_mais": meta.get("has_more"),
    }


def _dados(response: Any) -> Any:
    return response.get("data") if isinstance(response, dict) else None


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_artigos_wmso(
        armazem_id: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os artigos no formato do armazém externo WMSO, ordenados por
        código, com códigos de barras extra, stock, família, marca e classe ABC
        (`GET /wmso/articles`). Exige o módulo WMSO.
        Usa-a para sincronizar um WMS; para pesquisar artigos no dia a dia usa
        `procurar_artigos`.

        Args:
            armazem_id: código do armazém (ex. 1, de `listar_armazens`) usado
                para a classe ABC e os limites de stock mínimo/máximo; omissão:
                sem armazém.
            limit: artigos por página; omissão 50, máximo 250.
            page: página a devolver, a começar em 1.

        Returns:
            "artigos": lista com {id (código), description, stock_quantity,
            barcode, barcodes, family_description, brand_description, abc,
            min_stock_by_warehouse, max_stock_by_warehouse}. "pagina",
            "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if armazem_id is not None:
            params["warehouse_id"] = armazem_id
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        response = await client.get("/wmso/articles", params=params)
        return {"artigos": _dados(response) or [], **_paginacao(response)}

    @mcp.tool()
    async def obter_artigo_wmso(id_artigo: str, armazem_id: int | None = None) -> dict[str, Any]:
        """Devolve um artigo no formato do armazém externo WMSO, com códigos de
        barras e stock (`GET /wmso/articles/{article}`). Exige o módulo WMSO.
        Procura pelo código do artigo e, se não o encontrar, pelo código de
        barras. Para procurar só por código de barras usa
        `obter_artigo_codigo_barras_wmso`; para a ficha completa do artigo,
        `obter_artigo`.

        Args:
            id_artigo: código do artigo (ex. "REF-001"), de `listar_artigos_wmso`
                ou `procurar_artigos`.
            armazem_id: código do armazém (ex. 1) para a classe ABC e os
                limites de stock; omissão: sem armazém.

        Returns:
            "artigo": {id, description, stock_quantity, barcode, barcodes,
            family_description, brand_description, abc, ...}.

        Erros:
            404 se não houver artigo com esse código ou código de barras.
        """
        endpoint = f"/wmso/articles/{_segmento_base64(id_artigo)}"
        params = {"warehouse_id": armazem_id} if armazem_id is not None else None
        response = await client.get(endpoint, params=params)
        artigo = _dados(response)
        if not artigo:
            raise OfficegestNotFoundError(
                status_code=404,
                message=f"Não existe artigo com o código ou código de barras '{id_artigo}'.",
                endpoint=endpoint,
            )
        return {"artigo": artigo}

    @mcp.tool()
    async def obter_artigo_codigo_barras_wmso(
        codigo_barras: str, armazem_id: int | None = None
    ) -> dict[str, Any]:
        """Procura um artigo só pelo código de barras (principal ou extra),
        ignorando os códigos de artigo, no formato do armazém externo WMSO
        (`GET /wmso/articles/{barcode}/barcode`). Exige o módulo WMSO.
        Usa-a ao ler um código de barras; se o valor puder ser um código de
        artigo, usa `obter_artigo_wmso`.

        Args:
            codigo_barras: código de barras tal como lido (ex. "5601234567890");
                a tool codifica-o em base64, como a API exige.
            armazem_id: código do armazém (ex. 1) para a classe ABC e os
                limites de stock; omissão: sem armazém.

        Returns:
            "artigo": {id, description, stock_quantity, barcode, barcodes, ...}.

        Erros:
            404 se nenhum artigo tiver esse código de barras.
        """
        codificado = base64.b64encode(codigo_barras.encode("utf-8")).decode("ascii")
        if "/" in codificado or not codigo_barras.strip():
            raise ValueError(
                f"Código de barras inválido ({codigo_barras!r}): não pode ser usado nesta "
                "rota. Usa `obter_artigo_wmso` com o código do artigo."
            )
        params = {"warehouse_id": armazem_id} if armazem_id is not None else None
        response = await client.get(f"/wmso/articles/{codificado}/barcode", params=params)
        return {"artigo": _dados(response)}

    @mcp.tool()
    async def listar_tipos_cliente_wmso() -> dict[str, Any]:
        """Lista os tipos de cliente do armazém externo WMSO, com id e
        descrição (`GET /wmso/customer-types`). Exige o módulo WMSO.
        É a tabela de apoio que o WMS espelha; o tipo de cada cliente vem em
        `customer_type_id` de `obter_cliente_wmso`.

        Returns:
            "tipos_cliente": lista de {id, description} (vazia se não houver).
        """
        response = await client.get("/wmso/customer-types")
        return {"tipos_cliente": _dados(response) or []}

    @mcp.tool()
    async def obter_cliente_wmso(id_cliente: int, id_morada: int = 0) -> dict[str, Any]:
        """Devolve um cliente ativo no formato do armazém externo WMSO, para uma
        morada: nome, NIF, contactos preferenciais, morada, coordenadas, código
        de loja e etiqueta de rota (`GET /wmso/customers/{customer}`). Exige o
        módulo WMSO.
        Para a ficha comercial do cliente usa `obter_cliente`.

        Args:
            id_cliente: ID interno do cliente (ex. 180), de `procurar_clientes`.
            id_morada: código da morada alternativa do cliente; 0 (omissão) usa
                a morada principal.

        Returns:
            "cliente": {code ("180.000"), name, nif, customer_type_id, email,
            mobile, phone, street, city, zipcode, country_code, latitude,
            longitude, store_code, label_route}.

        Erros:
            404 se o cliente não existir, estiver inativo ou não tiver essa morada.
        """
        endpoint = f"/wmso/customers/{id_cliente}.{id_morada}"
        response = await client.get(endpoint)
        cliente = _dados(response)
        if not cliente:
            raise OfficegestNotFoundError(
                status_code=404,
                message=(
                    f"Não existe cliente ativo {id_cliente} com a morada {id_morada}. "
                    "Confirma o ID com `procurar_clientes`."
                ),
                endpoint=endpoint,
            )
        return {"cliente": cliente}

    @mcp.tool()
    async def obter_fornecedor_wmso(id_fornecedor: int, id_morada: int = 0) -> dict[str, Any]:
        """Devolve um fornecedor no formato do armazém externo WMSO, para uma
        morada: nome, NIF, contactos preferenciais, morada e país
        (`GET /wmso/suppliers/{supplier}`). Exige o módulo WMSO.
        Para a ficha completa do fornecedor usa `obter_fornecedor`.

        Args:
            id_fornecedor: ID interno do fornecedor (ex. 1), de
                `procurar_fornecedores`.
            id_morada: código da morada alternativa do fornecedor; 0 (omissão)
                usa a morada principal.

        Returns:
            "fornecedor": {code ("1.000"), name, nif, email, mobile, phone,
            street, city, zipcode, country_code}.

        Erros:
            404 se o fornecedor não existir ou não tiver essa morada.
        """
        endpoint = f"/wmso/suppliers/{id_fornecedor}.{id_morada}"
        response = await client.get(endpoint)
        fornecedor = _dados(response)
        if not fornecedor:
            raise OfficegestNotFoundError(
                status_code=404,
                message=(
                    f"Não existe fornecedor {id_fornecedor} com a morada {id_morada}. "
                    "Confirma o ID com `procurar_fornecedores`."
                ),
                endpoint=endpoint,
            )
        return {"fornecedor": fornecedor}

    @mcp.tool()
    async def verificar_diferencas_stock_wmso(
        armazem_id: int, ids_artigos: list[str] | None = None
    ) -> dict[str, Any]:
        """Compara, num armazém, o stock registado pelo armazém externo WMSO com
        o stock do Officegest e devolve só os artigos com diferença
        (`GET /wmso/stocks/check-diff/{warehouse}`). Exige o módulo WMSO.
        Usa-a para auditar a sincronização de stock; para o stock de um artigo
        por armazém usa `listar_stock_armazens_artigo`.

        Args:
            armazem_id: código do armazém (ex. 1), de `listar_armazens`.
            ids_artigos: códigos de artigo a comparar (ex. ["REF-001"]);
                omissão: todos os artigos do armazém.

        Returns:
            "diferencas": lista de {warehouse, article, family_description,
            wmso_qty, erp_qty, diff (WMSO menos Officegest)} (vazia se o stock
            coincidir). "emails_notificacao": emails dos colaboradores
            configurados para serem avisados das diferenças deste armazém.
        """
        params = {"article[]": ids_artigos} if ids_artigos else None
        response = await client.get(f"/wmso/stocks/check-diff/{armazem_id}", params=params)
        dados = _dados(response) or {}
        return {
            "diferencas": dados.get("differences", []),
            "emails_notificacao": dados.get("emails", []),
        }

    @mcp.tool()
    async def listar_documentos_guia_wmso(
        armazem_id: int | None = None,
        entidades: list[str] | None = None,
        rotas: list[str] | None = None,
    ) -> dict[str, Any]:
        """Lista os documentos de guia do dia corrente associados a processos,
        com as linhas a preparar no armazém externo WMSO (`POST /wmso/documents`).
        É só uma consulta, apesar do método POST: os filtros vão no corpo.
        Exige os módulos WMSO e RWM (sem o RWM a lista vem vazia).

        Args:
            armazem_id: código do armazém das linhas (ex. 1); omissão: todos.
            entidades: clientes no formato "id_cliente.morada" com a morada em
                3 dígitos (ex. ["180.000"]); omissão: todos.
            rotas: rotas de cliente do WMSO (ex. ["R1"], o `label_route` de
                `obter_cliente_wmso`); omissão: todas.

        Returns:
            "documentos": lista de {document (número), document_date,
            document_barcode, entity_code, route, lines: [{article_code,
            document_stamp, quantity, type, warehouse_code}]}. O
            `document_stamp` é o valor a usar em `linha_encomenda` de
            `criar_entrada_estado_wmso`.
        """
        corpo: dict[str, Any] = {}
        if armazem_id is not None:
            corpo["warehouse_id"] = armazem_id
        if entidades:
            corpo["entity_ids"] = entidades
        if rotas:
            corpo["routes"] = rotas
        response = await client.post("/wmso/documents", json=corpo)
        return {"documentos": _dados(response) or []}

    @mcp.tool()
    async def atualizar_armazem_utilizador_wmso(
        id_colaborador: int,
        armazem_id: int,
        origem: str | None = None,
        data_mudanca: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Muda a loja/armazém de trabalho de um colaborador (operador do WMS)
        no Officegest, como quando o operador troca de armazém na aplicação
        móvel (`PATCH /wmso/users/warehouse`). Exige o módulo WMSO.
        Simula por omissão: sem `confirm=True` só mostra o pedido. Se o
        colaborador já estiver nesse armazém, nada é gravado (`alterado`
        false).

        Args:
            id_colaborador: código do colaborador (ex. 12), de
                `procurar_colaboradores`.
            armazem_id: código da loja/armazém de destino (ex. 1), de
                `listar_armazens`; tem de estar ativo.
            origem: origem da mudança no WMS, até 32 caracteres (ex.
                "WMS_QR_CODE"); opcional.
            data_mudanca: momento da mudança em ISO-8601,
                "AAAA-MM-DDTHH:MM:SS+HH:MM"; opcional.
            confirm: False (omissão) simula; True grava.

        Returns:
            Simulação ({"simulacao", "aviso", "pedido"}) ou "alterado" (bool),
            "id_colaborador", "armazem_id".

        Erros:
            422 se o colaborador não existir ou o armazém não estiver ativo.
        """
        corpo: dict[str, Any] = {"external_id": id_colaborador, "warehouse_code": armazem_id}
        if origem is not None:
            corpo["source"] = origem
        if data_mudanca is not None:
            corpo["changed_at"] = data_mudanca
        if not confirm:
            return simular_escrita(
                f"mudar o colaborador {id_colaborador} para o armazém {armazem_id}",
                "PATCH", "/wmso/users/warehouse", corpo,
            )
        response = await client.patch("/wmso/users/warehouse", json=corpo)
        dados = _dados(response) or {}
        return {
            "alterado": dados.get("changed"),
            "id_colaborador": dados.get("external_id", id_colaborador),
            "armazem_id": dados.get("warehouse_code", armazem_id),
        }

    @mcp.tool()
    async def criar_entrada_estado_wmso(
        tipo: Literal["IN", "OUT"],
        armazem_id: int,
        quantidade: float,
        linha_encomenda: str | None = None,
        estado: str | None = None,
        data: str | None = None,
        quantidade_em_falta: float | None = None,
        info_localizacoes: str | None = None,
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Regista no Officegest uma mudança de estado de uma linha de documento
        vinda do armazém externo WMSO e atualiza o estado (e, nalguns estados,
        as quantidades) dessa linha (`POST /wmso/processes/status/store-entry`).
        Exige o módulo WMSO. Simula por omissão: sem `confirm=True` só mostra o
        pedido. A API não permite apagar entradas de estado.
        Estados de saída (OUT): received, ordered, in separation, separated,
        deconsolidate, in deconsolidation, deconsolidated, distribute,
        in distribution, distributed, deliver, in delivery, delivered, canceled.
        Estados de entrada (IN): received, incoming, pending depalletization,
        in depalletizing, depalletized, accepted, rejected.

        Args:
            tipo: "OUT" para documentos de saída (vendas, guias) ou "IN" para
                entradas (compras).
            armazem_id: código do armazém (ex. 1).
            quantidade: quantidade tratada pelo WMS na linha (ex. 10).
            linha_encomenda: linha do documento no formato
                "TIPO.NUMERO.LINHA.MODULO.PROCESSO", o `document_stamp` de
                `listar_documentos_guia_wmso`; sem ela só fica o registo.
            estado: novo estado, um dos da lista acima (ex. "separated").
            data: data e hora do estado, "AAAA-MM-DD HH:MM:SS"; opcional.
            quantidade_em_falta: quantidade em falta na linha (ex. 0).
            info_localizacoes: texto livre com as localizações de onde saiu ou
                para onde foi a mercadoria.
            extra: outros campos do corpo, se a API os aceitar.
            confirm: False (omissão) simula; True grava.

        Returns:
            Simulação ({"simulacao", "aviso", "pedido"}) ou "registado": True e
            "mensagem" da API.

        Erros:
            422 se faltar `tipo`, `armazem_id` ou `quantidade`, ou a data não
            estiver no formato pedido.
        """
        corpo: dict[str, Any] = {"type": tipo, "warehouse_code": armazem_id, "quantity": quantidade}
        opcionais = {
            "order_line": linha_encomenda,
            "status": estado,
            "date": data,
            "quantity_missing": quantidade_em_falta,
            "extra_info_locations": info_localizacoes,
        }
        corpo.update({k: v for k, v in opcionais.items() if v is not None})
        mesclar_extra(corpo, extra)
        endpoint = "/wmso/processes/status/store-entry"
        if not confirm:
            return simular_escrita(
                f"registar o estado '{estado or '(sem estado)'}' ({tipo}) no armazém {armazem_id}",
                "POST", endpoint, corpo,
            )
        response = await client.post(endpoint, json=corpo)
        mensagem = response.get("message") if isinstance(response, dict) else None
        if mensagem is None and isinstance(_dados(response), dict):
            mensagem = _dados(response).get("message")
        return {"registado": True, "mensagem": mensagem}

    @mcp.tool()
    async def atualizar_stock_wmso(
        id_artigo: str,
        armazem_id: int,
        localizacao: str,
        quantidade: int,
        quantidade_reservada: int,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Grava o stock que o armazém externo WMSO tem de um artigo numa
        localização de um armazém: cria o registo ou substitui as quantidades
        existentes (`POST /wmso/stocks`). Exige o módulo WMSO.
        Não mexe no stock do Officegest: alimenta a comparação de
        `verificar_diferencas_stock_wmso`. Simula por omissão: sem
        `confirm=True` só mostra o pedido. Os valores anteriores não ficam
        guardados.

        Args:
            id_artigo: código do artigo (ex. "REF-001"), de `listar_artigos_wmso`.
            armazem_id: código do armazém (ex. 1), de `listar_armazens`.
            localizacao: código da localização no WMS (ex. "A-01-02").
            quantidade: quantidade em stock no WMS, inteira (ex. 25).
            quantidade_reservada: quantidade reservada no WMS, inteira (ex. 0).
            confirm: False (omissão) simula; True grava.

        Returns:
            Simulação ({"simulacao", "aviso", "pedido"}) ou "atualizado" (bool)
            e "mensagem" da API.

        Erros:
            422 se faltar algum campo ou as quantidades não forem inteiras.
        """
        corpo: dict[str, Any] = {
            "article": id_artigo,
            "warehouse": str(armazem_id),
            "location": localizacao,
            "wms_qty": quantidade,
            "wms_qty_reserved": quantidade_reservada,
        }
        if not confirm:
            return simular_escrita(
                f"gravar o stock WMSO do artigo '{id_artigo}' no armazém {armazem_id}, "
                f"localização '{localizacao}' (quantidade {quantidade}, reservada "
                f"{quantidade_reservada})",
                "POST", "/wmso/stocks", corpo,
            )
        response = await client.post("/wmso/stocks", json=corpo)
        resposta: dict[str, Any] = response if isinstance(response, dict) else {}
        interior = resposta.get("data")
        dados: dict[str, Any] = interior if isinstance(interior, dict) else resposta
        return {
            "atualizado": bool(dados.get("success", True)),
            "mensagem": dados.get("message"),
        }
