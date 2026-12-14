"""Tools MCP para o catálogo TecDoc (módulo TECDOC) da API v2.

Implementadas a partir da especificação OpenAPI pública (o módulo não está
ativo no tenant de testes: as rotas dão 403 sem ele).

- `procurar_equivalentes_tecdoc`: `GET /stocks/tecdoc/equivalents`
  (`reference` obrigatório; sem credenciais TecDoc devolve lista vazia com
  `meta.tecdoc_configured = false`).
- `obter_artigos_tecdoc`: `GET /stocks/tecdoc/articles` (`ids` é um array
  na query: envia-se como `ids[]`; um ID desconhecido no lote faz a API
  devolver uma lista vazia para todos).

Sem paginação em nenhuma das duas.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def procurar_equivalentes_tecdoc(referencia: str) -> dict[str, Any]:
        """Artigos que o catálogo TecDoc considera equivalentes a uma
        referência, com o código do artigo no Officegest quando já existe
        (`GET /stocks/tecdoc/equivalents`). Para os equivalentes registados
        na ficha do artigo no Officegest, usa `listar_equivalentes_artigo`;
        para nome, marca, códigos de barras e imagem de cada equivalente,
        `obter_artigos_tecdoc` com os "article_id" devolvidos.

        Exige o módulo TecDoc; sem ele a API dá 403. Sem credenciais TecDoc
        configuradas, devolve "equivalentes": [] e "tecdoc_configurado":
        false (não quer dizer que não haja equivalentes).

        Args:
            referencia: referência do artigo a procurar no catálogo, ex.
                "ABC123"; os espaços são ignorados.

        Returns:
            "equivalentes": lista com article_number, article_id (ID TecDoc),
            article_name, brand_name, brand_number e og_article_code
            (referência no Officegest, null se não existir). A própria
            referência não aparece: "referencia_article_id" (ID TecDoc) e
            "referencia_codigo_artigo" (referência no Officegest, se existir).
            "tecdoc_configurado".

        Erros:
            403 sem o módulo TecDoc. 422 sem referência.
        """
        response = await client.get(
            "/stocks/tecdoc/equivalents", params={"reference": referencia}
        )
        meta = response.get("meta", {})
        return {
            "equivalentes": response.get("data", []),
            "referencia_article_id": meta.get("reference_article_id"),
            "referencia_codigo_artigo": meta.get("reference_article_code"),
            "tecdoc_configurado": meta.get("tecdoc_configured"),
        }

    @mcp.tool()
    async def obter_artigos_tecdoc(ids_tecdoc: list[str]) -> dict[str, Any]:
        """Nome, marca, códigos de barras e imagem de artigos do catálogo
        TecDoc pelos IDs TecDoc (`GET /stocks/tecdoc/articles`). Os IDs vêm
        de "article_id" de `procurar_equivalentes_tecdoc`. O catálogo
        responde ao lote inteiro: se um dos IDs não existir, a lista vem
        vazia para todos; nesse caso, pede os IDs um a um.

        Exige o módulo TecDoc; sem ele a API dá 403.

        Args:
            ids_tecdoc: IDs TecDoc dos artigos (texto), ex. ["9876543",
                "9876544"]; repetidos são ignorados.

        Returns:
            "artigos": lista com article_id, article_number, article_name,
            brand_name, brand_number, barcodes (lista) e image_url.

        Erros:
            403 sem o módulo TecDoc. 422 com a lista vazia ou um ID em branco.
        """
        if not ids_tecdoc:
            raise ValueError("Indica pelo menos um ID TecDoc em `ids_tecdoc`.")
        response = await client.get(
            "/stocks/tecdoc/articles", params={"ids[]": list(ids_tecdoc)}
        )
        return {"artigos": response.get("data", [])}
