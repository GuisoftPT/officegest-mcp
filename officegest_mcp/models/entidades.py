"""Modelos Pydantic usados na validação dos pedidos de clientes e outras
entidades (`entities`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator


def nif_pt_valido(nif: str) -> bool:
    """Valida um NIF português: 9 dígitos + dígito de controlo.

    Confirmado por teste real que a API Officegest NÃO valida isto no
    servidor (aceitou "111111111" sem erro ao criar um cliente) — por
    isso este MCP valida antes de enviar, só para tax_id de entidades
    portuguesas.
    """
    if not nif.isdigit() or len(nif) != 9:
        return False
    digits = [int(c) for c in nif]
    checksum = sum(d * w for d, w in zip(digits[:8], range(9, 1, -1), strict=True))
    remainder = checksum % 11
    check_digit = 0 if remainder < 2 else 11 - remainder
    return check_digit == digits[8]


class Cliente(BaseModel):
    """Cliente/Entidade tal como devolvido por GET /entities/customers e
    GET /entities/customers/search."""

    model_config = ConfigDict(extra="allow")

    id: int
    name: str
    tax_id: str | None = None
    address: str | None = None
    address2: str | None = None
    city: str | None = None
    postal_code: str | None = None
    country_code: str | None = None
    phone: str | None = None
    mobile_phone: str | None = None
    email: str | None = None
    active: bool | None = None
    # "E" empresa, "I" empresa em nome individual, "P" particular.
    type: str | None = None
    entity_type: str | None = None
    # Códigos configurados por empresa: podem ser números ou texto (ex. "a"). Um
    # tipo errado aqui faria falhar a pesquisa inteira por causa de um registo.
    vendor_code: int | str | None = None
    classification_code: int | str | None = None
    client_manager_id: int | None = None
    payment_method_id: int | None = None
    currency_id: str | None = None
    gdpr_allow_mailing: bool | None = None


class ClienteNovo(BaseModel):
    """Dados para criar um cliente (POST /entities/customers).

    Campos obrigatórios confirmados por teste real contra a API: só estes
    sete — nenhum outro (nem sequer `phone`) é exigido pelo servidor,
    apesar de integrações semelhantes assumirem que sim.
    """

    model_config = ConfigDict(extra="allow")

    name: str
    tax_id: str
    address: str
    postal_code: str
    city: str
    country_code: str
    type: Literal["E", "I", "P"]

    @model_validator(mode="after")
    def _validar_nif_portugues(self) -> ClienteNovo:
        if self.country_code == "PT" and not nif_pt_valido(self.tax_id):
            raise ValueError(
                f"NIF português inválido: '{self.tax_id}'. Tem de ter 9 "
                "dígitos com um dígito de controlo válido. A API "
                "Officegest não valida isto no servidor (confirmado por "
                "teste real), por isso este MCP recusa enviar antes de "
                "chegar lá. Para clientes estrangeiros, usa um "
                "country_code diferente de \"PT\" — nesse caso o NIF não "
                "é validado localmente."
            )
        return self


class Fornecedor(BaseModel):
    """Fornecedor tal como devolvido por GET /entities/suppliers e
    GET /entities/suppliers/{id}.

    É uma tabela separada da de Clientes (não a mesma entidade com uma
    flag de tipo). Sem campo `type`
    (Cliente tem "E"/"I"/"P") — aqui `entity_type` é sempre "F".
    """

    model_config = ConfigDict(extra="allow")

    id: int
    name: str
    tax_id: str | None = None
    address: str | None = None
    city: str | None = None
    postal_code: str | None = None
    country_code: str | None = None
    active: bool | None = None
    entity_type: str | None = None
    is_service_provider: bool | None = None


class FornecedorNovo(BaseModel):
    """Dados para criar um fornecedor (POST /entities/suppliers).

    Campos obrigatórios confirmados por teste real: só estes seis — sem
    `type` (ao contrário de Cliente).
    """

    model_config = ConfigDict(extra="allow")

    name: str
    tax_id: str
    address: str
    postal_code: str
    city: str
    country_code: str

    # Nota: ao contrário de ClienteNovo, NÃO validamos o NIF aqui. Testado
    # que a API JÁ valida o dígito de controlo no servidor para
    # fornecedores (confirmado: um NIF com checksum errado devolveu 422
    # "Invalid tax_id" imediatamente) — diferente do comportamento de
    # clientes, onde a API não valida nada. Duplicar a validação aqui
    # seria redundante.
