"""Tools MCP para o módulo Hotelaria da API v2 (`hotel/status/*`).

Fonte: especificação OpenAPI pública oficial. No ambiente de testes o
módulo HOTEL não está ativo (todas as rotas dão `403`), por isso o formato
das respostas segue a especificação.

Notas internas:
- `GET /hotel/status/beds` devolve lista vazia com `meta.enabled = false`
  quando o parâmetro HOT_UsaCama da empresa está desligado; o plano mensal
  diz o mesmo em `beds_enabled`.
- `PATCH /hotel/status/rooms/{id}`: a especificação declara `{id}` como
  texto (como faz para todos os parâmetros de caminho); usa-se o `id`
  numérico do quarto devolvido por `GET /hotel/status/rooms`.
- As duas escritas aplicam-se logo: mudar o estado de um quarto desfaz-se
  com outro pedido (fica registado no histórico) e a observação da linha
  de reserva pode voltar a ser escrita.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import OfficegestClient
from ._shared import validar_data_iso

_ROTAS_ESTADO = {
    "quartos": "/hotel/status/rooms",
    "camas": "/hotel/status/beds",
    "servicos": "/hotel/status/services",
}


def _dados(response: Any) -> Any:
    """`data` da resposta, ou a própria resposta quando não vem envelopada."""
    if isinstance(response, dict) and "data" in response:
        return response["data"]
    return response


def register(mcp: FastMCP, client: OfficegestClient) -> None:
    @mcp.tool()
    async def listar_estado_hotelaria(
        vista: Literal["quartos", "camas", "servicos"] = "quartos",
        data: str | None = None,
    ) -> dict[str, Any]:
        """Quadro do hotel num dia: quartos privados ocupados ou livres, camas
        dos quartos partilhados, ou serviços comprados pelas estadias desse dia
        (`GET /hotel/status/rooms`, `/beds` ou `/services`). Usa para "que
        quartos estão ocupados hoje?", "quem entra/sai?" ou "que serviços há
        hoje?". Para a grelha de um mês inteiro, usa
        `obter_plano_mensal_hotelaria`; para os estados de quarto possíveis,
        `listar_condicoes_quarto_hotelaria`. Exige o módulo Hotelaria.

        "occupancy" traz nomes do cliente e dos hóspedes (dados pessoais: não
        os repitas sem necessidade). Em "servicos" há uma linha por par
        (linha de reserva, serviço).

        Args:
            vista: "quartos" (omissão), "camas" ou "servicos".
            data: dia a consultar, "AAAA-MM-DD"; omitida = hoje.

        Returns:
            {"vista", "registos", "camas_ativas"}. "registos" em "quartos":
            "id" (para `atualizar_estado_quarto_hotelaria`), "code",
            "room_type", "capacity", "status_code", "status_label",
            "next_check_in", "free_since", "occupancy" (null se livre;
            {"detail_id" (linha de reserva), "booking_code", "checkin" (F por
            chegar, T chegou, O saiu), "date_in", "date_out", "notes",
            "price" (com IVA), "billing", "customer", "guests"}). Em
            "camas": "room_code", "bed", "status_code", "occupancy". Em
            "servicos": "booking_detail_id", "booking_code", "room_code",
            "date_in", "date_out", "service_name". "camas_ativas" só na
            vista "camas": false = o hotel não vende camas.

        Erros:
            403 se o módulo Hotelaria não estiver ativo ou faltar a permissão
            do estado do hotel; 422 com uma data inválida.
        """
        params: dict[str, Any] = {}
        if data is not None:
            validar_data_iso(data, "data")
            params["date"] = data
        response = await client.get(_ROTAS_ESTADO[vista], params=params)
        meta = response.get("meta") if isinstance(response, dict) else None
        camas_ativas = meta.get("enabled") if vista == "camas" and isinstance(meta, dict) else None
        return {
            "vista": vista,
            "registos": _dados(response) or [],
            "camas_ativas": camas_ativas,
        }

    @mcp.tool()
    async def listar_condicoes_quarto_hotelaria() -> dict[str, Any]:
        """Estados (condições) de quarto que a empresa definiu, ex. limpo, sujo
        ou em manutenção, pela ordem configurada (`GET
        /hotel/status/conditions`). Usa para saber o código a passar a
        `atualizar_estado_quarto_hotelaria`, incluindo estados que nenhum
        quarto tem neste momento. Exige o módulo Hotelaria.

        Returns:
            {"condicoes": [{"code" (código numérico), "label", "color"}]}.
        """
        response = await client.get("/hotel/status/conditions")
        return {"condicoes": _dados(response) or []}

    @mcp.tool()
    async def obter_plano_mensal_hotelaria(
        ano: int | None = None,
        mes: int | None = None,
    ) -> dict[str, Any]:
        """Plano mensal de ocupação: para cada quarto (e cada cama, se o hotel
        as vender), os dias ocupados de um mês de calendário com reserva,
        ocupantes e preço por noite (`GET /hotel/status/monthly-plan`). Usa
        para a ocupação de um mês ou para procurar dias livres; para o detalhe
        de um dia (hóspedes, faturação, estado do quarto), usa
        `listar_estado_hotelaria`. Exige o módulo Hotelaria.

        Só vêm os dias ocupados: um dia entre "de" e "ate" que não aparece em
        "days" está livre. "price" é o preço por noite da linha de reserva,
        repetido em cada dia da mesma estadia.

        Args:
            ano: ano, ex. 2026; omitido = ano corrente.
            mes: mês, de 1 a 12; omitido = mês corrente.

        Returns:
            {"ano", "mes", "de", "ate", "camas_ativas", "quartos", "camas"}.
            "quartos": [{"room_id", "room_code", "room_type", "days":
            [{"date", "booking_code", "occupants", "price", "start_date",
            "end_date"}]}]; "camas" igual com "bed", vazia quando
            "camas_ativas" é false (o hotel não vende camas).

        Erros:
            403 se o módulo Hotelaria não estiver ativo ou faltar a permissão
            do estado do hotel.
        """
        if mes is not None and not 1 <= mes <= 12:
            raise ValueError(f"mes deve estar entre 1 e 12; recebido: {mes}.")
        params: dict[str, Any] = {}
        if ano is not None:
            params["year"] = ano
        if mes is not None:
            params["month"] = mes
        response = await client.get("/hotel/status/monthly-plan", params=params)
        plano = _dados(response)
        if not isinstance(plano, dict):
            plano = {}
        return {
            "ano": plano.get("year"),
            "mes": plano.get("month"),
            "de": plano.get("from"),
            "ate": plano.get("to"),
            "camas_ativas": plano.get("beds_enabled"),
            "quartos": plano.get("rooms") or [],
            "camas": plano.get("beds") or [],
        }

    @mcp.tool()
    async def atualizar_estado_quarto_hotelaria(
        id_quarto: int,
        codigo_estado: int,
    ) -> dict[str, Any]:
        """Muda o estado (condição) de um quarto privado, ex. de sujo para
        limpo, como o diálogo de quarto do quadro do hotel (`PATCH
        /hotel/status/rooms/{id}`). Aplica-se logo; fica registado no
        histórico do quarto quem mudou, quando, de que estado para qual e a
        reserva em curso. Desfaz-se mudando de novo para o estado anterior.
        Não se aplica a camas de quartos partilhados. Exige o módulo
        Hotelaria.

        Args:
            id_quarto: ID numérico do quarto (campo "id" de
                `listar_estado_hotelaria(vista="quartos")`), não o código do
                quarto.
            codigo_estado: código do estado de destino (campo "code" de
                `listar_condicoes_quarto_hotelaria`).

        Returns:
            {"quarto": quarto com o estado que passou a ter}.

        Erros:
            404 se o quarto não existir ou o código de estado não estiver
            definido na empresa; 422 se faltar o código de estado.
        """
        response = await client.patch(
            f"/hotel/status/rooms/{id_quarto}", json={"status_code": codigo_estado}
        )
        return {"quarto": _dados(response)}

    @mcp.tool()
    async def atualizar_observacao_linha_reserva_hotelaria(
        id_linha_reserva: int,
        observacao: str,
    ) -> dict[str, Any]:
        """Substitui a observação de uma linha de reserva (a nota que o ecrã de
        reservas guarda por quarto) (`PATCH
        /hotel/status/booking-lines/{id}`). Aplica-se logo e substitui o texto
        inteiro: para acrescentar, lê primeiro a nota atual ("occupancy.notes"
        em `listar_estado_hotelaria(vista="quartos")`) e envia o texto
        completo. Exige o módulo Hotelaria.

        Args:
            id_linha_reserva: ID da linha de reserva (campo
                "occupancy.detail_id" de `listar_estado_hotelaria(vista=
                "quartos")` ou "booking_detail_id" da vista "servicos"), não o
                código da reserva.
            observacao: texto completo da nova observação, não vazio (a API
                recusa texto vazio ou só com espaços, por isso a nota não se
                apaga por aqui). Não é cortado.

        Returns:
            {"linha_reserva": linha com a observação que passou a ter}.

        Erros:
            404 se a linha de reserva não existir.
        """
        if not observacao.strip():
            raise ValueError(
                "observacao não pode ser vazia: a API não aceita texto vazio e "
                "não há forma de apagar a observação por aqui. Indica o novo "
                "texto completo."
            )
        response = await client.patch(
            f"/hotel/status/booking-lines/{id_linha_reserva}", json={"notes": observacao}
        )
        return {"linha_reserva": _dados(response)}
