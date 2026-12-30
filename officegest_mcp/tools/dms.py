"""Tools MCP da gestão documental (DMS): ficheiros PDF, pastas, aprovações,
tabelas de indexação, modelos de leitura e regras de arquivo de documentos
de compra.
"""

from __future__ import annotations

import base64
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import (
    acrescentar_filtros,
    executar_eliminacao,
    mesclar_extra,
    obter_ou_404,
    parametros_pagina,
    registar_tools_eliminacao,
    simular_escrita,
    validar_data_iso,
)

Decisao = Literal["approved", "rejected", "acknowledged"]


def _pagina(response: Any, chave: str) -> dict[str, Any]:
    corpo: dict[str, Any] = response if isinstance(response, dict) else {"data": response or []}
    meta = corpo.get("meta") or {}
    return {
        chave: corpo.get("data") or [],
        "pagina": meta.get("current_page"),
        "por_pagina": meta.get("per_page"),
        "tem_mais": meta.get("has_more"),
    }


def _dados(response: Any) -> Any:
    return response.get("data") if isinstance(response, dict) else response


def _ordenacao(params: dict[str, Any], ordenar_por: str | None, sentido: str | None) -> None:
    if ordenar_por is not None:
        params["order"] = ordenar_por
    if sentido is not None:
        params["sorder"] = sentido.upper()


def _classificacao(
    id_pasta: int | None,
    descricao: str | None,
    tipo_entidade: str | None,
    id_entidade: int | None,
    data_documento: str | None,
    notas: str | None,
    id_oportunidade: str | None,
) -> dict[str, Any]:
    """Campos comuns das rotas que arquivam um ficheiro."""
    if data_documento is not None:
        validar_data_iso(data_documento, "data_documento")
    campos = {
        "folder_id": id_pasta,
        "description": descricao,
        "entity_type": tipo_entidade,
        "entity_id": id_entidade,
        "document_date": data_documento,
        "notes": notas,
        "opportunity_id": id_oportunidade,
    }
    return {k: v for k, v in campos.items() if v is not None}


def _validar_ids(ids: list[int], nome: str, minimo: int = 1) -> None:
    if len(ids) < minimo:
        raise ValueError(f"{nome} precisa de pelo menos {minimo} ID(s) de ficheiro.")


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    async def _binario(endpoint: str, incluir: bool, tipo_esperado: str) -> dict[str, Any]:
        response = await client.request("GET", endpoint)
        conteudo = response.content
        tipo = response.headers.get("content-type", tipo_esperado).split(";")[0]
        return {
            "tipo_mime": tipo,
            "tamanho_bytes": len(conteudo),
            "base64": base64.b64encode(conteudo).decode("ascii") if incluir else None,
            "nota": None
            if incluir
            else "Conteúdo omitido; repete com incluir_conteudo=True para o receber em base64.",
        }

    # ------------------------------------------------------------------
    # Ficheiros
    # ------------------------------------------------------------------

    @mcp.tool()
    async def listar_ficheiros_dms(
        pasta: str | None = None,
        todas_pastas: bool | None = None,
        pesquisa: str | None = None,
        tipo_entidade: Literal["C", "F"] | None = None,
        id_entidade: int | None = None,
        tipo_documento: str | None = None,
        numero_documento: int | None = None,
        estado_aprovacao: Literal["pending", "approved", "rejected", "any"] | None = None,
        estado_conhecimento: Literal["pending", "acknowledged"] | None = None,
        modo_arquivo: Literal["archive_only", "indexed", "management"] | None = None,
        origem: Literal["email", "ftp", "upload"] | None = None,
        incluir: str | None = None,
        filtros: dict[str, dict[str, Any]] | None = None,
        ordenar_por: str | None = None,
        sentido: Literal["asc", "desc"] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Ficheiros PDF da gestão documental (DMS) de uma pasta, da caixa de
        entrada ou do lixo (`GET /dms/files`). Usa para encontrar faturas
        recebidas por email/FTP, ver o que falta arquivar ou o que espera
        aprovação. Só aparecem as pastas a que o utilizador tem acesso.

        Args:
            pasta: "inbox" (omissão, por arquivar), "trash" (lixo) ou o ID
                de uma pasta (de `listar_pastas_dms`), em texto.
            todas_pastas: True procura em todas as pastas acessíveis; omitido,
                só a pasta indicada e as subpastas.
            pesquisa: texto procurado no nome e na descrição.
            tipo_entidade: "C" cliente ou "F" fornecedor; com `id_entidade`.
            id_entidade: ID interno do cliente ou fornecedor associado.
            tipo_documento: tipo do documento de compra associado (ex. "FAF").
            numero_documento: número interno do documento associado.
            estado_aprovacao: só ficheiros com pedidos de aprovação neste
                estado: "pending", "approved", "rejected" ou "any".
            estado_conhecimento: só ficheiros com pedidos de tomada de
                conhecimento "pending" ou "acknowledged".
            modo_arquivo: "archive_only" (arquivado numa pasta), "indexed"
                (indexado numa tabela) ou "management" (ligado a um
                documento de compra).
            origem: "email", "ftp" ou "upload".
            incluir: "author", "approvals" ou "author,approvals" para trazer
                o autor e os pedidos de aprovação de cada ficheiro.
            filtros: intervalos de datas {campo: {operador: valor}}, campos
                "created_at" ou "document_date", operadores "eq", "gte",
                "lte"; ex. {"document_date": {"gte": "AAAA-MM-DD"}}.
            ordenar_por: campo de ordenação (ex. "created_at", "name").
            sentido: "asc" ou "desc".
            limit: resultados por página (omissão 50, máximo 250).
            page: página, a partir de 1.

        Returns:
            "ficheiros": lista com "id" (ID do ficheiro para as outras tools
            DMS), "name", "description", "folder_id", "folder_path",
            "archive_mode", "origin", "document_type", "document_number",
            "entity_type", "entity_id", "is_trashed", "approval_summary";
            "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = parametros_pagina(limit, page)
        campos = {
            "folder": pasta,
            "scope": "all" if todas_pastas else None,
            "search": pesquisa,
            "entity_type": tipo_entidade,
            "entity_id": id_entidade,
            "document_type": tipo_documento,
            "document_number": numero_documento,
            "approval_status": estado_aprovacao,
            "knowledge_status": estado_conhecimento,
            "archive_mode": modo_arquivo,
            "origin": origem,
            "include": incluir,
        }
        params.update({k: v for k, v in campos.items() if v is not None})
        _ordenacao(params, ordenar_por, sentido)
        acrescentar_filtros(params, filtros)
        return _pagina(await client.get("/dms/files", params=params), "ficheiros")

    @mcp.tool()
    async def obter_ficheiro_dms(id_ficheiro: int, incluir: str | None = None) -> dict[str, Any]:
        """Dados de um ficheiro da gestão documental: nome, pasta, modo de
        arquivo, entidade e documento associados (`GET /dms/files/{id}`).
        Para o PDF em si, usa `obter_conteudo_ficheiro_dms`.

        Args:
            id_ficheiro: ID do ficheiro (campo "id" de `listar_ficheiros_dms`).
            incluir: "author", "approvals" ou "author,approvals".

        Returns:
            "ficheiro": {"id", "name", "description", "folder_id",
            "archive_mode", "is_trashed", "entity_type", "entity_id",
            "document_type", "document_number", "document_date", "notes",
            "file_size", "has_thumbnail", ...}.

        Erros:
            404 se o ficheiro não existir.
        """
        params = {"include": incluir} if incluir else None
        response = await client.get(f"/dms/files/{id_ficheiro}", params=params)
        return {"ficheiro": _dados(response)}

    @mcp.tool()
    async def criar_ficheiro_dms(conteudo_base64: str, nome_ficheiro: str) -> dict[str, Any]:
        """Carrega um PDF para a caixa de entrada da gestão documental (`POST
        /dms/files`). Depois arquiva-o com `associar_ficheiro_dms_pasta`,
        `associar_ficheiro_dms_documento_compra` ou
        `atualizar_registo_indexacao_ficheiro_dms`. Para anexos gerais (não
        DMS), usa `criar_anexo`. Só aceita PDF (verificado pelo conteúdo).

        Args:
            conteudo_base64: conteúdo do PDF em base64, sem prefixo "data:".
            nome_ficheiro: nome do ficheiro (ex. "fatura.pdf").

        Returns:
            "ficheiro": o ficheiro criado, com "id" e "folder_segment" "inbox".

        Erros:
            `ValueError` se o base64 for inválido ou não for um PDF. 422 se a
            API recusar o ficheiro.
        """
        try:
            conteudo = base64.b64decode(conteudo_base64, validate=True)
        except Exception as exc:
            raise ValueError(f"conteudo_base64 não é base64 válido: {exc}") from exc
        if not conteudo.startswith(b"%PDF"):
            raise ValueError("A gestão documental só aceita ficheiros PDF.")
        files = {"file": (nome_ficheiro, conteudo, "application/pdf")}
        response = await client.post("/dms/files", files=files)
        return {"ficheiro": _dados(response)}

    @mcp.tool()
    async def atualizar_ficheiro_dms(
        id_ficheiro: int, nome: str | None = None, descricao: str | None = None
    ) -> dict[str, Any]:
        """Muda o nome ou a descrição de um ficheiro da gestão documental
        (`PATCH /dms/files/{id}`). Para mudar de pasta ou classificar, usa
        `associar_ficheiro_dms_pasta`.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            nome: nome novo; a API acrescenta ".pdf" se faltar.
            descricao: assunto/descrição (máximo 64 caracteres).

        Returns:
            "ficheiro": o ficheiro atualizado.
        """
        corpo = {k: v for k, v in {"name": nome, "description": descricao}.items() if v is not None}
        if not corpo:
            raise ValueError("Indica nome ou descricao.")
        response = await client.patch(f"/dms/files/{id_ficheiro}", json=corpo)
        return {"ficheiro": _dados(response)}

    @mcp.tool()
    async def obter_conteudo_ficheiro_dms(
        id_ficheiro: int, incluir_conteudo: bool = False
    ) -> dict[str, Any]:
        """PDF de um ficheiro da gestão documental (`GET
        /dms/files/{id}/content`). Por omissão só devolve o tipo e o tamanho:
        o base64 ocupa muito contexto e é cortado se passar o limite de
        resposta. Para ver o aspeto de uma página, usa
        `obter_pagina_ficheiro_dms`.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            incluir_conteudo: True devolve também o PDF em base64.

        Returns:
            "tipo_mime" ("application/pdf"), "tamanho_bytes", "base64" (ou
            null) e "nota".

        Erros:
            404 se o ficheiro não existir; 409 se já foi eliminado do disco.
        """
        return await _binario(
            f"/dms/files/{id_ficheiro}/content", incluir_conteudo, "application/pdf"
        )

    @mcp.tool()
    async def listar_paginas_ficheiro_dms(
        id_ficheiro: int, limit: int | None = None, page: int | None = None
    ) -> dict[str, Any]:
        """Páginas de um ficheiro da gestão documental, com o número de cada
        uma (`GET /dms/files/{id}/pages`). Usa antes de
        `obter_pagina_ficheiro_dms` ou de ler uma zona com
        `ler_zona_ficheiro_dms`.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            limit: páginas por pedido (omissão 50).
            page: página da lista, a partir de 1.

        Returns:
            "paginas": lista de {"page", "url"}; "total_paginas".
        """
        response = await client.get(
            f"/dms/files/{id_ficheiro}/pages", params=parametros_pagina(limit, page)
        )
        corpo = response if isinstance(response, dict) else {}
        return {
            "paginas": corpo.get("data") or [],
            "total_paginas": (corpo.get("meta") or {}).get("page_count"),
        }

    @mcp.tool()
    async def obter_pagina_ficheiro_dms(
        id_ficheiro: int, pagina: int, incluir_conteudo: bool = False
    ) -> dict[str, Any]:
        """Imagem PNG de uma página de um ficheiro da gestão documental (`GET
        /dms/files/{id}/pages/{pagina}`). Por omissão só o tipo e o tamanho;
        pede o conteúdo só quando precisares mesmo da imagem.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            pagina: número da página, a partir de 1 (ver
                `listar_paginas_ficheiro_dms`).
            incluir_conteudo: True devolve também a imagem em base64.

        Returns:
            "tipo_mime" ("image/png"), "tamanho_bytes", "base64" (ou null) e
            "nota".
        """
        return await _binario(
            f"/dms/files/{id_ficheiro}/pages/{pagina}", incluir_conteudo, "image/png"
        )

    @mcp.tool()
    async def obter_miniatura_ficheiro_dms(
        id_ficheiro: int, incluir_conteudo: bool = False
    ) -> dict[str, Any]:
        """Miniatura PNG (64 px de largura) da primeira página de um ficheiro
        da gestão documental (`GET /dms/files/{id}/thumbnail`).

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            incluir_conteudo: True devolve também a imagem em base64.

        Returns:
            "tipo_mime", "tamanho_bytes", "base64" (ou null) e "nota".
        """
        return await _binario(f"/dms/files/{id_ficheiro}/thumbnail", incluir_conteudo, "image/png")

    @mcp.tool()
    async def criar_ficheiro_dms_por_juncao(
        ids_ficheiros: list[int], nome: str, confirm: bool = False
    ) -> dict[str, Any]:
        """Junta vários PDFs da caixa de entrada num PDF novo, pela ordem
        indicada (`POST /dms/files/merge`). Os ficheiros originais vão para o
        lixo e a API não tem forma de os repor: por omissão (`confirm=False`)
        só simula.

        Args:
            ids_ficheiros: pelo menos dois IDs de ficheiros da caixa de
                entrada, pela ordem em que as páginas ficam.
            nome: nome do ficheiro novo; a API acrescenta ".pdf".
            confirm: False (omissão) simula; True junta.

        Returns:
            Simulação ("simulacao", "aviso", "pedido") ou "ficheiro": o PDF
            novo, com "id".

        Erros:
            422 se algum ficheiro não estiver na caixa de entrada.
        """
        _validar_ids(ids_ficheiros, "ids_ficheiros", 2)
        corpo = {"file_ids": ids_ficheiros, "name": nome}
        if not confirm:
            return simular_escrita(
                f"juntar {len(ids_ficheiros)} ficheiros em '{nome}' e enviar os originais "
                "para o lixo",
                "POST",
                "/dms/files/merge",
                corpo,
            )
        return {"ficheiro": _dados(await client.post("/dms/files/merge", json=corpo))}

    @mcp.tool()
    async def enviar_ficheiros_dms_email(
        ids_ficheiros: list[int],
        para: list[str],
        assunto: str,
        corpo_email: str | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Envia ficheiros da gestão documental por email, como anexos, com a
        configuração de email da empresa (`POST /dms/files/share`). Um email
        enviado não se desfaz: por omissão (`confirm=False`) só simula;
        mostra destinatários e ficheiros ao utilizador antes de confirmar.

        Args:
            ids_ficheiros: IDs dos ficheiros a anexar (de `listar_ficheiros_dms`).
            para: emails dos destinatários.
            assunto: assunto do email.
            corpo_email: texto do email (HTML).
            cc: emails em cópia.
            bcc: emails em cópia oculta.
            confirm: False (omissão) simula; True envia.

        Returns:
            Simulação ou "resultado": a resposta da API.
        """
        _validar_ids(ids_ficheiros, "ids_ficheiros")
        if not para:
            raise ValueError("Indica pelo menos um destinatário em para.")
        corpo: dict[str, Any] = {"file_ids": ids_ficheiros, "to": para, "subject": assunto}
        if corpo_email is not None:
            corpo["body"] = corpo_email
        if cc:
            corpo["cc"] = cc
        if bcc:
            corpo["bcc"] = bcc
        if not confirm:
            return simular_escrita(
                f"enviar {len(ids_ficheiros)} ficheiro(s) por email para {', '.join(para)}",
                "POST",
                "/dms/files/share",
                corpo,
            )
        return {"resultado": _dados(await client.post("/dms/files/share", json=corpo))}

    @mcp.tool()
    async def remover_ficheiros_dms_para_lixo(
        ids_ficheiros: list[int], confirm: bool = False
    ) -> dict[str, Any]:
        """Envia ficheiros da gestão documental para o lixo (`POST
        /dms/files/trash`); ao fim de 30 dias são eliminados. A API não tem
        forma de os tirar do lixo: por omissão (`confirm=False`) só simula.

        Args:
            ids_ficheiros: IDs dos ficheiros (de `listar_ficheiros_dms`).
            confirm: False (omissão) simula; True envia para o lixo.

        Returns:
            Simulação ou "resultado": {"trashed": número de ficheiros}.
        """
        _validar_ids(ids_ficheiros, "ids_ficheiros")
        corpo = {"file_ids": ids_ficheiros}
        if not confirm:
            return simular_escrita(
                f"enviar {len(ids_ficheiros)} ficheiro(s) para o lixo",
                "POST",
                "/dms/files/trash",
                corpo,
            )
        return {"resultado": _dados(await client.post("/dms/files/trash", json=corpo))}

    async def eliminar_ficheiros_dms_lixo(
        ids_ficheiros: list[int], confirm: bool = False
    ) -> dict[str, Any]:
        """Elimina de vez ficheiros que estão no lixo da gestão documental,
        com as imagens das páginas (`POST /dms/files/purge`). Irreversível:
        por omissão (`confirm=False`) só simula. Para o lixo normal, usa
        `remover_ficheiros_dms_para_lixo`.

        Args:
            ids_ficheiros: IDs de ficheiros que estão no lixo (de
                `listar_ficheiros_dms` com pasta="trash").
            confirm: False (omissão) simula; True elimina.

        Returns:
            Simulação ou "resultado": {"purged": número de ficheiros}.

        Erros:
            409 se algum ficheiro não estiver no lixo.
        """
        _validar_ids(ids_ficheiros, "ids_ficheiros")
        corpo = {"file_ids": ids_ficheiros}
        if not confirm:
            return simular_escrita(
                f"eliminar de vez {len(ids_ficheiros)} ficheiro(s) do lixo",
                "POST",
                "/dms/files/purge",
                corpo,
            )
        return {"resultado": _dados(await client.post("/dms/files/purge", json=corpo))}

    @mcp.tool()
    async def associar_ficheiro_dms_pasta(
        id_ficheiro: int,
        id_pasta: int,
        descricao: str | None = None,
        tipo_entidade: str | None = None,
        id_entidade: int | None = None,
        data_documento: str | None = None,
        notas: str | None = None,
        id_oportunidade: str | None = None,
    ) -> dict[str, Any]:
        """Arquiva um ficheiro da gestão documental numa pasta, com a sua
        classificação (`POST /dms/files/{id}/archive`; modo "archive_only").
        Para ligar a um documento de compra existente, usa
        `associar_ficheiro_dms_documento_compra`.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            id_pasta: ID da pasta (de `listar_pastas_dms`).
            descricao: assunto do ficheiro; omitido, mantém-se.
            tipo_entidade: tipo da entidade relacionada ("C" cliente, "F"
                fornecedor).
            id_entidade: ID interno da entidade relacionada.
            data_documento: data do documento, "AAAA-MM-DD".
            notas: notas do ficheiro.
            id_oportunidade: código da oportunidade de negócio CRM.

        Returns:
            "ficheiro": o ficheiro arquivado.
        """
        corpo = _classificacao(
            id_pasta, descricao, tipo_entidade, id_entidade, data_documento, notas, id_oportunidade
        )
        response = await client.post(f"/dms/files/{id_ficheiro}/archive", json=corpo)
        return {"ficheiro": _dados(response)}

    @mcp.tool()
    async def associar_ficheiro_dms_documento_compra(
        id_ficheiro: int,
        tipo_documento: str,
        numero_documento: int,
        id_pasta: int | None = None,
        descricao: str | None = None,
        tipo_entidade: str | None = None,
        id_entidade: int | None = None,
        notas: str | None = None,
        id_oportunidade: str | None = None,
    ) -> dict[str, Any]:
        """Liga um ficheiro da gestão documental a um documento de compra que
        já existe e não está anulado, e arquiva-o (`POST
        /dms/files/{id}/document-link`; modo "management"). Para escolher o
        documento, usa `listar_documentos_compra_associaveis_dms`. Para criar
        o documento a partir do ficheiro, usa
        `criar_documento_compra_de_ficheiro_dms`.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            tipo_documento: tipo do documento de compra (ex. "FAF").
            numero_documento: número interno do documento (campo "number" de
                `listar_documentos_compra_associaveis_dms`).
            id_pasta: pasta de destino; omitida, a da regra de documentos do
                tipo e fornecedor (`obter_regra_documento_dms`).
            descricao: assunto do ficheiro; omitido, mantém-se.
            tipo_entidade: tipo da entidade relacionada ("C", "F").
            id_entidade: ID interno da entidade relacionada.
            notas: notas do ficheiro.
            id_oportunidade: código da oportunidade de negócio CRM.

        Returns:
            "ficheiro": o ficheiro arquivado.
        """
        corpo = _classificacao(
            id_pasta, descricao, tipo_entidade, id_entidade, None, notas, id_oportunidade
        )
        corpo.update({"document_type": tipo_documento, "document_number": numero_documento})
        response = await client.post(f"/dms/files/{id_ficheiro}/document-link", json=corpo)
        return {"ficheiro": _dados(response)}

    @mcp.tool()
    async def criar_documento_compra_de_ficheiro_dms(
        id_ficheiro: int,
        tipo_documento: str,
        id_fornecedor: int,
        data: str,
        linhas: list[dict[str, Any]],
        numero_documento_fornecedor: str | None = None,
        data_vencimento: str | None = None,
        id_pasta: int | None = None,
        descricao: str | None = None,
        notas: str | None = None,
        extra_documento: dict[str, Any] | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Cria um documento de compra a partir de um ficheiro da gestão
        documental e arquiva o ficheiro ligado a ele (`POST
        /dms/files/{id}/purchase-document`; modo "management"). O documento é
        criado como em `criar_documento_compra`. Por omissão
        (`confirm=False`) só simula: mostra fornecedor, linhas e totais ao
        utilizador antes de confirmar. Para ler os dados de uma fatura,
        usa antes `ler_qr_code_ficheiro_dms` ou `ler_fatura_fornecedor`.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            tipo_documento: tipo do documento de compra a criar (ex. "FAF").
            id_fornecedor: ID interno do fornecedor (de `procurar_fornecedores`).
            data: data do documento, "AAAA-MM-DD".
            linhas: linhas com "article_id" (referência do artigo) e
                "quantity"; opcionais "unit_price", "vat_id", "discount",
                "exemption_reason", "extra_description", "lot",
                "serial_numbers", "cost_center_id".
            numero_documento_fornecedor: número do documento no fornecedor.
            data_vencimento: data de vencimento, "AAAA-MM-DD".
            id_pasta: pasta de destino; omitida, a da regra de documentos.
            descricao: assunto do ficheiro.
            notas: notas do ficheiro.
            extra_documento: outros campos do documento ("payment_method",
                "series", "currency", "warehouse", "employee_id",
                "observations", "accounting_date", "retention").
            confirm: False (omissão) simula; True cria o documento.

        Returns:
            Simulação ou "resultado": o documento criado e o ficheiro.

        Erros:
            422 com os campos em falta ou inválidos.
        """
        validar_data_iso(data, "data")
        if not linhas:
            raise ValueError("Indica pelo menos uma linha.")
        for i, linha in enumerate(linhas):
            if not linha.get("article_id") or linha.get("quantity") in (None, ""):
                raise ValueError(f"A linha {i + 1} precisa de 'article_id' e 'quantity'.")
        documento: dict[str, Any] = {"supplier_id": id_fornecedor, "date": data, "lines": linhas}
        if numero_documento_fornecedor is not None:
            documento["number_on_supplier"] = numero_documento_fornecedor
        if data_vencimento is not None:
            validar_data_iso(data_vencimento, "data_vencimento")
            documento["due_date"] = data_vencimento
        mesclar_extra(documento, extra_documento)
        corpo = _classificacao(id_pasta, descricao, None, None, None, notas, None)
        corpo.update({"document_type": tipo_documento, "document": documento})
        endpoint = f"/dms/files/{id_ficheiro}/purchase-document"
        if not confirm:
            return simular_escrita(
                f"criar um documento {tipo_documento} do fornecedor {id_fornecedor} com "
                f"{len(linhas)} linha(s) a partir do ficheiro {id_ficheiro}",
                "POST",
                endpoint,
                corpo,
            )
        return {"resultado": _dados(await client.post(endpoint, json=corpo))}

    @mcp.tool()
    async def associar_fornecedor_nif_ficheiro_dms(
        id_ficheiro: int, nif: str, confirm: bool = False
    ) -> dict[str, Any]:
        """Devolve o fornecedor ativo com um NIF português para o ficheiro e,
        se não existir, cria-o a partir do registo VIES (`POST
        /dms/files/{id}/supplier-resolution`). Como pode criar um
        fornecedor, por omissão (`confirm=False`) só simula; para só
        procurar, usa `procurar_fornecedores`.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            nif: NIF do fornecedor, sem o prefixo do país (ex. "500000000").
            confirm: False (omissão) simula; True procura e cria se faltar.

        Returns:
            Simulação ou "fornecedor": dados com "supplier_id" (null se o
            VIES também não tiver o NIF).
        """
        nif = nif.strip().upper().removeprefix("PT")
        corpo = {"tax_id": nif}
        endpoint = f"/dms/files/{id_ficheiro}/supplier-resolution"
        if not confirm:
            return simular_escrita(
                f"procurar o fornecedor com o NIF {nif} e criá-lo a partir do VIES se não existir",
                "POST",
                endpoint,
                corpo,
            )
        return {"fornecedor": _dados(await client.post(endpoint, json=corpo))}

    @mcp.tool()
    async def ler_qr_code_ficheiro_dms(
        id_ficheiro: int, qr_descodificado: str | None = None
    ) -> dict[str, Any]:
        """Lê o código QR fiscal português de um ficheiro da gestão
        documental, guarda-o no ficheiro e devolve um rascunho do documento
        de compra (`POST /dms/files/{id}/qr-code/read`). Não cria
        fornecedores nem artigos: um fornecedor desconhecido vem com id null
        (ver `associar_fornecedor_nif_ficheiro_dms`).

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            qr_descodificado: texto do QR já descodificado; omitido, a API
                procura o QR nas páginas do PDF.

        Returns:
            "rascunho": fornecedor, datas, totais e IVA lidos do QR.

        Erros:
            422 se não houver QR fiscal legível.
        """
        corpo = {"qr_decoded": qr_descodificado} if qr_descodificado else {}
        response = await client.post(f"/dms/files/{id_ficheiro}/qr-code/read", json=corpo)
        return {"rascunho": _dados(response)}

    @mcp.tool()
    async def ler_zona_ficheiro_dms(
        id_ficheiro: int,
        id_modelo: int | None = None,
        id_campo: int | None = None,
        pagina: int | None = None,
        x: int | None = None,
        y: int | None = None,
        largura: int | None = None,
        altura: int | None = None,
    ) -> dict[str, Any]:
        """Reconhece (OCR) o texto de uma zona de uma página de um ficheiro
        da gestão documental (`POST /dms/files/{id}/recognitions`): a zona
        guardada de um campo de um modelo de leitura (`id_modelo` e
        `id_campo`) ou coordenadas explícitas (`pagina`, `x`, `y`,
        `largura`, `altura`, em píxeis da imagem da página). Cada leitura
        gasta o serviço de OCR da empresa.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            id_modelo: ID do modelo de leitura (de `listar_modelos_leitura_dms`).
            id_campo: ID do campo de indexação da zona do modelo.
            pagina: página da zona explícita, a partir de 1.
            x: distância à esquerda, em píxeis.
            y: distância ao topo, em píxeis.
            largura: largura da zona, em píxeis.
            altura: altura da zona, em píxeis.

        Returns:
            "reconhecimento": o texto reconhecido.

        Erros:
            503 se o serviço de leitura estiver indisponível.
        """
        if id_modelo is None and pagina is None:
            raise ValueError("Indica id_modelo e id_campo, ou pagina, x, y, largura e altura.")
        campos = {
            "template_id": id_modelo,
            "field_id": id_campo,
            "page": pagina,
            "x": x,
            "y": y,
            "width": largura,
            "height": altura,
        }
        corpo = {k: v for k, v in campos.items() if v is not None}
        response = await client.post(f"/dms/files/{id_ficheiro}/recognitions", json=corpo)
        return {"reconhecimento": _dados(response)}

    @mcp.tool()
    async def obter_registo_indexacao_ficheiro_dms(
        id_ficheiro: int, id_tabela: int | None = None
    ) -> dict[str, Any]:
        """Valores de indexação de um ficheiro numa tabela de indexação (`GET
        /dms/files/{id}/index-record`).

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            id_tabela: tabela de indexação a ler (de
                `listar_tabelas_indexacao_dms`); omitida, a primeira com
                registo do ficheiro.

        Returns:
            "registo": os valores por coluna.

        Erros:
            404 se o ficheiro não tiver registo de indexação.
        """
        params = {"table_id": id_tabela} if id_tabela is not None else None
        response = await client.get(f"/dms/files/{id_ficheiro}/index-record", params=params)
        return {"registo": _dados(response)}

    @mcp.tool()
    async def atualizar_registo_indexacao_ficheiro_dms(
        id_ficheiro: int,
        id_tabela: int,
        valores: dict[str, Any],
        id_pasta: int | None = None,
        descricao: str | None = None,
        tipo_entidade: str | None = None,
        id_entidade: int | None = None,
        notas: str | None = None,
        id_oportunidade: str | None = None,
    ) -> dict[str, Any]:
        """Indexa um ficheiro: grava os valores na tabela de indexação e
        arquiva-o (`PUT /dms/files/{id}/index-record`; modo "indexed").

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            id_tabela: ID da tabela de indexação (de
                `listar_tabelas_indexacao_dms`).
            valores: valores por coluna (campo "column" de
                `listar_campos_tabela_indexacao_dms`), ex. {"contrato": "123"};
                colunas desconhecidas são recusadas.
            id_pasta: pasta de destino; omitida, a pasta por omissão da tabela.
            descricao: assunto do ficheiro.
            tipo_entidade: tipo da entidade relacionada ("C", "F").
            id_entidade: ID interno da entidade relacionada.
            notas: notas do ficheiro.
            id_oportunidade: código da oportunidade de negócio CRM.

        Returns:
            "registo": o registo gravado.
        """
        corpo = _classificacao(
            id_pasta, descricao, tipo_entidade, id_entidade, None, notas, id_oportunidade
        )
        corpo.update({"table_id": id_tabela, "values": valores})
        response = await client.put(f"/dms/files/{id_ficheiro}/index-record", json=corpo)
        return {"registo": _dados(response)}

    # ------------------------------------------------------------------
    # Aprovações e tomadas de conhecimento
    # ------------------------------------------------------------------

    @mcp.tool()
    async def listar_aprovacoes_ficheiro_dms(
        id_ficheiro: int, limit: int | None = None, page: int | None = None
    ) -> dict[str, Any]:
        """Pedidos de aprovação e de tomada de conhecimento de um ficheiro da
        gestão documental, pela ordem de resposta (`GET
        /dms/files/{id}/approvals`). Para os pedidos do próprio utilizador,
        usa `listar_pedidos_aprovacao_dms`.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            limit: resultados por página.
            page: página, a partir de 1.

        Returns:
            "aprovacoes": lista de {"employee_id", "employee_name", "kind"
            ("knowledge"/"approval"), "is_required", "position", "due_date",
            "decision", "answered_at", "email_sent", "pending_before"}.
        """
        response = await client.get(
            f"/dms/files/{id_ficheiro}/approvals", params=parametros_pagina(limit, page)
        )
        return _pagina(response, "aprovacoes")

    @mcp.tool()
    async def listar_candidatos_aprovacao_ficheiro_dms(
        id_ficheiro: int,
        pesquisa: str | None = None,
        id_departamento: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Colaboradores ativos que podem receber um pedido de aprovação ou
        de conhecimento de um ficheiro, com o pedido atual de cada um (`GET
        /dms/files/{id}/approval-candidates`).

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            pesquisa: texto no nome ou no email do colaborador.
            id_departamento: só colaboradores deste departamento.
            limit: resultados por página.
            page: página, a partir de 1.

        Returns:
            "candidatos": lista de {"employee_id", "employee_name",
            "department_id", "department", "assignment" (null sem pedido)};
            "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = parametros_pagina(limit, page)
        if pesquisa:
            params["search"] = pesquisa
        if id_departamento is not None:
            params["department_id"] = id_departamento
        response = await client.get(f"/dms/files/{id_ficheiro}/approval-candidates", params=params)
        return _pagina(response, "candidatos")

    @mcp.tool()
    async def atribuir_aprovacao_ficheiro_dms(
        id_ficheiro: int,
        id_colaborador: int,
        tipo: Literal["knowledge", "approval"],
        obrigatorio: bool | None = None,
        data_limite: str | None = None,
        comentarios: str | None = None,
    ) -> dict[str, Any]:
        """Pede a um colaborador a aprovação ou a tomada de conhecimento de um
        ficheiro, ou substitui o pedido que ele já tem (`PUT
        /dms/files/{id}/approvals/{colaborador}`). Um pedido novo fica no fim
        da ordem. Não envia email: para avisar, usa
        `enviar_pedidos_aprovacao_ficheiro_dms`.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            id_colaborador: ID do colaborador (campo "employee_id" de
                `listar_candidatos_aprovacao_ficheiro_dms`).
            tipo: "knowledge" (tomada de conhecimento) ou "approval"
                (aprovação); um substitui o outro.
            obrigatorio: True se a resposta for obrigatória (omissão False).
            data_limite: prazo de resposta, "AAAA-MM-DD".
            comentarios: comentários para o colaborador (máximo 255).

        Returns:
            "aprovacao": o pedido gravado, com "position".
        """
        corpo: dict[str, Any] = {"kind": tipo}
        if obrigatorio is not None:
            corpo["is_required"] = obrigatorio
        if data_limite is not None:
            validar_data_iso(data_limite, "data_limite")
            corpo["due_date"] = data_limite
        if comentarios is not None:
            corpo["comments"] = comentarios
        response = await client.put(
            f"/dms/files/{id_ficheiro}/approvals/{id_colaborador}", json=corpo
        )
        return {"aprovacao": _dados(response)}

    async def remover_aprovacao_ficheiro_dms(
        id_ficheiro: int, id_colaborador: int, confirm: bool = False
    ) -> dict[str, Any]:
        """Retira o pedido em aberto de um colaborador num ficheiro da gestão
        documental (`DELETE /dms/files/{id}/approvals/{colaborador}`). Por
        omissão (`confirm=False`) só simula.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            id_colaborador: ID do colaborador (de `listar_aprovacoes_ficheiro_dms`).
            confirm: False (omissão) simula; True retira o pedido.

        Returns:
            Simulação ou {"eliminado": true}.

        Erros:
            404 se o colaborador não tiver pedido no ficheiro.
        """
        return await executar_eliminacao(
            client,
            acao="remover_aprovacao_ficheiro_dms",
            endpoint=f"/dms/files/{id_ficheiro}/approvals/{id_colaborador}",
            descricao=f"retirar o pedido do colaborador {id_colaborador} no ficheiro {id_ficheiro}",
            confirm=confirm,
        )

    @mcp.tool()
    async def atualizar_ordem_aprovacoes_ficheiro_dms(
        id_ficheiro: int, ids_colaboradores: list[int]
    ) -> dict[str, Any]:
        """Muda a ordem dos pedidos em aberto de um ficheiro da gestão
        documental (`PATCH /dms/files/{id}/approvals/order`). Os pedidos já
        respondidos mantêm a posição.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            ids_colaboradores: todos os colaboradores com pedido em aberto
                (de aprovação e de conhecimento), cada um uma vez, pela ordem
                nova.

        Returns:
            "aprovacoes": os pedidos na ordem nova.

        Erros:
            422 se faltar ou sobrar algum pedido em aberto.
        """
        response = await client.patch(
            f"/dms/files/{id_ficheiro}/approvals/order", json={"employee_ids": ids_colaboradores}
        )
        return {"aprovacoes": _dados(response)}

    @mcp.tool()
    async def enviar_pedidos_aprovacao_ficheiro_dms(
        id_ficheiro: int, ids_colaboradores: list[int] | None = None, confirm: bool = False
    ) -> dict[str, Any]:
        """Envia por email os pedidos de aprovação ou de conhecimento de um
        ficheiro aos colaboradores (`POST
        /dms/files/{id}/approvals/notifications`). Sem
        `ids_colaboradores`, só aos que ainda não foram avisados. Por omissão
        (`confirm=False`) só simula.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_ficheiros_dms`).
            ids_colaboradores: colaboradores a avisar; omitido, todos os
                ainda não avisados.
            confirm: False (omissão) simula; True envia os emails.

        Returns:
            Simulação ou "resultado": a resposta da API.
        """
        corpo = {"employee_ids": ids_colaboradores} if ids_colaboradores else {}
        endpoint = f"/dms/files/{id_ficheiro}/approvals/notifications"
        if not confirm:
            return simular_escrita(
                f"enviar por email os pedidos do ficheiro {id_ficheiro}", "POST", endpoint, corpo
            )
        return {"resultado": _dados(await client.post(endpoint, json=corpo))}

    @mcp.tool()
    async def enviar_resposta_aprovacao_ficheiro_dms(
        id_ficheiro: int,
        decisao: Decisao,
        comentarios: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Responde ao pedido do próprio utilizador num ficheiro da gestão
        documental: aprova ou rejeita uma aprovação, ou confirma uma tomada
        de conhecimento (`POST /dms/files/{id}/approvals/answer`). Uma
        aprovação só se responde depois das anteriores. A resposta não se
        desfaz: por omissão (`confirm=False`) só simula.

        Args:
            id_ficheiro: ID do ficheiro (de `listar_pedidos_aprovacao_dms`).
            decisao: "approved" ou "rejected" numa aprovação;
                "acknowledged" numa tomada de conhecimento.
            comentarios: comentários da resposta (máximo 255).
            confirm: False (omissão) simula; True responde.

        Returns:
            Simulação ou "aprovacao": o pedido respondido.

        Erros:
            403 se o ficheiro não tiver pedido para o utilizador.
        """
        corpo: dict[str, Any] = {"decision": decisao}
        if comentarios is not None:
            corpo["comments"] = comentarios
        endpoint = f"/dms/files/{id_ficheiro}/approvals/answer"
        if not confirm:
            return simular_escrita(
                f"responder '{decisao}' ao pedido do ficheiro {id_ficheiro}", "POST", endpoint, corpo
            )
        return {"aprovacao": _dados(await client.post(endpoint, json=corpo))}

    @mcp.tool()
    async def enviar_respostas_aprovacao_dms(
        respostas: list[dict[str, Any]], confirm: bool = False
    ) -> dict[str, Any]:
        """Responde de uma vez a vários pedidos do próprio utilizador (`POST
        /dms/approvals/answers`), com as regras de
        `enviar_resposta_aprovacao_ficheiro_dms`; uma falha não trava as
        outras. Por omissão (`confirm=False`) só simula.

        Args:
            respostas: até 250 itens {"file_id", "decision" ("approved",
                "rejected" ou "acknowledged"), "comments" opcional}.
            confirm: False (omissão) simula; True responde.

        Returns:
            Simulação ou "resultados": lista por ficheiro com "file_id",
            "status" ("ok"/"error"), "code" e "message".
        """
        if not respostas:
            raise ValueError("Indica pelo menos uma resposta.")
        for i, item in enumerate(respostas):
            if not item.get("file_id") or item.get("decision") not in (
                "approved",
                "rejected",
                "acknowledged",
            ):
                raise ValueError(
                    f"A resposta {i + 1} precisa de 'file_id' e 'decision' "
                    "(approved, rejected ou acknowledged)."
                )
        corpo = {"items": respostas}
        if not confirm:
            return simular_escrita(
                f"responder a {len(respostas)} pedido(s)", "POST", "/dms/approvals/answers", corpo
            )
        return {"resultados": _dados(await client.post("/dms/approvals/answers", json=corpo))}

    @mcp.tool()
    async def listar_pedidos_aprovacao_dms(
        estado: Literal["pending", "completed"] | None = None,
        tipo: Literal["knowledge", "approval"] | None = None,
        id_ficheiro: int | None = None,
        id_fornecedor: int | None = None,
        filtros: dict[str, dict[str, Any]] | None = None,
        ordenar_por: str | None = None,
        sentido: Literal["asc", "desc"] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Pedidos de aprovação e de tomada de conhecimento do próprio
        utilizador, com o ficheiro e o documento de compra ligado (`GET
        /dms/approvals`). Para "o que tenho para aprovar". Contagens rápidas:
        `resumo_pedidos_aprovacao_dms`.

        Args:
            estado: "pending" (por responder) ou "completed".
            tipo: "knowledge" ou "approval".
            id_ficheiro: só os pedidos deste ficheiro.
            id_fornecedor: só documentos deste fornecedor (ID interno).
            filtros: outros filtros {campo: {operador: valor}}, ex.
                {"document_date": {"gte": "AAAA-MM-DD"}},
                {"total": {"gt": 1000}}, {"document_reference": {"ct": "FAF"}};
                campos "description", "comments", "document_reference",
                "supplier_document_number", "document_author_id",
                "document_date", "payment_due_date", "due_date", "total".
            ordenar_por: "file_id", "position", "due_date", "answered_at",
                "document_date", "payment_due_date", ...
            sentido: "asc" ou "desc".
            limit: resultados por página.
            page: página, a partir de 1.

        Returns:
            "pedidos": lista com o ficheiro, o tipo, o estado e o documento
            ligado; "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = parametros_pagina(limit, page)
        campos = {"status": estado, "kind": tipo, "file_id": id_ficheiro, "entity_id": id_fornecedor}
        params.update({k: v for k, v in campos.items() if v is not None})
        _ordenacao(params, ordenar_por, sentido)
        acrescentar_filtros(params, filtros)
        return _pagina(await client.get("/dms/approvals", params=params), "pedidos")

    @mcp.tool()
    async def resumo_pedidos_aprovacao_dms() -> dict[str, Any]:
        """Quantos pedidos de aprovação e de conhecimento o próprio utilizador
        tem por responder (`GET /dms/approvals/summary`).

        Returns:
            "resumo": {"pending_approvals", "pending_knowledge",
            "total_pending"}.
        """
        return {"resumo": _dados(await client.get("/dms/approvals/summary"))}

    # ------------------------------------------------------------------
    # Pastas
    # ------------------------------------------------------------------

    @mcp.tool()
    async def listar_pastas_dms(
        com_subpastas: bool | None = None, limit: int | None = None, page: int | None = None
    ) -> dict[str, Any]:
        """Pastas da gestão documental a que o utilizador tem acesso,
        ordenadas pelo caminho (`GET /dms/folders`).

        Args:
            com_subpastas: True devolve só as pastas de topo, com as
                subpastas em "children"; omitido, lista plana.
            limit: resultados por página.
            page: página, a partir de 1.

        Returns:
            "pastas": lista de {"id", "name", "parent_id", "path"
            ("Pai -> Filha")}; "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = parametros_pagina(limit, page)
        if com_subpastas:
            params["include"] = "children"
        return _pagina(await client.get("/dms/folders", params=params), "pastas")

    @mcp.tool()
    async def obter_pasta_dms(id_pasta: int) -> dict[str, Any]:
        """Uma pasta da gestão documental com o caminho completo (`GET
        /dms/folders/{id}`).

        Args:
            id_pasta: ID da pasta (de `listar_pastas_dms`).

        Returns:
            "pasta": {"id", "name", "parent_id", "path"}.
        """
        return {"pasta": _dados(await client.get(f"/dms/folders/{id_pasta}"))}

    @mcp.tool()
    async def criar_pasta_dms(nome: str, id_pasta_pai: int | None = None) -> dict[str, Any]:
        """Cria uma pasta na gestão documental (`POST /dms/folders`).

        Args:
            nome: nome da pasta (máximo 63 caracteres).
            id_pasta_pai: ID da pasta pai; omitido, pasta de topo.

        Returns:
            "pasta": a pasta criada, com "id".
        """
        corpo: dict[str, Any] = {"name": nome}
        if id_pasta_pai is not None:
            corpo["parent_id"] = id_pasta_pai
        return {"pasta": _dados(await client.post("/dms/folders", json=corpo))}

    @mcp.tool()
    async def atualizar_pasta_dms(
        id_pasta: int,
        nome: str | None = None,
        id_pasta_pai: int | None = None,
        mover_para_topo: bool = False,
    ) -> dict[str, Any]:
        """Muda o nome de uma pasta da gestão documental ou move-a (`PATCH
        /dms/folders/{id}`). Uma pasta com ficheiros na sua árvore não se
        move.

        Args:
            id_pasta: ID da pasta (de `listar_pastas_dms`).
            nome: nome novo (máximo 63 caracteres).
            id_pasta_pai: ID da pasta pai nova.
            mover_para_topo: True passa a pasta para o topo.

        Returns:
            "pasta": a pasta atualizada.

        Erros:
            409 ao mover para dentro de si própria ou de uma subpasta, ou ao
            mover uma pasta com ficheiros.
        """
        corpo: dict[str, Any] = {}
        if nome is not None:
            corpo["name"] = nome
        if mover_para_topo:
            corpo["parent_id"] = None
        elif id_pasta_pai is not None:
            corpo["parent_id"] = id_pasta_pai
        if not corpo:
            raise ValueError("Indica nome, id_pasta_pai ou mover_para_topo.")
        return {"pasta": _dados(await client.patch(f"/dms/folders/{id_pasta}", json=corpo))}

    async def eliminar_pasta_dms(id_pasta: int, confirm: bool = False) -> dict[str, Any]:
        """Elimina uma pasta vazia da gestão documental (`DELETE
        /dms/folders/{id}`). Por omissão (`confirm=False`) só simula.

        Args:
            id_pasta: ID da pasta (de `listar_pastas_dms`).
            confirm: False (omissão) simula; True elimina.

        Returns:
            Simulação (com "registo_atual") ou {"eliminado": true}.

        Erros:
            409 se a pasta tiver ficheiros.
        """
        endpoint = f"/dms/folders/{id_pasta}"
        atual = await obter_ou_404(client, endpoint, f"A pasta {id_pasta} não existe.")
        return await executar_eliminacao(
            client,
            acao="eliminar_pasta_dms",
            endpoint=endpoint,
            descricao=f"eliminar a pasta {id_pasta}",
            confirm=confirm,
            registo_atual=atual,
        )

    @mcp.tool()
    async def listar_documentos_compra_associaveis_dms(
        tipo_documento: str | None = None,
        numero: int | None = None,
        numero_documento_fornecedor: str | None = None,
        pesquisa: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Documentos de compra não anulados a que se pode ligar um ficheiro,
        os mais recentes primeiro (`GET /dms/linkable-documents`). Usa antes
        de `associar_ficheiro_dms_documento_compra`.

        Args:
            tipo_documento: tipo do documento de compra (ex. "FAF").
            numero: número interno do documento.
            numero_documento_fornecedor: número exato no fornecedor.
            pesquisa: parte do número do documento ou do número no fornecedor.
            limit: resultados por página.
            page: página, a partir de 1.

        Returns:
            "documentos": lista de {"document_type", "number" (número
            interno), "document_number", "supplier_document_number",
            "supplier_id", "supplier_name", "date", "total"}; "pagina",
            "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = parametros_pagina(limit, page)
        campos = {
            "document_type": tipo_documento,
            "number": numero,
            "supplier_document_number": numero_documento_fornecedor,
            "search": pesquisa,
        }
        params.update({k: v for k, v in campos.items() if v is not None})
        return _pagina(await client.get("/dms/linkable-documents", params=params), "documentos")

    # ------------------------------------------------------------------
    # Tabelas de indexação
    # ------------------------------------------------------------------

    @mcp.tool()
    async def listar_tabelas_indexacao_dms(
        limit: int | None = None, page: int | None = None
    ) -> dict[str, Any]:
        """Tabelas de indexação da gestão documental, com a pasta por omissão
        (`GET /dms/index-tables`). Cada tabela define os campos com que se
        indexam ficheiros (ex. contratos, apólices).

        Args:
            limit: resultados por página.
            page: página, a partir de 1.

        Returns:
            "tabelas": lista de {"id", "description", "default_folder_id"};
            "pagina", "por_pagina", "tem_mais".
        """
        response = await client.get("/dms/index-tables", params=parametros_pagina(limit, page))
        return _pagina(response, "tabelas")

    @mcp.tool()
    async def obter_tabela_indexacao_dms(
        id_tabela: int, incluir: str | None = None
    ) -> dict[str, Any]:
        """Uma tabela de indexação da gestão documental (`GET
        /dms/index-tables/{id}`).

        Args:
            id_tabela: ID da tabela (de `listar_tabelas_indexacao_dms`).
            incluir: relações separadas por vírgulas: "fields", "templates",
                "default_folder".

        Returns:
            "tabela": {"id", "description", "default_folder_id"} e as
            relações pedidas.
        """
        params = {"include": incluir} if incluir else None
        response = await client.get(f"/dms/index-tables/{id_tabela}", params=params)
        return {"tabela": _dados(response)}

    @mcp.tool()
    async def criar_tabela_indexacao_dms(
        descricao: str, id_pasta_omissao: int | None = None
    ) -> dict[str, Any]:
        """Cria uma tabela de indexação na gestão documental (`POST
        /dms/index-tables`). Depois acrescenta os campos com
        `criar_campo_tabela_indexacao_dms`.

        Args:
            descricao: descrição da tabela.
            id_pasta_omissao: pasta sugerida ao arquivar com esta tabela.

        Returns:
            "tabela": a tabela criada, com "id".
        """
        corpo: dict[str, Any] = {"description": descricao}
        if id_pasta_omissao is not None:
            corpo["default_folder_id"] = id_pasta_omissao
        return {"tabela": _dados(await client.post("/dms/index-tables", json=corpo))}

    @mcp.tool()
    async def atualizar_tabela_indexacao_dms(
        id_tabela: int,
        descricao: str | None = None,
        id_pasta_omissao: int | None = None,
        limpar_pasta_omissao: bool = False,
    ) -> dict[str, Any]:
        """Muda a descrição ou a pasta por omissão de uma tabela de indexação
        (`PATCH /dms/index-tables/{id}`).

        Args:
            id_tabela: ID da tabela (de `listar_tabelas_indexacao_dms`).
            descricao: descrição nova.
            id_pasta_omissao: pasta por omissão nova.
            limpar_pasta_omissao: True retira a pasta por omissão.

        Returns:
            "tabela": a tabela atualizada.
        """
        corpo: dict[str, Any] = {}
        if descricao is not None:
            corpo["description"] = descricao
        if limpar_pasta_omissao:
            corpo["default_folder_id"] = None
        elif id_pasta_omissao is not None:
            corpo["default_folder_id"] = id_pasta_omissao
        if not corpo:
            raise ValueError("Indica descricao, id_pasta_omissao ou limpar_pasta_omissao.")
        response = await client.patch(f"/dms/index-tables/{id_tabela}", json=corpo)
        return {"tabela": _dados(response)}

    async def eliminar_tabela_indexacao_dms(
        id_tabela: int, forcar: bool = False, confirm: bool = False
    ) -> dict[str, Any]:
        """Elimina uma tabela de indexação e os valores nela guardados
        (`DELETE /dms/index-tables/{id}`). Irreversível: por omissão
        (`confirm=False`) só simula.

        Args:
            id_tabela: ID da tabela (de `listar_tabelas_indexacao_dms`).
            forcar: True elimina mesmo com registos (perdem-se os valores).
            confirm: False (omissão) simula; True elimina.

        Returns:
            Simulação (com "registo_atual") ou {"eliminado": true}.
        """
        endpoint = f"/dms/index-tables/{id_tabela}"
        atual = await obter_ou_404(client, endpoint, f"A tabela de indexação {id_tabela} não existe.")
        return await executar_eliminacao(
            client,
            acao="eliminar_tabela_indexacao_dms",
            endpoint=endpoint,
            descricao=f"eliminar a tabela de indexação {id_tabela}",
            confirm=confirm,
            registo_atual=atual,
            corpo={"force": "1"} if forcar else None,
        )

    @mcp.tool()
    async def listar_campos_tabela_indexacao_dms(id_tabela: int) -> dict[str, Any]:
        """Campos de uma tabela de indexação (`GET
        /dms/index-tables/{id}/fields`).

        Args:
            id_tabela: ID da tabela (de `listar_tabelas_indexacao_dms`).

        Returns:
            "campos": lista de {"id", "label", "column" (chave a usar em
            `atualizar_registo_indexacao_ficheiro_dms`), "is_filter"}.
        """
        response = await client.get(f"/dms/index-tables/{id_tabela}/fields")
        return {"campos": _dados(response) or []}

    @mcp.tool()
    async def criar_campo_tabela_indexacao_dms(
        id_tabela: int, rotulo: str, filtro: bool | None = None
    ) -> dict[str, Any]:
        """Acrescenta um campo a uma tabela de indexação (`POST
        /dms/index-tables/{id}/fields`). O nome da coluna sai do rótulo.

        Args:
            id_tabela: ID da tabela (de `listar_tabelas_indexacao_dms`).
            rotulo: rótulo do campo (ex. "Número do contrato").
            filtro: True se o campo servir de filtro na pesquisa.

        Returns:
            "campo": o campo criado, com "id" e "column".
        """
        corpo: dict[str, Any] = {"label": rotulo}
        if filtro is not None:
            corpo["is_filter"] = filtro
        response = await client.post(f"/dms/index-tables/{id_tabela}/fields", json=corpo)
        return {"campo": _dados(response)}

    @mcp.tool()
    async def atualizar_campo_tabela_indexacao_dms(
        id_tabela: int, id_campo: int, rotulo: str | None = None, filtro: bool | None = None
    ) -> dict[str, Any]:
        """Muda o rótulo ou a marca de filtro de um campo de indexação (`PATCH
        /dms/index-tables/{id}/fields/{campo}`). Um rótulo que mude o nome da
        coluna renomeia-a.

        Args:
            id_tabela: ID da tabela (de `listar_tabelas_indexacao_dms`).
            id_campo: ID do campo (de `listar_campos_tabela_indexacao_dms`).
            rotulo: rótulo novo.
            filtro: True/False para usar ou não como filtro.

        Returns:
            "campo": o campo atualizado.
        """
        corpo = {k: v for k, v in {"label": rotulo, "is_filter": filtro}.items() if v is not None}
        if not corpo:
            raise ValueError("Indica rotulo ou filtro.")
        response = await client.patch(
            f"/dms/index-tables/{id_tabela}/fields/{id_campo}", json=corpo
        )
        return {"campo": _dados(response)}

    async def eliminar_campo_tabela_indexacao_dms(
        id_tabela: int, id_campo: int, forcar: bool = False, confirm: bool = False
    ) -> dict[str, Any]:
        """Elimina um campo de uma tabela de indexação, as zonas dos modelos
        que o leem e a coluna (`DELETE
        /dms/index-tables/{id}/fields/{campo}`). Irreversível: por omissão
        (`confirm=False`) só simula.

        Args:
            id_tabela: ID da tabela (de `listar_tabelas_indexacao_dms`).
            id_campo: ID do campo (de `listar_campos_tabela_indexacao_dms`).
            forcar: True elimina mesmo com valores (perdem-se).
            confirm: False (omissão) simula; True elimina.

        Returns:
            Simulação ou {"eliminado": true}.
        """
        return await executar_eliminacao(
            client,
            acao="eliminar_campo_tabela_indexacao_dms",
            endpoint=f"/dms/index-tables/{id_tabela}/fields/{id_campo}",
            descricao=f"eliminar o campo {id_campo} da tabela de indexação {id_tabela}",
            confirm=confirm,
            corpo={"force": "1"} if forcar else None,
        )

    @mcp.tool()
    async def listar_registos_tabela_indexacao_dms(
        id_tabela: int,
        data_inicio: str | None = None,
        data_fim: str | None = None,
        ids_colaboradores: list[int] | None = None,
        filtros_colunas: dict[str, str] | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Ficheiros arquivados numa tabela de indexação, com os valores de
        indexação (`GET /dms/index-tables/{id}/records`). Usa para procurar
        documentos indexados por um valor (ex. número de contrato).

        Args:
            id_tabela: ID da tabela (de `listar_tabelas_indexacao_dms`).
            data_inicio: ficheiros registados a partir deste dia, "AAAA-MM-DD".
            data_fim: ficheiros registados até este dia, "AAAA-MM-DD".
            ids_colaboradores: só ficheiros registados por estes colaboradores.
            filtros_colunas: texto procurado por coluna {coluna: texto}; só
                colunas marcadas como filtro ("is_filter" em
                `listar_campos_tabela_indexacao_dms`).
            limit: resultados por página.
            page: página, a partir de 1.

        Returns:
            "registos": lista de ficheiros com os valores; "pagina",
            "por_pagina", "tem_mais".

        Erros:
            422 se uma coluna de `filtros_colunas` não for de filtro.
        """
        params: dict[str, Any] = parametros_pagina(limit, page)
        if data_inicio is not None:
            validar_data_iso(data_inicio, "data_inicio")
            params["date_from"] = data_inicio
        if data_fim is not None:
            validar_data_iso(data_fim, "data_fim")
            params["date_to"] = data_fim
        if ids_colaboradores:
            params["employee_ids[]"] = ids_colaboradores
        for coluna, texto in (filtros_colunas or {}).items():
            params[f"filter[{coluna}]"] = texto
        response = await client.get(f"/dms/index-tables/{id_tabela}/records", params=params)
        return _pagina(response, "registos")

    # ------------------------------------------------------------------
    # Modelos de leitura
    # ------------------------------------------------------------------

    @mcp.tool()
    async def listar_modelos_leitura_dms(
        id_tabela: int | None = None,
        ativo: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Modelos de leitura da gestão documental: zonas de uma página que
        se leem por OCR para preencher uma tabela de indexação (`GET
        /dms/templates`).

        Args:
            id_tabela: só modelos desta tabela de indexação.
            ativo: True só ativos, False só inativos.
            limit: resultados por página.
            page: página, a partir de 1.

        Returns:
            "modelos": lista de {"id", "table_id", "name", "is_active"};
            "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = parametros_pagina(limit, page)
        if id_tabela is not None:
            params["table_id"] = id_tabela
        if ativo is not None:
            params["is_active"] = "1" if ativo else "0"
        return _pagina(await client.get("/dms/templates", params=params), "modelos")

    @mcp.tool()
    async def obter_modelo_leitura_dms(
        id_modelo: int, incluir: str | None = None
    ) -> dict[str, Any]:
        """Um modelo de leitura da gestão documental (`GET /dms/templates/{id}`).

        Args:
            id_modelo: ID do modelo (de `listar_modelos_leitura_dms`).
            incluir: relações separadas por vírgulas: "zones", "table",
                "table.fields".

        Returns:
            "modelo": {"id", "table_id", "name", "is_active"} e as relações.
        """
        params = {"include": incluir} if incluir else None
        response = await client.get(f"/dms/templates/{id_modelo}", params=params)
        return {"modelo": _dados(response)}

    @mcp.tool()
    async def criar_modelo_leitura_dms(
        id_tabela: int, nome: str, ativo: bool | None = None
    ) -> dict[str, Any]:
        """Cria um modelo de leitura para uma tabela de indexação (`POST
        /dms/templates`). Depois define as zonas com
        `atualizar_zona_modelo_leitura_dms`.

        Args:
            id_tabela: ID da tabela de indexação (de `listar_tabelas_indexacao_dms`).
            nome: nome do modelo.
            ativo: False cria-o inativo (omissão ativo).

        Returns:
            "modelo": o modelo criado, com "id".
        """
        corpo: dict[str, Any] = {"table_id": id_tabela, "name": nome}
        if ativo is not None:
            corpo["is_active"] = ativo
        return {"modelo": _dados(await client.post("/dms/templates", json=corpo))}

    @mcp.tool()
    async def atualizar_modelo_leitura_dms(
        id_modelo: int, nome: str | None = None, ativo: bool | None = None
    ) -> dict[str, Any]:
        """Muda o nome ou o estado de um modelo de leitura (`PATCH
        /dms/templates/{id}`). Para deixar de o usar sem o apagar, passa
        `ativo=False`.

        Args:
            id_modelo: ID do modelo (de `listar_modelos_leitura_dms`).
            nome: nome novo.
            ativo: True ativa, False desativa.

        Returns:
            "modelo": o modelo atualizado.
        """
        corpo = {k: v for k, v in {"name": nome, "is_active": ativo}.items() if v is not None}
        if not corpo:
            raise ValueError("Indica nome ou ativo.")
        response = await client.patch(f"/dms/templates/{id_modelo}", json=corpo)
        return {"modelo": _dados(response)}

    async def eliminar_modelo_leitura_dms(id_modelo: int, confirm: bool = False) -> dict[str, Any]:
        """Elimina um modelo de leitura e as suas zonas (`DELETE
        /dms/templates/{id}`). Para só deixar de o usar, prefere
        `atualizar_modelo_leitura_dms` com `ativo=False`. Por omissão
        (`confirm=False`) só simula.

        Args:
            id_modelo: ID do modelo (de `listar_modelos_leitura_dms`).
            confirm: False (omissão) simula; True elimina.

        Returns:
            Simulação (com "registo_atual") ou {"eliminado": true}.
        """
        endpoint = f"/dms/templates/{id_modelo}"
        atual = await obter_ou_404(client, endpoint, f"O modelo de leitura {id_modelo} não existe.")
        return await executar_eliminacao(
            client,
            acao="eliminar_modelo_leitura_dms",
            endpoint=endpoint,
            descricao=f"eliminar o modelo de leitura {id_modelo}",
            confirm=confirm,
            registo_atual=atual,
        )

    @mcp.tool()
    async def listar_zonas_modelo_leitura_dms(id_modelo: int) -> dict[str, Any]:
        """Zonas de um modelo de leitura, com o campo de indexação de cada uma
        (`GET /dms/templates/{id}/zones`).

        Args:
            id_modelo: ID do modelo (de `listar_modelos_leitura_dms`).

        Returns:
            "zonas": lista de {"field_id", "x", "y", "width", "height",
            "page", "is_active", "field"}.
        """
        return {"zonas": _dados(await client.get(f"/dms/templates/{id_modelo}/zones")) or []}

    @mcp.tool()
    async def atualizar_zona_modelo_leitura_dms(
        id_modelo: int,
        id_campo: int,
        x: int,
        y: int,
        largura: int,
        altura: int,
        pagina: int | None = None,
        ativa: bool | None = None,
    ) -> dict[str, Any]:
        """Cria ou substitui a zona lida para um campo de indexação num modelo
        de leitura (`PUT /dms/templates/{id}/zones/{campo}`). As medidas são
        em píxeis da imagem da página (ver `obter_pagina_ficheiro_dms`).

        Args:
            id_modelo: ID do modelo (de `listar_modelos_leitura_dms`).
            id_campo: ID do campo da tabela do modelo (de
                `listar_campos_tabela_indexacao_dms`).
            x: distância à esquerda.
            y: distância ao topo.
            largura: largura da zona.
            altura: altura da zona.
            pagina: página lida (omissão 1).
            ativa: False grava a zona sem a ler (omissão ativa).

        Returns:
            "zona": a zona gravada.
        """
        corpo: dict[str, Any] = {"x": x, "y": y, "width": largura, "height": altura}
        if pagina is not None:
            corpo["page"] = pagina
        if ativa is not None:
            corpo["is_active"] = ativa
        response = await client.put(f"/dms/templates/{id_modelo}/zones/{id_campo}", json=corpo)
        return {"zona": _dados(response)}

    async def eliminar_zona_modelo_leitura_dms(
        id_modelo: int, id_campo: int, confirm: bool = False
    ) -> dict[str, Any]:
        """Retira de um modelo de leitura a zona de um campo (`DELETE
        /dms/templates/{id}/zones/{campo}`). Por omissão (`confirm=False`)
        só simula.

        Args:
            id_modelo: ID do modelo (de `listar_modelos_leitura_dms`).
            id_campo: ID do campo da zona (de `listar_zonas_modelo_leitura_dms`).
            confirm: False (omissão) simula; True elimina.

        Returns:
            Simulação ou {"eliminado": true}.
        """
        return await executar_eliminacao(
            client,
            acao="eliminar_zona_modelo_leitura_dms",
            endpoint=f"/dms/templates/{id_modelo}/zones/{id_campo}",
            descricao=f"retirar a zona do campo {id_campo} do modelo {id_modelo}",
            confirm=confirm,
        )

    # ------------------------------------------------------------------
    # Regras de documentos
    # ------------------------------------------------------------------

    @mcp.tool()
    async def listar_regras_documento_dms(
        tipo_origem: str | None = None,
        tipo_destino: str | None = None,
        id_fornecedor: int | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> dict[str, Any]:
        """Regras que dizem que documento de compra se cria a partir de cada
        tipo de documento recebido, por fornecedor, e onde se arquiva (`GET
        /dms/document-rules`).

        Args:
            tipo_origem: tipo SAF-T do documento recebido (ex. "FT", "FR").
            tipo_destino: tipo do documento de compra (ex. "FAF").
            id_fornecedor: ID interno do fornecedor; -1 para as regras de
                qualquer fornecedor.
            limit: resultados por página.
            page: página, a partir de 1.

        Returns:
            "regras": lista de {"source_type", "target_type",
            "target_type_name", "supplier_id", "supplier_name",
            "accounting_article", "expense_type", "series", "cost_center",
            "folder_id", "folder_path"}; "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = parametros_pagina(limit, page)
        campos = {"source_type": tipo_origem, "target_type": tipo_destino, "supplier_id": id_fornecedor}
        params.update({k: v for k, v in campos.items() if v is not None})
        return _pagina(await client.get("/dms/document-rules", params=params), "regras")

    @mcp.tool()
    async def obter_regra_documento_dms(
        id_fornecedor: int, tipo_origem: str | None = None, tipo_destino: str | None = None
    ) -> dict[str, Any]:
        """A regra de documentos que se aplica a um documento recebido de um
        fornecedor (`GET /dms/document-rules/match`): a do fornecedor, senão
        a de qualquer fornecedor, senão a de origem indefinida.

        Args:
            id_fornecedor: ID interno do fornecedor; -1 para qualquer.
            tipo_origem: tipo SAF-T do documento recebido (ex. "FT").
            tipo_destino: tipo do documento de compra; omitido, a primeira
                regra do tipo de origem.

        Returns:
            "regra": a regra, com "folder_accessible".

        Erros:
            404 se nenhuma regra se aplicar.
        """
        params: dict[str, Any] = {"supplier_id": id_fornecedor}
        if tipo_origem is not None:
            params["source_type"] = tipo_origem
        if tipo_destino is not None:
            params["target_type"] = tipo_destino
        return {"regra": _dados(await client.get("/dms/document-rules/match", params=params))}

    @mcp.tool()
    async def criar_regra_documento_dms(
        tipo_destino: str,
        tipo_origem: str | None = None,
        id_fornecedor: int | None = None,
        artigo_contabilistico: str | None = None,
        tipo_despesa: Literal[1, 2] | None = None,
        serie: int | None = None,
        centro_custo: str | None = None,
        id_pasta: int | None = None,
    ) -> dict[str, Any]:
        """Cria uma regra de documentos da gestão documental (`POST
        /dms/document-rules`). Só pode haver uma regra por tipo de origem e
        fornecedor.

        Args:
            tipo_destino: tipo do documento de compra a criar (ex. "FAF").
            tipo_origem: tipo SAF-T recebido ("FT", "FS", "FR", "ND", "NC",
                "VD", "TV", "AA", "DA"); omitido, a regra de origem
                indefinida.
            id_fornecedor: ID interno do fornecedor; omitido ou -1, qualquer.
            artigo_contabilistico: artigo usado nas linhas.
            tipo_despesa: 1 ou 2.
            serie: série do documento.
            centro_custo: código do centro de custo.
            id_pasta: pasta onde se arquiva (de `listar_pastas_dms`).

        Returns:
            "regra": a regra criada.
        """
        campos = {
            "target_type": tipo_destino,
            "source_type": tipo_origem,
            "supplier_id": id_fornecedor,
            "accounting_article": artigo_contabilistico,
            "expense_type": tipo_despesa,
            "series": serie,
            "cost_center": centro_custo,
            "folder_id": id_pasta,
        }
        corpo = {k: v for k, v in campos.items() if v is not None}
        return {"regra": _dados(await client.post("/dms/document-rules", json=corpo))}

    def _caminho_regra(tipo_origem: str | None, tipo_destino: str, id_fornecedor: int) -> str:
        return f"/dms/document-rules/{tipo_origem or '-'}/{tipo_destino}/{id_fornecedor}"

    @mcp.tool()
    async def atualizar_regra_documento_dms(
        tipo_destino: str,
        id_fornecedor: int,
        tipo_origem: str | None = None,
        valores: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Muda as definições de uma regra de documentos (`PATCH
        /dms/document-rules/{origem}/{destino}/{fornecedor}`).

        Args:
            tipo_destino: tipo do documento de compra da regra (ex. "FAF").
            id_fornecedor: ID interno do fornecedor da regra; -1 para qualquer.
            tipo_origem: tipo SAF-T de origem; omitido, a regra de origem
                indefinida.
            valores: campos a mudar: "accounting_article", "expense_type" (1
                ou 2), "series", "cost_center", "folder_id"; null limpa.

        Returns:
            "regra": a regra atualizada.

        Erros:
            404 se a regra não existir.
        """
        permitidos = {"accounting_article", "expense_type", "series", "cost_center", "folder_id"}
        if not valores:
            raise ValueError(f"Indica em valores pelo menos um de {sorted(permitidos)}.")
        desconhecidos = sorted(set(valores) - permitidos)
        if desconhecidos:
            raise ValueError(f"Campos não aceites em valores: {desconhecidos}.")
        response = await client.patch(
            _caminho_regra(tipo_origem, tipo_destino, id_fornecedor), json=valores
        )
        return {"regra": _dados(response)}

    async def eliminar_regra_documento_dms(
        tipo_destino: str,
        id_fornecedor: int,
        tipo_origem: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Elimina uma regra de documentos (`DELETE
        /dms/document-rules/{origem}/{destino}/{fornecedor}`). Por omissão
        (`confirm=False`) só simula.

        Args:
            tipo_destino: tipo do documento de compra da regra (ex. "FAF").
            id_fornecedor: ID interno do fornecedor da regra; -1 para qualquer.
            tipo_origem: tipo SAF-T de origem; omitido, a regra de origem
                indefinida.
            confirm: False (omissão) simula; True elimina.

        Returns:
            Simulação ou {"eliminado": true}.

        Erros:
            404 se a regra não existir.
        """
        return await executar_eliminacao(
            client,
            acao="eliminar_regra_documento_dms",
            endpoint=_caminho_regra(tipo_origem, tipo_destino, id_fornecedor),
            descricao=f"eliminar a regra {tipo_origem or '-'} -> {tipo_destino} do fornecedor "
            f"{id_fornecedor}",
            confirm=confirm,
        )

    registar_tools_eliminacao(
        mcp,
        client,
        eliminar_ficheiros_dms_lixo,
        remover_aprovacao_ficheiro_dms,
        eliminar_pasta_dms,
        eliminar_tabela_indexacao_dms,
        eliminar_campo_tabela_indexacao_dms,
        eliminar_modelo_leitura_dms,
        eliminar_zona_modelo_leitura_dms,
        eliminar_regra_documento_dms,
    )
