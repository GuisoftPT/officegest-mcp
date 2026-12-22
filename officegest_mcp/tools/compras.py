"""Tools MCP para as compras (`purchases`): documentos de compra, rascunhos,
linhas pendentes e tabelas de apoio. As escritas simulam por omissão.
"""

from __future__ import annotations

import asyncio
import time
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ..errors import OfficegestNotFoundError
from . import _agregados as agregados
from ._shared import (
    aviso_linhas_criadas,
    distinguir_linhas_repetidas,
    linhas_simplificadas,
    acrescentar_dias_atraso,
    mesclar_extra,
    nao_encontrado,
    normalizar_series_lote,
    obter_rota_recente,
    obter_rota_recente_completa,
    ordenacao_por_vencimento,
    simular_escrita,
    validar_data_iso,
)

# Intervalo entre consultas ao resultado do OCR; o número de consultas é
# aguardar_segundos / 5, independentemente deste valor (os testes põem 0).
INTERVALO_OCR_SEGUNDOS = 5.0
# Espera máxima de `ler_fatura_fornecedor`: muitos clientes MCP desistem de
# uma chamada aos 60 s, e o POST e cada GET também contam.
LIMITE_ESPERA_OCR_SEGUNDOS = 40


def _numero_linha(valor: Any, campo: str, indice: int) -> Decimal:
    """Quantidade ou preço de uma linha como `Decimal`; aceita "2,5" e
    "2.5" além de números. Recusa o resto com uma mensagem clara."""
    recebido = valor
    if isinstance(valor, bool):
        valor = None
    elif isinstance(valor, str):
        texto = valor.strip().replace(" ", "")
        # "1.234,5" ou "1,234.5" são ambíguos: recusados.
        valor = None if "," in texto and "." in texto else texto.replace(",", ".")
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, ValueError):
        numero = Decimal("NaN")
    if not numero.is_finite():
        raise ValueError(
            f"Linha {indice}: '{campo}' tem de ser um número (ex. 2.5), não {recebido!r}."
        )
    return numero


# Nomes de campo de linha do manual atual que `POST /purchases/documents` ainda
# não conhece (ignora-os sem erro): a tool converte-os nos que a API usa.
_NOMES_LINHA_COMPRA = {
    "article_id": "idarticle",
    "selling_price": "sellingprice",
    "vat_id": "vatid",
    "vat_exemption_code": "re",
}


# Campos de cabeçalho que `POST /purchases/documents/{tipo}` e `POST
# /purchases/drafts/{tipo}` guardam; os restantes perdem-se sem erro, por isso
# a tool recusa-os em vez de dizer que os gravou.
_EXTRA_DOCUMENTO_COMPRA = frozenset({
    "date", "discount", "discount2", "paymentmethod", "currency", "observations",
    "campaigncode", "businessopportunity", "teccom_status", "relation",
    "address_invoice_id", "address_delivery_id", "address_ent_id",
})
_EXTRA_RASCUNHO_COMPRA = frozenset({
    "serie", "date", "discount", "discount2", "paymentmethod", "currency",
    "deliverymode", "observations", "vehicle",
})
# Nomes que o agente pode tentar e que a API ainda não conhece nestas rotas.
_SUGESTOES_EXTRA_COMPRA = {
    "payment_method": "paymentmethod",
    "number_on_supplier": "numero_documento_fornecedor",
    "numberonsupplier": "numero_documento_fornecedor",
    "supplier_id": "id_fornecedor",
}


def _recusar_extra_ignorado(
    extra: dict[str, Any] | None, aceites: frozenset[str], onde: str
) -> None:
    """Recusa chaves de `extra` que a API descartaria em silêncio."""
    ignoradas = sorted(set(extra or {}) - aceites)
    if not ignoradas:
        return
    dicas = [
        f"'{chave}' → {_SUGESTOES_EXTRA_COMPRA[chave]}"
        for chave in ignoradas if chave in _SUGESTOES_EXTRA_COMPRA
    ]
    mensagem = (
        f"extra tem {ignoradas}, que a API não guarda {onde} (perdia-se sem erro). "
        f"Campos aceites: {sorted(aceites)}."
    )
    if "serie" in ignoradas and "serie" not in aceites:
        mensagem += (
            " A série de um documento de compra não se escolhe pela API: fica a "
            "série por omissão do tipo."
        )
    if dicas:
        mensagem += " Usa: " + "; ".join(dicas) + "."
    raise ValueError(mensagem)


# Tipos em que o documento final simplificado dispensa o número do fornecedor.
_TIPOS_SEM_NUMERO_FORNECEDOR = frozenset({"EF", "NVF", "AFT", "QBR"})
_SEM_COMPRA_SIMPLIFICADA = (
    "A criação simplificada de compras ainda não está disponível na versão da API desta "
    "empresa. Usa criar_rascunho_compra ou criar_documento_compra."
)


def _como_numero(valor: Decimal) -> int | float:
    return int(valor) if valor == valor.to_integral_value() else float(valor)


def _preparar_linhas(linhas: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Converte `quantity`/`sellingprice` em números e mantém as linhas
    repetidas (`distinguir_linhas_repetidas`). Devolve as linhas e o aviso
    para a resposta."""
    convertidas: list[dict[str, Any]] = []
    linhas = normalizar_series_lote(linhas, "serialnumbers", "lote")
    for indice, original in enumerate(linhas, start=1):
        linha = dict(original)
        for novo, atual in _NOMES_LINHA_COMPRA.items():
            if novo in linha:
                valor = linha.pop(novo)
                if atual in linha and linha[atual] != valor:
                    raise ValueError(
                        f"Linha {indice}: '{novo}' e '{atual}' têm valores diferentes; indica só '{atual}'."
                    )
                linha[atual] = valor
        if linha.get("re") is not None:
            linha["re"] = str(linha["re"]).strip()
        for campo in ("quantity", "sellingprice"):
            if linha.get(campo) is not None:
                linha[campo] = _como_numero(_numero_linha(linha[campo], campo, indice))
        convertidas.append(linha)
    return distinguir_linhas_repetidas(convertidas)


def _total_sem_iva(linhas: list[dict[str, Any]]) -> float:
    total = sum(
        (
            Decimal(str(linha.get("quantity") or 0)) * Decimal(str(linha.get("sellingprice") or 0))
            for linha in linhas
        ),
        Decimal(0),
    )
    return float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_tipos_documento_compra() -> dict[str, Any]:
        """Lista os tipos de documento de compra aceites e os seus códigos
        (`POST /purchases/drafts` com corpo vazio; só devolve a lista).
        Usa o campo "type" no parâmetro `tipo` de `criar_documento_compra`,
        `criar_rascunho_compra` e `listar_linhas_pendentes_compra`. Não
        uses os códigos de `listar_configuracao_tipos_documento`, que são
        diferentes (aqui usa-se a abreviatura curta, ex. "FAF").

        Returns:
            {"tipos": [{"type" (código a usar, ex. "FAF"),
            "description", "payment_document"}]}.
        """
        response = await client.post("/purchases/drafts", json={})
        return {"tipos": response.get("data", [])}

    @mcp.tool()
    async def criar_documento_compra(
        id_fornecedor: int,
        tipo: str,
        numero_documento_fornecedor: str,
        linhas: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria um documento de compra definitivo — fatura de fornecedor,
        nota de crédito, etc. (`POST /purchases/documents/{tipo}`). Para um
        não definitivo, usa `criar_rascunho_compra`.

        Não se anula nem apaga: por omissão (`confirm=False`) só simula;
        mostra a simulação ao utilizador e repete com `confirm=True`. Um
        `numero_documento_fornecedor` já usado para o fornecedor dá `409`.
        Confirma o criado com `relatorio_documentos_compra`.

        Artigos com números de série ou lotes (`use_serial_numbers`/`use_lots`
        em `obter_artigo`): cada linha leva `serialnumbers`, um por unidade
        (quantidade 2 → ["SN1", "SN2"]), e/ou `lote`, já existente
        (`listar_lotes_artigo`/`criar_lote_artigo`); sem eles a API recusa o
        documento.

        Linhas repetidas mantêm-se (seguem com desconto 0). Num documento que
        segue outro (ex. "FAF" de uma "GRF"), cada linha leva `number_ori`,
        `type_ori` e `line_ori` (de `listar_linhas_pendentes_compra`); sem
        eles, o stock entra duas vezes.

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores` ou `criar_fornecedor`).
            tipo: código do tipo de documento de compra (ver
                `listar_tipos_documento_compra`), ex. "FAF" fatura de
                fornecedor, "CD" fatura/recibo, "NCF" nota de crédito.
            numero_documento_fornecedor: número do documento tal como
                emitido pelo fornecedor. Obrigatório.
            linhas: lista de linhas com `idarticle` (referência), `quantity`
                e `sellingprice` (preço unitário SEM IVA), ex.
                `[{"idarticle": "REF-001", "quantity": 2, "sellingprice": 10.5}]`;
                números ou texto com vírgula ("2,5"). Opcionais: `discount` e
                `discount2` (%), `vatid` (taxa de IVA; omitida = a do artigo),
                `re` (motivo de isenção, de `listar_tabela_apoio`),
                `serialnumbers`, `lote`, `number_ori`/`type_ori`/`line_ori`
                (ver acima).
            extra: campos do cabeçalho: "date" (do fornecedor,
                "AAAA-MM-DD"; sem ela fica a de hoje, e noutro formato o
                documento não aparece em `relatorio_documentos_compra`),
                "discount", "discount2", "paymentmethod", "currency",
                "observations", "relation", "address_invoice_id",
                "address_delivery_id", "address_ent_id", "campaigncode",
                "businessopportunity", "teccom_status". A série não se
                escolhe (fica a do tipo); outros campos são recusados.
            confirm: `False` (omissão) só simula; `True` cria o documento.

        Returns:
            Simulação: "simulacao", "aviso", "pedido",
            "total_estimado_sem_iva". Com `confirm=True`: "numero_documento",
            "documento" (totais), "linhas" ("linenumber" de cada uma) e
            "aviso_linhas" se faltarem linhas. Nos dois, "linhas_repetidas".

        Erros:
            422 se faltar um campo em `linhas` (ERROR_SERIALNUMBER/ERROR_LOTE:
            séries ou lote) ou o `tipo` não for criável. ValueError se uma
            quantidade ou preço não for número, as séries não baterem com a
            quantidade ou `extra` tiver campos que a API não guarda.
        """
        _recusar_extra_ignorado(extra, _EXTRA_DOCUMENTO_COMPRA, "num documento de compra")
        linhas_envio, repetidas = _preparar_linhas(linhas)
        dados: dict[str, Any] = {
            "idcustomer": id_fornecedor,
            "numberonsupplier": numero_documento_fornecedor,
            "lines": linhas_envio,
        }
        mesclar_extra(dados, extra)

        if not confirm:
            return simular_escrita(
                f"criar o documento de compra {tipo} '{numero_documento_fornecedor}' "
                f"do fornecedor {id_fornecedor}",
                "POST", f"/purchases/documents/{tipo}", dados,
                total_estimado_sem_iva=_total_sem_iva(linhas_envio),
                **repetidas,
            )

        response = await client.post(f"/purchases/documents/{tipo}", json=dados)
        data = response.get("data", {})
        return {
            "numero_documento": data.get("document_number"),
            "documento": data.get("document"),
            "linhas": data.get("lines"),
            **repetidas,
            **aviso_linhas_criadas(len(linhas_envio), data.get("lines")),
        }

    @mcp.tool()
    async def criar_rascunho_compra(
        id_fornecedor: int,
        tipo: str,
        numero_documento_fornecedor: str,
        linhas: list[dict[str, Any]],
        extra: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria um rascunho (não definitivo) de documento de compra (`POST
        /purchases/drafts/{tipo}`). Para um documento definitivo, usa
        `criar_documento_compra`. O rascunho recebe automaticamente o
        nome e a morada do fornecedor.

        A API não permite consultar, alterar nem apagar rascunhos de compra,
        por isso por omissão (`confirm=False`) só simula: mostra o pedido e o
        total estimado sem IVA; mostra-o ao utilizador e só depois repete com
        `confirm=True`.

        As linhas repetidas mantêm-se, como em `criar_documento_compra`.

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            tipo: código do tipo de documento de compra (ver
                `listar_tipos_documento_compra`).
            numero_documento_fornecedor: número do documento tal como
                emitido pelo fornecedor. Obrigatório.
            linhas: lista de linhas, cada uma com `idarticle`, `quantity`
                e `sellingprice` (preço unitário sem IVA). Opcionais:
                `discount` a `discount5` (%), `vatid`, `re`, `lote`,
                `extradescription`, `number_ori`/`type_ori`/`line_ori`. Os
                números de série não ficam no rascunho.
            extra: campos opcionais do cabeçalho; a API só aceita "serie",
                "date" ("AAAA-MM-DD"), "discount", "discount2",
                "paymentmethod", "currency", "deliverymode", "observations"
                e "vehicle"; outros campos são recusados.
            confirm: `False` (omissão) só simula; `True` cria o rascunho.

        Returns:
            Simulação: "simulacao", "aviso", "pedido",
            "total_estimado_sem_iva" e "linhas_repetidas" (se houve). Com
            `confirm=True`: {"numero_rascunho", "rascunho" (cabeçalho, já com
            nome e morada do fornecedor), "linhas"}, mais "linhas_repetidas"
            e "aviso_linhas" como em `criar_documento_compra`.

        Erros:
            422 se faltar um campo obrigatório, ou se `tipo` não for
            válido. ValueError se uma quantidade ou um preço não for um
            número, ou se `extra` tiver campos que a API não guarda.
        """
        _recusar_extra_ignorado(extra, _EXTRA_RASCUNHO_COMPRA, "num rascunho de compra")
        linhas_envio, repetidas = _preparar_linhas(linhas)
        # Nos rascunhos o número do fornecedor chama-se "number_on_supplier"
        # (nos documentos é "numberonsupplier"); outro nome perde-se sem erro.
        dados: dict[str, Any] = {
            "idsupplier": id_fornecedor,
            "number_on_supplier": numero_documento_fornecedor,
            "lines": linhas_envio,
        }
        mesclar_extra(dados, extra)

        if not confirm:
            return simular_escrita(
                f"criar o rascunho de compra {tipo} '{numero_documento_fornecedor}' "
                f"do fornecedor {id_fornecedor}",
                "POST", f"/purchases/drafts/{tipo}", dados,
                total_estimado_sem_iva=_total_sem_iva(linhas_envio),
                **repetidas,
            )

        response = await client.post(f"/purchases/drafts/{tipo}", json=dados)
        data = response.get("data", {})
        return {
            "numero_rascunho": data.get("draft_number"),
            "rascunho": data.get("draft"),
            "linhas": data.get("lines"),
            **repetidas,
            **aviso_linhas_criadas(len(linhas_envio), data.get("lines")),
        }

    @mcp.tool()
    async def listar_tipos_documento_compra_simplificado() -> dict[str, Any]:
        """Lista os tipos de documento que o utilizador pode criar com
        `criar_documento_compra_simplificado` (`GET
        /purchases/drafts-lite/allowed-types`): depende da configuração da
        empresa e das permissões dele. Para os tipos da criação normal usa
        `listar_tipos_documento_compra`.

        Returns:
            "tipos": lista de {"document_type" (o `tipo` a usar, ex. "FAF"),
            "description"}.

        Erros:
            404 se a versão da API da empresa ainda não tiver esta criação.
        """
        try:
            response = await client.get("/purchases/drafts-lite/allowed-types")
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(exc, _SEM_COMPRA_SIMPLIFICADA) from exc
        return {"tipos": response.get("data") or []}

    @mcp.tool()
    async def criar_documento_compra_simplificado(
        id_fornecedor: int,
        tipo: str,
        linhas: list[dict[str, Any]],
        numero_documento_fornecedor: str | None = None,
        modo: Literal["rascunho", "documento"] = "rascunho",
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria um rascunho ou um documento de compra final só com os campos
        mínimos (`POST /purchases/drafts-lite`): fornecedor, artigos, quantidades
        e, se quiseres, preços; ex. uma encomenda rápida a um fornecedor. Sem
        preço numa linha, a API usa o da tabela do fornecedor, com os descontos
        dele, ou o preço de custo do artigo. Para descontos, IVA, data, séries ou
        lotes usa `criar_documento_compra` ou `criar_rascunho_compra`.

        Nem os rascunhos nem os documentos de compra se apagam pela API: por
        omissão (`confirm=False`) só simula; mostra a simulação ao utilizador e
        repete com `confirm=True`.

        Args:
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            tipo: "document_type" de
                `listar_tipos_documento_compra_simplificado` (ex. "EF"
                encomenda, "FAF" fatura de fornecedor).
            linhas: lista de {"article_id" (referência do artigo), "quantity"
                (> 0; omissão 1)} e, opcional, "selling_price" (preço unitário
                sem IVA, 0 ou mais); ex. [{"article_id": "REF-001", "quantity":
                2}]. Outros campos são recusados.
            numero_documento_fornecedor: número do documento tal como emitido
                pelo fornecedor. Opcional num rascunho; obrigatório no modo
                "documento", exceto nos tipos "EF", "NVF", "AFT" e "QBR".
            modo: "rascunho" (omissão) ou "documento" (final).
            confirm: `False` (omissão) só simula; `True` cria a sério.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`:
            "documento" ("type" diz se ficou rascunho ou documento,
            "document_type" e "number"). Nos dois, "linhas_repetidas" se linhas
            iguais foram juntas.

        Erros:
            409 se o número já foi usado para o fornecedor (modo "documento");
            422 se o tipo não for permitido ("ERROR_TIPOOP") ou o fornecedor ou
            um artigo não existirem; 404 se a versão da API da empresa ainda não
            tiver esta criação. ValueError se faltar o número do fornecedor ou
            uma linha for inválida.
        """
        numero = (numero_documento_fornecedor or "").strip()
        if modo == "documento" and not numero and tipo.strip().upper() not in _TIPOS_SEM_NUMERO_FORNECEDOR:
            raise ValueError(
                f"Um documento de compra final '{tipo}' precisa de numero_documento_fornecedor "
                "(o número tal como emitido pelo fornecedor)."
            )
        linhas_envio, repetidas = linhas_simplificadas(linhas)
        cabecalho: dict[str, Any] = {"supplier_id": id_fornecedor}
        if numero:
            cabecalho["number_on_supplier"] = numero
        dados: dict[str, Any] = {
            "document_type": tipo,
            "type": "document" if modo == "documento" else "draft",
            "document": cabecalho,
            "lines": linhas_envio,
        }
        if not confirm:
            o_que = "o documento de compra final" if modo == "documento" else "o rascunho de compra"
            return simular_escrita(
                f"criar {o_que} simplificado {tipo} do fornecedor {id_fornecedor}",
                "POST", "/purchases/drafts-lite", dados, **repetidas,
            )
        try:
            response = await client.post("/purchases/drafts-lite", json=dados)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(exc, _SEM_COMPRA_SIMPLIFICADA) from exc
        return {"documento": (response or {}).get("data"), **repetidas}

    @mcp.tool()
    async def listar_linhas_pendentes_compra(
        tipo: str,
        id_fornecedor: int,
        id_armazem: int,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        codigo_barras: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Linhas de documentos de compra já criados, de um fornecedor,
        armazém e tipo, com quantidade ainda por entregar/processar
        (`quantity_to_deliver` > 0) (`POST
        /purchases/documents/{tipo}/pending-lines`). Apesar do `POST`, é
        só consulta: não cria nem altera nada. Para os cabeçalhos dos
        documentos de compra, usa `relatorio_documentos_compra`.

        Útil antes de um documento de seguimento (ex. fatura de uma guia
        de remessa, ou nota de crédito do fornecedor): "number"/"type"/
        "line" identificam o documento/linha original e vão em
        `number_ori`/`type_ori`/`line_ori` nas linhas de
        `criar_documento_compra`.

        Args:
            tipo: código do tipo de documento de compra (ver
                `listar_tipos_documento_compra`); só devolve linhas desse
                tipo.
            id_fornecedor: ID interno do fornecedor (ver
                `procurar_fornecedores`).
            id_armazem: ID do armazém (ver `listar_armazens`).
            data_inicio: só documentos desde esta data, "AAAA-MM-DD".
            data_fim: só documentos até esta data, "AAAA-MM-DD".
            codigo_barras: só linhas do artigo com este código de barras.
            limit: linhas por página; omitido, a lista completa.
            page: número da página, a partir de 1 (com `limit`).

        Returns:
            {"linhas_pendentes": [{"number" (número do documento
            original), "type", "documentnumber", "line" (número da linha
            original), "document_date", "article_code", "description",
            "quantity_to_deliver", "quantity", "sellingprice" (sem IVA),
            "vatid", "discount"}]}. Sem `limit`, vem a lista completa.

        Erros:
            422 se o fornecedor ou o armazém não existirem.
        """
        corpo: dict[str, Any] = {"idcustomer": str(id_fornecedor), "warehouse": str(id_armazem)}
        if data_inicio is not None:
            validar_data_iso(data_inicio, "data_inicio")
            corpo["start_date"] = data_inicio
        if data_fim is not None:
            validar_data_iso(data_fim, "data_fim")
            corpo["end_date"] = data_fim
        if codigo_barras is not None:
            corpo["article_barcode"] = codigo_barras
        if limit is not None:
            corpo["page_size"] = limit
            corpo["page_number"] = page or 1
        response = await client.post(f"/purchases/documents/{tipo}/pending-lines", json=corpo)
        return {"linhas_pendentes": response.get("data", [])}

    @mcp.tool()
    async def concluir_linhas_encomenda_fornecedor(
        numero: int,
        linhas: list[int],
        tipo: str = "EF",
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Dá linhas de uma encomenda a fornecedor como totalmente entregues,
        como a caixa de fechar linha na grelha do documento (`POST
        /purchases/documents/{tipo}/{numero}/close-lines`). Não aceita
        quantidades parciais e não há forma de reabrir uma linha pela API: por
        omissão (`confirm=False`) só simula; mostra-o ao utilizador e só depois
        repete com `confirm=True`. Para ver as linhas por entregar, usa
        `listar_linhas_pendentes_compra(tipo="EF", ...)`.

        Args:
            numero: número interno da encomenda (campo "number" de
                `listar_linhas_pendentes_compra`, ex. 999900018), não o legível
                ("EF 9999/18"). Para encontrar a encomenda, usa
                `listar_linhas_pendentes_compra(tipo="EF", ...)` com o
                fornecedor e o armazém.
            linhas: números das linhas a fechar (campo "line" de
                `listar_linhas_pendentes_compra`), inteiros a partir de 1.
            tipo: tipo do documento; só as encomendas a fornecedor ("EF")
                aceitam fechar linhas.
            confirm: `False` (omissão) só simula; `True` fecha as linhas.

        Returns:
            Simulação: "simulacao", "aviso", "pedido". Com `confirm=True`:
            "fechadas" (números das linhas fechadas), "recusadas" ([{"line",
            "reason"}], ex. "not_found") e "documento_fechado" (`True` quando
            todas as linhas da encomenda ficaram entregues).

        Erros:
            404 se a encomenda não existir. 422 se o tipo não permitir fechar
            linhas ou se um número de linha não for positivo.
        """
        if not linhas:
            raise ValueError("Indica pelo menos uma linha a fechar.")
        if any(not isinstance(n, int) or n < 1 for n in linhas):
            raise ValueError("Os números de linha são inteiros a partir de 1.")
        endpoint = f"/purchases/documents/{tipo}/{numero}/close-lines"
        dados = {"lines": linhas}
        if not confirm:
            return simular_escrita(
                f"dar como entregues as linhas {linhas} da encomenda {tipo} {numero}",
                "POST", endpoint, dados,
            )
        try:
            response = await client.post(endpoint, json=dados)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"Não existe nenhuma encomenda {tipo} com o número {numero}."
            ) from exc
        data = response.get("data", {})
        return {
            "fechadas": data.get("closed", []),
            "recusadas": data.get("rejected", []),
            "documento_fechado": data.get("document_closed"),
        }

    def _filtros_lista_compras(
        data_inicio: str | None,
        data_fim: str | None,
        tipos_documento: list[str] | None,
        id_fornecedor: int | None,
        incluir_anulados: bool,
        limit: int | None,
        page: int | None,
    ) -> dict[str, Any]:
        # Filtros comuns às listas de documentos e de linhas de compra. Os
        # filtros só se aplicam no formato filter[campo]; as datas, a
        # paginação e o resto vão como parâmetros simples.
        params: dict[str, Any] = {}
        if data_inicio is not None:
            validar_data_iso(data_inicio, "data_inicio")
            params["filter[start_date]"] = data_inicio
        if data_fim is not None:
            validar_data_iso(data_fim, "data_fim")
            params["filter[end_date]"] = data_fim
        if tipos_documento:
            params["filter[document_types][]"] = tipos_documento
        if id_fornecedor is not None:
            params["filter[supplier_id]"] = id_fornecedor
        if not incluir_anulados:
            params["filter[canceled]"] = "F"
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        return params

    def _filtros_extra_compras(
        params: dict[str, Any],
        serie: int | None = None,
        id_colaborador: int | None = None,
        matricula: str | None = None,
        nif: str | None = None,
        referencia: str | None = None,
    ) -> dict[str, Any]:
        # Filtros confirmados na API, todos no formato filter[campo].
        for chave, valor in (
            ("serie", serie),
            ("employee_code", id_colaborador),
            ("plate", matricula),
            ("supplier_tax_id", nif),
            ("document_number", referencia),
        ):
            if valor is not None:
                params[f"filter[{chave}]"] = valor
        return params

    async def _lista_paginada(endpoint: str, params: dict[str, Any]) -> tuple[list[Any], dict[str, Any]]:
        try:
            response = await client.get(endpoint, params=params)
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc,
                "Este relatório ainda não está disponível na versão da API desta empresa.",
            ) from exc
        if not isinstance(response, dict):
            return list(response or []), {}
        meta = response.get("meta")
        return response.get("data", []), meta if isinstance(meta, dict) else {}

    @mcp.tool()
    async def relatorio_documentos_compra(
        data_inicio: str | None = None,
        data_fim: str | None = None,
        tipos_documento: list[str] | None = None,
        id_fornecedor: int | None = None,
        nif: str | None = None,
        referencia: str | None = None,
        serie: int | None = None,
        id_colaborador: int | None = None,
        matricula: str | None = None,
        incluir_anulados: bool = False,
        ordenar_por: Literal["date", "document_number", "supplier_id", "serie"] | None = None,
        descendente: bool = False,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Lista os documentos de compra de um período, paginada (`GET
        /purchases/reports/documents`): a forma de consultar documentos de
        compra já criados, para o controlo mensal ou a comparação com as
        faturas comunicadas à AT. Para totais por fornecedor ou tipo, usa
        `relatorio_documentos_compra_por_grupo`; para as linhas de artigo,
        `relatorio_artigos_por_documento_compra`.

        Sem datas, só o mês corrente até hoje. Inclui todos os tipos
        registados em compras (também recibos, OS, orçamentos): indica os
        tipos em `tipos_documento`. Para encomendas a fornecedor por
        entregar, usa `listar_linhas_pendentes_compra(tipo="EF", ...)`.

        Para saber se um documento do fornecedor já foi lançado, filtra pelo
        fornecedor e pelo período e procura o número em
        "supplier_reference" (não há filtro direto por esse número).

        Args:
            data_inicio: data mínima do documento, "AAAA-MM-DD".
            data_fim: data máxima do documento, "AAAA-MM-DD".
            tipos_documento: códigos dos tipos a incluir (ex. ["FAF",
                "NCF"]; ver `listar_tipos_documento_compra`); omite para
                todos.
            id_fornecedor: só documentos deste fornecedor (ID interno).
            nif: só documentos com este NIF de fornecedor.
            referencia: só o documento com esta referência, tal como vem em
                "document_number" (ex. "FAF 2026/15").
            serie: só documentos desta série (campo "serie").
            id_colaborador: só documentos lançados por este colaborador
                (campo "employee_code").
            matricula: só documentos ligados a esta viatura.
            incluir_anulados: `True` inclui os documentos anulados (omissão:
                ficam de fora).
            ordenar_por: campo de ordenação: "date", "document_number",
                "supplier_id" ou "serie"; omitido, a ordem da API.
            descendente: `True` ordena do maior para o menor (com
                `ordenar_por`).
            limit: documentos por página (50 por omissão, até 250).
            page: número da página, a partir de 1.

        Returns:
            {"documentos": [{"number" (número interno), "document_type",
            "document_name", "document_number" (referência), "serie",
            "serie_designation", "supplier_reference" (número do documento
            do fornecedor), "date" (data do documento), "registration_date"
            (data de lançamento), "state", "supplier_id", "supplier_name",
            "supplier_tax_id", "employee_code", "employee_name", "total",
            "total_without_vat", "vat_value", "discount_value"}], "pagina",
            "por_pagina", "tem_mais" (há mais páginas: repete com `page` +
            1)}. Sem documentos no período, "documentos" vem vazio.

        Erros:
            `ValueError` se uma data não for "AAAA-MM-DD" válida.
        """
        params = _filtros_lista_compras(
            data_inicio, data_fim, tipos_documento, id_fornecedor, incluir_anulados, limit, page
        )
        _filtros_extra_compras(params, serie, id_colaborador, matricula, nif, referencia)
        if ordenar_por is not None:
            params["order"] = ordenar_por
            params["sorder"] = "DESC" if descendente else "ASC"
        documentos, meta = await _lista_paginada("/purchases/reports/documents", params)
        return {
            "documentos": documentos,
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def relatorio_artigos_por_documento_compra(
        data_inicio: str | None = None,
        data_fim: str | None = None,
        tipos_documento: list[str] | None = None,
        id_fornecedor: int | None = None,
        artigos: list[str] | None = None,
        nif: str | None = None,
        referencia: str | None = None,
        serie: int | None = None,
        id_colaborador: int | None = None,
        matricula: str | None = None,
        incluir_anulados: bool = False,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Linhas de artigo dos documentos de compra de um período — artigo,
        quantidade, preço unitário, totais e família, uma entrada por linha
        de documento, paginada (`GET /purchases/reports/articles-by-document`).
        Para os cabeçalhos dos documentos, usa `relatorio_documentos_compra`;
        para totais por família, artigo ou fornecedor,
        `relatorio_artigos_compra_por_grupo`.

        Sem datas, devolve só o mês corrente até hoje. Inclui também
        movimentos de stock (`document_type: "MA"`, "Movimentos"): para só
        compras, indica os tipos em `tipos_documento`.

        Args:
            data_inicio: data mínima do documento, "AAAA-MM-DD".
            data_fim: data máxima do documento, "AAAA-MM-DD".
            tipos_documento: códigos dos tipos a incluir (ex. ["FAF"]);
                omite para todos.
            id_fornecedor: só linhas de documentos deste fornecedor (ID
                interno).
            artigos: só linhas destes artigos (referências).
            nif: só linhas de documentos com este NIF de fornecedor.
            referencia: só as linhas do documento com esta referência (ex.
                "FAF 2026/15"; campo "document_number").
            serie: só linhas de documentos desta série.
            id_colaborador: só linhas de documentos lançados por este
                colaborador (código do colaborador).
            matricula: só linhas de documentos ligados a esta viatura.
            incluir_anulados: `True` inclui as linhas de documentos anulados
                (omissão: ficam de fora).
            limit: linhas por página (50 por omissão, até 250).
            page: número da página, a partir de 1.

        Returns:
            {"linhas": [{"document_type", "document_name", "document_number",
            "number", "serie", "date", "supplier_id", "supplier_name",
            "supplier_tax_id", "supplier_reference", "state",
            "line_number", "article_id", "description", "quantity",
            "unit_price", "discount", "total_without_vat", "vat_value",
            "total", "article_type", "family"/"family_description",
            "employee_name", "store"}], "pagina", "por_pagina", "tem_mais"
            (há mais páginas: repete com `page` + 1)}.

        Erros:
            `ValueError` se uma data não for "AAAA-MM-DD" válida.
        """
        params = _filtros_lista_compras(
            data_inicio, data_fim, tipos_documento, id_fornecedor, incluir_anulados, limit, page
        )
        if artigos:
            params["filter[articles][]"] = artigos
        _filtros_extra_compras(params, serie, id_colaborador, matricula, nif, referencia)
        linhas, meta = await _lista_paginada("/purchases/reports/articles-by-document", params)
        return {
            "linhas": linhas,
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    def _filtros_relatorio_compras(
        data_inicio: str | None,
        data_fim: str | None,
        id_fornecedor: int | None,
        so_conta_corrente: bool | None,
        limit: int | None,
    ) -> dict[str, Any]:
        # Nestes relatórios a API só aplica os filtros no formato
        # filter[campo]; supplier_id ou canceled soltos são ignorados.
        params: dict[str, Any] = {}
        if data_inicio is not None:
            validar_data_iso(data_inicio, "data_inicio")
            params["start_date"] = data_inicio
        if data_fim is not None:
            validar_data_iso(data_fim, "data_fim")
            params["end_date"] = data_fim
        if id_fornecedor is not None:
            params["filter[supplier_id]"] = id_fornecedor
        if so_conta_corrente is not None:
            params["filter[updated_current_account]"] = "T" if so_conta_corrente else "F"
        if limit is not None:
            params["limit"] = limit
        return params

    @mcp.tool()
    async def relatorio_artigos_compra_por_grupo(
        agrupar_por: Literal[
            "store", "serie", "state", "family", "supplier", "brand",
            "opportunity", "activity_sector", "article", "cost_center",
        ],
        data_inicio: str | None = None,
        data_fim: str | None = None,
        id_fornecedor: int | None = None,
        tipos_documento: list[str] | None = None,
        familias: list[str] | None = None,
        artigos: list[str] | None = None,
        marca: str | None = None,
        tipo_artigo: Literal["servicos", "produtos"] | None = None,
        nif: str | None = None,
        serie: int | None = None,
        id_colaborador: int | None = None,
        so_conta_corrente: bool | None = True,
        incluir_anulados: bool = False,
        ordenar_por: Literal["total", "quantidade"] = "total",
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Quantidade, valor sem IVA, IVA e total das compras de um período por
        grupo: loja, série, estado, família, fornecedor, marca, oportunidade,
        setor de atividade, artigo ou centro de custo (`GET
        /purchases/reports/articles-by-document/groups`), do maior para o
        menor, com os totais de todos os grupos em "totais". Serve para
        "quanto comprámos da marca X ao fornecedor Y este ano" ou "a que
        fornecedores comprámos mais este mês" sem somar linhas. Para as
        linhas uma a uma, usa `relatorio_artigos_por_documento_compra`; para
        totais por documento, `relatorio_documentos_compra_por_grupo`.

        Por omissão só compras que atualizam conta corrente (faturas e
        notas de crédito de fornecedor), sem anulados. "periodo" diz as
        datas aplicadas. A quantidade soma unidades diferentes.

        Args:
            agrupar_por: critério do agrupamento: "store" (loja), "serie",
                "state" (estado do documento), "family", "supplier", "brand",
                "opportunity" (oportunidade de negócio), "activity_sector",
                "article" ou "cost_center".
            data_inicio: data mínima do documento, "AAAA-MM-DD"; sem datas, o
                mês corrente até hoje.
            data_fim: data máxima do documento, "AAAA-MM-DD".
            id_fornecedor: só documentos deste fornecedor (ID interno).
            tipos_documento: só estes tipos de documento de compra (ex.
                ["FAF"]; ver `listar_tipos_documento_compra`).
            familias: só artigos destas famílias, pelo código ou pelo nome.
            artigos: só estes artigos (códigos).
            marca: só artigos desta marca de artigo, pelo nome ou pelo ID.
            tipo_artigo: "servicos" só artigos do tipo serviço; "produtos"
                só artigos normais.
            nif: só documentos com este NIF de fornecedor.
            serie: só documentos desta série.
            id_colaborador: só documentos lançados por este colaborador.
            so_conta_corrente: `True` (omissão) só documentos que atualizam
                conta corrente; `False` só os que não atualizam (guias,
                movimentos de stock); `None` todos.
            incluir_anulados: `True` conta também os documentos anulados.
            ordenar_por: "total" (sem IVA, omissão) ou "quantidade", do maior
                para o menor.
            limit: grupos por página (50 por omissão, até 250).
            page: número da página, a partir de 1.

        Returns:
            {"grupos": [{"name" (código e nome do grupo, ex. "10 - Fornecedor
            X"; " - " ou null para linhas sem valor nesse campo), "tax_id"
            (NIF, só ao agrupar por fornecedor), "quantity",
            "total_without_vat", "vat_value", "total"}], "totais" (soma de
            todos os grupos), "periodo": {"inicio", "fim"} (null = sem
            limite), "total_grupos", "pagina", "tem_mais", "truncado" (=
            "tem_mais")}.
        """
        if limit is not None and not 1 <= limit <= 250:
            raise ValueError("limit tem de estar entre 1 e 250.")
        params = _filtros_relatorio_compras(data_inicio, data_fim, id_fornecedor, so_conta_corrente, None)
        params["group_by"] = agrupar_por
        _filtros_extra_compras(params, serie, id_colaborador, nif=nif)
        if not incluir_anulados:
            params["filter[canceled]"] = "F"
        if tipos_documento:
            params["filter[document_types][]"] = tipos_documento
        codigos_familias = await agregados.codigos_familias(client, familias)
        if codigos_familias:
            params["filter[families][]"] = codigos_familias
        codigos = await agregados.artigos_a_filtrar(client, artigos, marca, tipo_artigo)
        grupos = [] if codigos == [] else await agregados.juntar_grupos(
            lambda p: obter_rota_recente_completa(client, "/purchases/reports/articles-by-document/groups", p),
            params,
            codigos,
        )
        pagina, totais, tem_mais = agregados.ordenar_e_paginar(grupos, ordenar_por, limit, page)
        return {
            "grupos": pagina,
            "totais": totais,
            "periodo": agregados.periodo(data_inicio, data_fim),
            "total_grupos": len(grupos),
            "pagina": page or 1,
            "tem_mais": tem_mais,
            "truncado": tem_mais,
        }

    @mcp.tool()
    async def relatorio_documentos_compra_por_grupo(
        agrupar_por: Literal["supplier", "employee", "document", "series", "supplier_classification"],
        data_inicio: str | None = None,
        data_fim: str | None = None,
        id_fornecedor: int | None = None,
        nif: str | None = None,
        serie: int | None = None,
        id_colaborador: int | None = None,
        so_conta_corrente: bool | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Totais dos documentos de compra num período, agrupados por
        fornecedor, colaborador, tipo de documento, série ou classificação de
        fornecedor: valor sem IVA, IVA e total de cada grupo (`GET
        /purchases/reports/documents/groups`). É o resumo do relatório "Geral
        Documentos": serve para "quanto comprámos a cada fornecedor" ou
        "quanto foi lançado por tipo de documento". Os documentos anulados
        ficam sempre de fora. Para a lista de documentos, usa
        `relatorio_documentos_compra`; para totais por família ou artigo,
        `relatorio_artigos_compra_por_grupo`.

        Os recibos contam só no "total", não no valor sem IVA nem no IVA:
        para o valor comprado, soma "total_without_vat" e "vat_value", ou
        agrupa por "document" e ignora os recibos. Sem paginação: devolve
        todos os grupos.

        Args:
            agrupar_por: critério do agrupamento: "supplier", "employee"
                (colaborador que lançou), "document" (tipo de documento),
                "series" ou "supplier_classification".
            data_inicio: data mínima do documento, "AAAA-MM-DD"; sem datas, o
                mês corrente até hoje.
            data_fim: data máxima do documento, "AAAA-MM-DD".
            id_fornecedor: só documentos deste fornecedor (ID interno).
            nif: só documentos com este NIF de fornecedor.
            serie: só documentos desta série.
            id_colaborador: só documentos lançados por este colaborador.
            so_conta_corrente: `True` só documentos que atualizam conta
                corrente; `False` só os que não atualizam.
            limit: máximo de grupos; omitido, todos.

        Returns:
            {"grupos": [{"code" (código do fornecedor, colaborador, tipo de
            documento ou série), "name", "tax_id" (NIF, só ao agrupar por
            fornecedor), "total_without_vat", "vat_value", "total"}],
            "truncado" (bool)}.
        """
        params = _filtros_relatorio_compras(data_inicio, data_fim, id_fornecedor, so_conta_corrente, limit)
        params["group_by"] = agrupar_por
        _filtros_extra_compras(params, serie, id_colaborador, nif=nif)
        grupos = await obter_rota_recente(client, "/purchases/reports/documents/groups", params)
        return {"grupos": grupos, "truncado": limit is not None and len(grupos) >= limit}

    @mcp.tool()
    async def ler_fatura_fornecedor(
        id_anexo: int,
        aguardar_segundos: int = LIMITE_ESPERA_OCR_SEGUNDOS,
    ) -> dict[str, Any]:
        """Lê uma fatura de fornecedor em PDF com o OCR do Officegest (módulo
        DMS) e devolve os dados já cruzados com o ERP (`POST /dms/ocr` e `GET
        /dms/ocr/{id}`): fornecedor (e se já existe), número e datas da fatura,
        se já foi importada e as linhas (artigo, quantidade, preço, IVA). Não
        cria nada no ERP; para lançar a compra usa depois
        `criar_documento_compra`. Cada leitura gasta o serviço de OCR da
        empresa.

        O PDF tem de estar nos anexos: se o utilizador o enviou agora, carrega-o
        primeiro com `criar_anexo` e usa o "id" devolvido. A leitura demora
        normalmente 10 a 30 segundos; a tool espera até `aguardar_segundos` e,
        se ainda não terminou (ou a consulta falhou), devolve "pendente": true
        com o "ocr_id": continua com `obter_leitura_fatura_fornecedor(ocr_id)`,
        sem repetir esta tool (cada leitura é paga).

        Args:
            id_anexo: ID do anexo PDF ("id" de `listar_anexos` ou de `criar_anexo`).
            aguardar_segundos: quanto esperar pelo resultado (0 a 40; omissão 40).

        Returns:
            {"ocr_id", "status" ("completed", "processing" ou "failed"),
            "supplier" ({"id", "exists", "tax_id", "name", ...}), "document"
            ({"number", "issue_date", "due_date", "already_imported"}),
            "lines" ([{"article_id", "exists", "description", "quantity",
            "unit_price", "vat_rate", "vat_id", "discount", ...}]),
            "error_message" (só se falhou)}. Se a leitura ainda não estiver
            pronta: {"ocr_id", "status", "pendente": true, "aviso" (o que
            fazer a seguir), "erro_consulta" (só se a consulta falhou)}.

        Erros:
            422 se o anexo não for um PDF legível. 403 se a empresa não tiver o
            OCR de faturas. 503 se o serviço de OCR estiver indisponível.
        """
        aguardar = max(0, min(aguardar_segundos, LIMITE_ESPERA_OCR_SEGUNDOS))
        prazo = time.monotonic() + aguardar
        # Os erros do POST sobem normalmente: antes dele não há leitura a perder.
        response = await client.post("/dms/ocr", json={"attachment_id": id_anexo})
        dados = (response or {}).get("data", {})
        ocr_id = dados.get("ocr_id")
        if not ocr_id:
            return dados
        # Daqui em diante a leitura já foi paga: uma falha na consulta não pode
        # levar o agente a repetir o OCR, por isso devolve-se o "ocr_id".
        erro_consulta = None
        try:
            for _ in range(-(-aguardar // 5)):
                if dados.get("status") != "processing":
                    break
                if prazo - time.monotonic() < INTERVALO_OCR_SEGUNDOS:
                    break
                await asyncio.sleep(INTERVALO_OCR_SEGUNDOS)
                restante = prazo - time.monotonic()
                if restante <= 0:
                    break
                resposta = await asyncio.wait_for(
                    client.get(f"/dms/ocr/{ocr_id}"), timeout=restante
                )
                dados = (resposta or {}).get("data", {}) or {"ocr_id": ocr_id, "status": "processing"}
        except Exception as exc:  # qualquer falha na consulta: devolver o ocr_id
            erro_consulta = str(exc) or type(exc).__name__
        if erro_consulta is None and dados.get("status") != "processing":
            return dados
        return {
            **dados,
            "ocr_id": ocr_id,
            "status": dados.get("status") or "processing",
            "pendente": True,
            "aviso": (
                f"A leitura OCR ainda não terminou. Consulta o resultado com "
                f"obter_leitura_fatura_fornecedor(ocr_id=\"{ocr_id}\") daqui a uns "
                "segundos; não voltes a chamar ler_fatura_fornecedor, que repetiria "
                "(e voltaria a cobrar) a leitura."
            ),
            **({"erro_consulta": erro_consulta} if erro_consulta else {}),
        }

    @mcp.tool()
    async def obter_leitura_fatura_fornecedor(ocr_id: str) -> dict[str, Any]:
        """Resultado de uma leitura OCR de fatura de fornecedor já iniciada com
        `ler_fatura_fornecedor` (`GET /dms/ocr/{id}`). Usa quando essa tool
        devolveu "status": "processing".

        Args:
            ocr_id: "ocr_id" devolvido por `ler_fatura_fornecedor`.

        Returns:
            O mesmo formato de `ler_fatura_fornecedor`.

        Erros:
            404 se o "ocr_id" não for desta empresa ou já tiver expirado.
        """
        try:
            response = await client.get(f"/dms/ocr/{ocr_id}")
        except OfficegestNotFoundError as exc:
            raise nao_encontrado(
                exc, f"A leitura OCR '{ocr_id}' não existe ou já expirou."
            ) from exc
        return (response or {}).get("data", {})

    @mcp.tool()
    async def resumo_compras() -> dict[str, Any]:
        """Compras do mês corrente, do mês anterior, média mensal do ano e
        total do ano, numa só chamada (`GET
        /purchases/reports/purchases-summary`) — a tool para "quanto
        comprámos este mês/ano?". Quatro linhas: compras, mercadorias,
        serviços e contabilidade, cada uma com detalhe por série. Para
        evolução mês a mês numa janela à escolha, usa
        `relatorio_compras_por_serie`; para a lista de documentos,
        `relatorio_documentos_compra`.

        Sem parâmetros (janelas do relógio do servidor).
        `goods`/`services`/`accounting` NÃO somam `purchases` (há tipos
        de artigo fora de N/S/O). `null` = sem documentos na janela; `0`
        = documentos que somam zero. Documentos sem série aparecem
        primeiro em `series`, com `serie`/`name` a `null`.

        Returns:
            {"as_of", "current_month", "previous_month",
            "monthly_average", "current_year" (as janelas), "rows":
            [{"kind" ("purchases"/"goods"/"services"/"accounting"), os
            mesmos quatro campos com os valores, "series"}]}.
        """
        response = await client.get("/purchases/reports/purchases-summary")
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_compras_por_serie(
        data_inicio: str | None = None,
        data_fim: str | None = None,
    ) -> dict[str, Any]:
        """Compras líquidas (notas de crédito subtraídas) por série de
        faturação, mês a mês, numa janela de datas à escolha (`GET
        /purchases/reports/purchases-by-billing-series`). Para o mês/ano
        corrente num só número, usa `resumo_compras`; para os documentos
        individuais, `relatorio_documentos_compra`.

        Janela inclusiva. Meses sem compras vêm a zero (arrays alinhados
        com `dates`); uma janela sem compras devolve zeros, não erro.

        Args:
            data_inicio: "AAAA-MM-DD". Com as datas omitidas, usa os
                últimos 12 meses incluindo o corrente.
            data_fim: "AAAA-MM-DD".

        Returns:
            {"granularity" ("month"), "start_date", "end_date", "days",
            "dates", "series": [{"serie", "name", "total", "daily"}],
            "totals_by_date", "total"}.
        """
        params: dict[str, Any] = {}
        if data_inicio is not None:
            params["start_date"] = data_inicio
        if data_fim is not None:
            params["end_date"] = data_fim
        response = await client.get(
            "/purchases/reports/purchases-by-billing-series", params=params
        )
        return response.get("data", {})

    @mcp.tool()
    async def relatorio_maiores_credores(
        limit: int | None = None,
        ordenar_por: Literal["balance", "supplier_name", "supplier_id"] | None = None,
        sentido: Literal["asc", "desc"] | None = None,
    ) -> dict[str, Any]:
        """Fornecedores a quem devemos dinheiro, com o saldo em dívida
        agregado por fornecedor (`GET /purchases/reports/top-creditors`)
        — a tool para "o que devemos e a quem?". Para o detalhe fatura a
        fatura com vencimentos, usa
        `relatorio_faturas_fornecedores_por_liquidar`.

        Só saldos acima de 0,01. Sem paginação (até 100 linhas).
        Fornecedores na conta corrente mas já inexistentes na tabela de
        fornecedores aparecem com `supplier_name`/`supplier_tax_id` a
        `null`.

        Args:
            limit: número de fornecedores; omissão 25, máximo 100.
            ordenar_por: "balance" (omissão), "supplier_name" ou
                "supplier_id".
            sentido: "asc" ou "desc".

        Returns:
            {"credores": [{"supplier_id", "supplier_name",
            "supplier_tax_id", "balance"}], "total"}.
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if ordenar_por is not None:
            params["order"] = ordenar_por
        if sentido is not None:
            params["sorder"] = sentido.upper()
        response = await client.get("/purchases/reports/top-creditors", params=params)
        return {
            "credores": response.get("data", []),
            "total": response.get("meta", {}).get("total"),
        }

    @mcp.tool()
    async def relatorio_faturas_fornecedores_por_liquidar(
        limit: int | None = None,
        ordenar_por: Literal["due_date", "date", "total", "dias_atraso"] | None = None,
        sentido: Literal["asc", "desc"] | None = None,
    ) -> dict[str, Any]:
        """Faturas de fornecedores ainda não totalmente pagas, uma linha
        por fatura, com valor pendente e vencimento (`GET
        /purchases/reports/supplier-invoices-due`) — para "que faturas
        temos de pagar e quando". Para o total em dívida por fornecedor,
        usa `relatorio_maiores_credores`.

        Ordem por omissão: vencimento ascendente. Sem paginação (até 100
        linhas).

        Args:
            limit: número de faturas; omissão 25, máximo 100.
            ordenar_por: "due_date" (omissão), "date", "total" ou
                "dias_atraso" (com `sentido="desc"`, omissão: as mais
                atrasadas primeiro).
            sentido: "asc" ou "desc".

        Returns:
            {"faturas": [{"document_id", "supplier_reference" (número do
            documento do fornecedor), "supplier_id", "supplier_name",
            "date", "due_date", "dias_atraso" (dias desde o vencimento:
            positivo = vencida; negativo = faltam N dias), "total",
            "amount_paid", "amount_pending"}], "total", "truncado" (`True` =
            chegou ao limite e pode haver mais; repete com `limit=100` ou
            usa `relatorio_maiores_credores` para o total por fornecedor)}.
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        ordem, sentido_api = ordenacao_por_vencimento(ordenar_por, sentido)
        if ordem is not None:
            params["order"] = ordem
        if sentido_api is not None:
            params["sorder"] = sentido_api
        response = await client.get(
            "/purchases/reports/supplier-invoices-due", params=params
        )
        faturas = acrescentar_dias_atraso(response.get("data", []))
        return {
            "faturas": faturas,
            "total": response.get("meta", {}).get("total"),
            "truncado": len(faturas) >= min(limit or 25, 100),
        }
