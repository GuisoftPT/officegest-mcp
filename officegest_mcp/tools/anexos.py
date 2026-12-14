"""Tools MCP para os anexos (`attachments`) e as suas categorias.
"""

from __future__ import annotations

import base64
from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import simular_escrita


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_anexos(
        id_entidade: int | None = None,
        tipo_entidade: str | None = None,
        id_artigo: str | None = None,
        limit: int | None = None,
        page: int | None = None,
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
                Cliente (valor garantido); outros tipos podem existir.
            id_artigo: só anexos ligados a este artigo (campo "id" de
                `procurar_artigos`/`obter_artigo`).
            limit: máximo de resultados por página.
            page: número da página, a partir de 1.

        Returns:
            "anexos": lista de {"id" (ID interno do anexo, para
            `atualizar_anexo`), "description", "show_name" (nome do
            ficheiro), "file_type", "entity_id", "entity_type",
            "article_id", "category_id", "is_public", "url" (link para
            descarregar)}. "pagina", "por_pagina", "tem_mais".
        """
        params: dict[str, Any] = {}
        if id_entidade is not None:
            params["entity_id"] = id_entidade
        if tipo_entidade is not None:
            params["entity_type"] = tipo_entidade
        if id_artigo is not None:
            params["article_id"] = id_artigo
        if limit is not None:
            params["limit"] = limit
        if page is not None:
            params["page"] = page

        response = await client.get("/attachments", params=params)
        meta = response.get("meta", {})
        return {
            "anexos": response.get("data", []),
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
        publico: bool | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Faz upload de um ficheiro como anexo geral do Officegest,
        opcionalmente ligado a uma entidade (ex. cliente) ou a um artigo
        (`POST /attachments`). Para anexar a um processo de oficina,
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
                Cliente (valor garantido).
            id_artigo: ID do artigo a que o anexo fica ligado (campo "id"
                de `procurar_artigos`).
            id_categoria: ID da categoria do anexo (campo "id" de
                `listar_categorias_anexo`).
            publico: True público, False privado (campo "is_public"); a
                tool converte para o formato da API. Omitido, fica o
                valor por omissão do Officegest (normalmente público).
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
        return (response or {}).get("data", {})

    @mcp.tool()
    async def atualizar_anexo(
        id_anexo: int,
        descricao: str | None = None,
        id_categoria: int | None = None,
        id_entidade: int | None = None,
        tipo_entidade: str | None = None,
        publico: bool | None = None,
    ) -> dict[str, Any]:
        """Altera os metadados de um anexo geral — descrição, categoria,
        entidade ligada, público/privado (`PATCH /attachments/{id}`); só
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
                Cliente).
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
        if publico is not None:
            dados["is_public"] = publico

        response = await client.patch(f"/attachments/{id_anexo}", json=dados)
        return (response or {}).get("data", {})

    @mcp.tool()
    async def listar_categorias_anexo() -> dict[str, Any]:
        """Lista as categorias de anexo configuradas (`GET
        /attachments/categories`), para classificar anexos em
        `criar_anexo`/`atualizar_anexo`. Consulta-a antes de criar uma
        categoria nova, para não duplicar.

        Returns:
            Objeto com "categorias": lista de {"id" (usa isto em
            criar_anexo/atualizar_anexo), "name", "is_active"}.
        """
        response = await client.get("/attachments/categories")
        return {"categorias": response.get("data", [])}

    @mcp.tool()
    async def criar_categoria_anexo(nome: str) -> dict[str, Any]:
        """Cria uma categoria de anexo (`POST /attachments/categories`).
        A API não impede nomes repetidos: verifica primeiro em
        `listar_categorias_anexo` se já existe. Para renomear, usa
        `atualizar_categoria_anexo`.

        Args:
            nome: nome da categoria (único campo obrigatório).

        Returns:
            A categoria criada: {"id", "name", "is_active"}.
        """
        response = await client.post("/attachments/categories", json={"name": nome})
        return (response or {}).get("data", {})

    @mcp.tool()
    async def atualizar_categoria_anexo(id_categoria: int, nome: str) -> dict[str, Any]:
        """Renomeia uma categoria de anexo (`PATCH
        /attachments/categories/{id}`).

        Args:
            id_categoria: ID interno da categoria (campo "id" de
                `listar_categorias_anexo`).
            nome: novo nome da categoria.

        Returns:
            A categoria atualizada: {"id", "name", "is_active"}.
        """
        response = await client.patch(
            f"/attachments/categories/{id_categoria}", json={"name": nome}
        )
        return (response or {}).get("data", {})
