"""Modelos Pydantic usados na validação dos pedidos de artigos (`stocks`).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class Artigo(BaseModel):
    """Artigo tal como devolvido por GET /stocks/articles/search (campos
    compactos) ou GET /stocks/articles/{id} (campos completos, incl.
    preços e stock_quantity)."""

    model_config = ConfigDict(extra="allow")

    id: str
    description: str | None = None
    article_type: str | None = None
    active: bool | None = None
    barcode: str | None = None
    use_lots: bool | None = None
    cost_price: float | None = None
    selling_price: float | None = None
    stock_quantity: float | None = None
    measurement_unit_id: str | None = None
    vat_id: str | None = None


class ArtigoNovo(BaseModel):
    """Dados para criar um artigo (POST /stocks/articles).

    Campos obrigatórios confirmados por teste real: `id` (a própria
    referência do artigo — ao contrário de Cliente/Fornecedor, não é
    atribuído automaticamente pelo Officegest, tem de ser escolhido por
    quem cria), `description`, `article_type`, `vat_id`,
    `measurement_unit_id`. Valores confirmados como aceites (não
    exaustivo): article_type="N", vat_id="N", measurement_unit_id="UN".
    Não validado localmente — a API já valida estes códigos no servidor.
    """

    model_config = ConfigDict(extra="allow")

    id: str
    description: str
    article_type: str
    vat_id: str
    measurement_unit_id: str
