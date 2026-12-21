"""Tools MCP para os anexos (`attachments`) e as suas categorias.
"""

from __future__ import annotations

import base64
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import simular_escrita, validar_data_iso


def _sem_link_se_privado(anexo: Any) -> Any:
    """Os anexos privados seguem sem o link de download."""
    if isinstance(anexo, dict) and anexo.get("is_public") in (False, 0, "0", "F"):
        return {k: v for k, v in anexo.items() if k != "url"}
    return anexo


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_anexos(
        id_entidade: int | None = None,
        tipo_entidade: str | None = None,
        id_artigo: str | None = None,
        tipo_documento: str | None = None,
        numero_documento: int | None = None,
        matricula: str | None = None,
        id_categoria: int | None = None,
        id_anexo: int | None = None,
        incluir_privados: bool | None = None,
        limit: int | None = None,
        page: int | None = None,
        descricao: str | None = None,
        tipo_ficheiro: str | None = None,
        origem: Literal["email", "ftp", "upload"] | None = None,
        criado_desde: str | None = None,
        criado_ate: str | None = None,
    ) -> dict[str, Any]:
        """Lista os anexos gerais (ficheiros, imagens, documentos) do
        Officegest, opcionalmente só os ligados a uma entidade ou artigo
        (`GET /attachments`). Os anexos de processos de oficina são à
        parte: usa `listar_anexos_processo`. Não há tool para obter um
        anexo isolado; usa esta lista.

        Args:
            id_entidade: só anexos ligados à entidade com este ID interno
                (ex. campo "id" de `procurar_clientes`); indica também
                `tipo_entidade`.
            tipo_entidade: tipo da entidade de `id_entidade`: "C" =
                cliente, "F" = fornecedor.
            id_artigo: só anexos ligados a este artigo (campo "id" de
                `procurar_artigos`/`obter_artigo`).
            tipo_documento: só anexos ligados a documentos deste tipo (ex.
                "FAF"); com `numero_documento`, os de um documento.
            numero_documento: número interno do documento (ex.
                "numero_documento" de `criar_documento_compra`).
            matricula: só anexos ligados a esta viatura.
            id_categoria: só anexos desta categoria.
            id_anexo: só o anexo com este ID.
            incluir_privados: True inclui os anexos privados; sem ele, a
                API só devolve os públicos.
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.
            descricao: só anexos cuja descrição contém este texto.
            tipo_ficheiro: só anexos cujo tipo MIME contém este texto (ex.
                "pdf", "image/").
            origem: como o anexo chegou: "email", "ftp" ou "upload".
            criado_desde: só anexos registados nesta data ou depois,
                "AAAA-MM-DD".
            criado_ate: só anexos registados nesta data ou antes,
                "AAAA-MM-DD".

        Returns:
            "anexos": lista de {"id" (ID interno do anexo, para
            `atualizar_anexo`), "description", "show_name" (nome do
            ficheiro), "file_type", "entity_id", "entity_type",
            "document_type", "document_number", "plate", "article_id",
            "category_id", "is_public", "url" (link para descarregar; só
            nos anexos públicos)}. "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if id_entidade is not None:
            params["entity_id"] = id_entidade
        if tipo_entidade is not None:
            params["entity_type"] = tipo_entidade
        if id_artigo is not None:
            params["article_id"] = id_artigo
        if tipo_documento is not None:
            params["document_type"] = tipo_documento
        if numero_documento is not None:
            params["document_number"] = numero_documento
        if matricula is not None:
            params["plate"] = matricula
        if id_categoria is not None:
            params["category_id"] = id_categoria
        if id_anexo is not None:
            params["id"] = id_anexo
        if incluir_privados is not None:
            params["include_private"] = 1 if incluir_privados else 0
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page
        if descricao is not None:
            params["filter[description][ct]"] = descricao
        if tipo_ficheiro is not None:
            params["filter[file_type][ct]"] = tipo_ficheiro
        if origem is not None:
            params["origin"] = origem
        if criado_desde is not None:
            validar_data_iso(criado_desde, "criado_desde")
            params["filter[created_at][gte]"] = criado_desde
        if criado_ate is not None:
            validar_data_iso(criado_ate, "criado_ate")
            params["filter[created_at][lte]"] = criado_ate

        response = await client.get("/attachments", params=params)
        meta = response.get("meta", {})
        return {
            "anexos": [_sem_link_se_privado(a) for a in response.get("data", [])],
            "pagina": meta.get("current_page"),
            "por_pagina": meta.get("per_page"),
            "tem_mais": meta.get("has_more"),
        }

    @mcp.tool()
    async def criar_anexo(
        conteudo_base64: str,
        nome_ficheiro: str,
        descricao: str,
        tipo_mime: str | None = None,
        id_entidade: int | None = None,
        tipo_entidade: str | None = None,
        id_artigo: str | None = None,
        id_categoria: int | None = None,
        tipo_documento: str | None = None,
        numero_documento: int | None = None,
        matricula: str | None = None,
        publico: bool | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Faz upload de um ficheiro como anexo geral do Officegest,
        opcionalmente ligado a uma entidade (ex. cliente ou fornecedor), a
        um documento (ex. uma fatura de fornecedor), a uma viatura ou a um
        artigo (`POST /attachments`). Para anexar a um processo de oficina,
        usa `criar_anexo_processo`.

        O envio é multipart: passa o conteúdo em base64 e a tool faz a
        conversão. Só o ficheiro e a descrição são obrigatórios; sem
        entidade nem artigo, o anexo fica solto. A API não elimina anexos
        nem substitui o ficheiro (só altera os dados com `atualizar_anexo`):
        por omissão (`confirm=False`) só simula; mostra o ficheiro e a
        ligação ao utilizador e só depois repete com `confirm=True`.

        A API não verifica se a entidade, o artigo ou a categoria
        existem, nem exige `tipo_entidade` junto com `id_entidade`:
        confirma os IDs antes e indica sempre os dois campos da entidade
        juntos, senão a ligação fica incompleta e não aparece nos filtros
        de `listar_anexos`.

        Args:
            conteudo_base64: conteúdo do ficheiro em base64, sem prefixo
                "data:...;base64,".
            nome_ficheiro: nome do ficheiro com extensão (ex.
                "fatura.pdf"); aparece como "show_name".
            descricao: descrição do anexo; obrigatória e não vazia.
            tipo_mime: tipo do ficheiro (ex. "application/pdf"); omissão
                "application/octet-stream".
            id_entidade: ID interno da entidade a que o anexo fica ligado
                (ex. campo "id" de `procurar_clientes`). Indica sempre
                também `tipo_entidade`.
            tipo_entidade: tipo da entidade de `id_entidade`: "C" =
                cliente, "F" = fornecedor.
            id_artigo: ID do artigo a que o anexo fica ligado (campo "id"
                de `procurar_artigos`).
            id_categoria: ID da categoria do anexo (campo "id" de
                `listar_categorias_anexo`).
            tipo_documento: tipo do documento a que o anexo fica ligado
                (ex. "FAF"); indica também `numero_documento`.
            numero_documento: número interno do documento (ex.
                "numero_documento" de `criar_documento_compra`).
            matricula: matrícula da viatura a que o anexo fica ligado.
            publico: True público, False privado (campo "is_public"); a
                tool converte para o formato da API. Omitido, fica
                público. Para confirmar um anexo privado depois do envio,
                usa `listar_anexos` com `incluir_privados=True` e o
                documento.
            confirm: `False` (omissão) só simula; `True` envia o ficheiro.

        Returns:
            Simulação: "simulacao", "aviso" e "pedido" (os campos do
            formulário e, em "ficheiro", nome, tipo e tamanho em bytes, sem
            o conteúdo). Com `confirm=True`: o anexo criado, no formato de
            `listar_anexos`, incluindo o "id". Na resposta de criação os IDs
            (ex. "entity_id") vêm como texto; compara pelo valor, não pelo
            tipo.

        Erros:
            `ValueError` se `conteudo_base64` não for base64 válido. 422
            se faltar a descrição.
        """
        try:
            conteudo = base64.b64decode(conteudo_base64, validate=True)
        except Exception as exc:
            raise ValueError(
                f"conteudo_base64 não é base64 válido: {exc}"
            ) from exc

        data: dict[str, Any] = {"description": descricao}
        if id_entidade is not None:
            data["entity_id"] = id_entidade
        if tipo_entidade is not None:
            data["entity_type"] = tipo_entidade
        if id_artigo is not None:
            data["article_id"] = id_artigo
        if id_categoria is not None:
            data["category_id"] = id_categoria
        if tipo_documento is not None:
            data["document_type"] = tipo_documento
        if numero_documento is not None:
            data["document_number"] = numero_documento
        if matricula is not None:
            data["plate"] = matricula
        if publico is not None:
            data["is_public"] = "1" if publico else "0"

        tipo = tipo_mime or "application/octet-stream"
        if not confirm:
            return simular_escrita(
                f"anexar o ficheiro '{nome_ficheiro}' ({len(conteudo)} bytes)",
                "POST",
                "/attachments",
                {
                    **data,
                    "ficheiro": {"nome": nome_ficheiro, "tipo": tipo, "bytes": len(conteudo)},
                },
            )
        files = {"file": (nome_ficheiro, conteudo, tipo)}
        response = await client.post("/attachments", data=data, files=files)
        return _sem_link_se_privado((response or {}).get("data", {}))

    @mcp.tool()
    async def atualizar_anexo(
        id_anexo: int,
        descricao: str | None = None,
        id_categoria: int | None = None,
        id_entidade: int | None = None,
        tipo_entidade: str | None = None,
        tipo_documento: str | None = None,
        numero_documento: int | None = None,
        matricula: str | None = None,
        publico: bool | None = None,
    ) -> dict[str, Any]:
        """Altera os metadados de um anexo geral — descrição, categoria,
        entidade, documento ou viatura ligados, público/privado (`PATCH
        /attachments/{id}`); só
        os campos indicados mudam. Não substitui o ficheiro. Para ver o
        estado atual, usa `listar_anexos` (não há leitura de um anexo
        isolado).

        Args:
            id_anexo: ID interno do anexo (campo "id" de `listar_anexos`).
            descricao: nova descrição.
            id_categoria: ID da nova categoria (campo "id" de
                `listar_categorias_anexo`).
            id_entidade: ID interno da nova entidade ligada (ex. campo
                "id" de `procurar_clientes`); indica também
                `tipo_entidade`.
            tipo_entidade: tipo da entidade de `id_entidade` ("C" =
                cliente, "F" = fornecedor).
            tipo_documento: tipo do documento ligado (ex. "FAF").
            numero_documento: número interno do documento ligado.
            matricula: matrícula da viatura ligada.
            publico: True público, False privado (campo "is_public").

        Returns:
            O anexo atualizado, no formato de `listar_anexos`.
        """
        dados: dict[str, Any] = {}
        if descricao is not None:
            dados["description"] = descricao
        if id_categoria is not None:
            dados["category_id"] = id_categoria
        if id_entidade is not None:
            dados["entity_id"] = id_entidade
        if tipo_entidade is not None:
            dados["entity_type"] = tipo_entidade
        if tipo_documento is not None:
            dados["document_type"] = tipo_documento
        if numero_documento is not None:
            dados["document_number"] = numero_documento
        if matricula is not None:
            dados["plate"] = matricula
        if publico is not None:
            dados["is_public"] = publico

        response = await client.patch(f"/attachments/{id_anexo}", json=dados)
        return _sem_link_se_privado((response or {}).get("data", {}))

    @mcp.tool()
    async def listar_categorias_anexo(
        incluir_privadas: bool | None = None,
        ativas: bool | None = None,
        com_contagem: bool | None = None,
    ) -> dict[str, Any]:
        """Lista as categorias de anexo configuradas (`GET
        /attachments/categories`), para classificar anexos em
        `criar_anexo`/`atualizar_anexo`. Consulta-a antes de criar uma
        categoria nova, para não duplicar.

        Args:
            incluir_privadas: True inclui as categorias privadas; sem ele, a
                API só devolve as públicas.
            ativas: True só as ativas; False só as inativas.
            com_contagem: True acrescenta "attachments_count" (número de
                anexos de cada categoria).

        Returns:
            Objeto com "categorias": lista de {"id" (usa isto em
            criar_anexo/atualizar_anexo), "name", "is_active",
            "attachments_count" (com `com_contagem`)}.
        """
        params: dict[str, Any] = {}
        if incluir_privadas is not None:
            params["include_private"] = 1 if incluir_privadas else 0
        if ativas is not None:
            params["is_active"] = 1 if ativas else 0
        if com_contagem is not None:
            params["get_counts"] = 1 if com_contagem else 0
        response = await client.get("/attachments/categories", params=params)
        return {"categorias": response.get("data", [])}

    @mcp.tool()
    async def criar_categoria_anexo(nome: str, ativa: bool | None = None) -> dict[str, Any]:
        """Cria uma categoria de anexo (`POST /attachments/categories`).
        A API não impede nomes repetidos: verifica primeiro em
        `listar_categorias_anexo` se já existe. Para renomear, usa
        `atualizar_categoria_anexo`.

        Args:
            nome: nome da categoria (único campo obrigatório).
            ativa: False cria-a inativa; omitido, fica ativa.

        Returns:
            A categoria criada: {"id", "name", "is_active"}.
        """
        dados: dict[str, Any] = {"name": nome}
        if ativa is not None:
            dados["is_active"] = ativa
        response = await client.post("/attachments/categories", json=dados)
        return (response or {}).get("data", {})

    @mcp.tool()
    async def atualizar_categoria_anexo(
        id_categoria: int, nome: str | None = None, ativa: bool | None = None
    ) -> dict[str, Any]:
        """Renomeia, ativa ou desativa uma categoria de anexo (`PATCH
        /attachments/categories/{id}`); só os campos indicados mudam.

        Args:
            id_categoria: ID interno da categoria (campo "id" de
                `listar_categorias_anexo`).
            nome: novo nome da categoria.
            ativa: True ativa, False desativa a categoria.

        Returns:
            A categoria atualizada: {"id", "name", "is_active"}.
        """
        dados: dict[str, Any] = {}
        if nome is not None:
            dados["name"] = nome
        if ativa is not None:
            dados["is_active"] = ativa
        if not dados:
            raise ValueError("Indica pelo menos `nome` ou `ativa`.")
        response = await client.patch(f"/attachments/categories/{id_categoria}", json=dados)
        return (response or {}).get("data", {})
