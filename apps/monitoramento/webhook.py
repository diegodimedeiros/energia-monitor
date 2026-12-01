"""Disparo de webhook (Power Automate) na abertura/fechamento de qualquer
EventoMedidor -- ver settings.WEBHOOK_URL_POWER_AUTOMATE (.env).

Só monta o payload e faz o POST; quem decide QUANDO chamar é
apps.monitoramento.tasks (webhook dispara pra crítica e precária, não só
crítica -- decisão do cliente/usuário, 2026-09-22)."""
import logging

import requests
from django.utils import timezone

from apps.monitoramento.models import EventoMedidor
from apps.monitoramento.selectors import NOMES_ANOMALIA

_FORMATO_DATA_HORA = "%H:%M:%S %d/%m/%Y"


def _local(ts) -> str | None:
    """UTC (como fica no banco) -> horário de Brasília formatado --
    mesmo padrão já usado nos sparklines (apps.monitoramento.selectors).
    O ISO cru (%Y-%m-%dT...+00:00) é ilegível direto num cartão do Teams."""
    return timezone.localtime(ts).strftime(_FORMATO_DATA_HORA) if ts else None

logger = logging.getLogger(__name__)

TIMEOUT_SEGUNDOS = 10


def montar_payload(evento: EventoMedidor, tipo: str) -> dict:
    """`tipo` é "abertura" ou "fechamento". Campos cobrem o que o cliente
    pediu por e-mail: abertura, normalização, duração, valores medidos e
    fases afetadas -- os 2 últimos já vêm embutidos em `mensagem`
    (ex: "Desbalanceamento Corrente - L2 - 41.9A, 37,52%"), ver
    apps.monitoramento.tasks._detalhe_str."""
    duracao_segundos = None
    if evento.timestamp_fim is not None:
        duracao_segundos = round((evento.timestamp_fim - evento.timestamp_inicio).total_seconds())
    return {
        "evento_id": evento.id,
        "tipo": tipo,
        "medidor_id": evento.medidor_id,
        "medidor_nome": evento.medidor.nome_local,
        "codigo": evento.codigo,
        "nome_amigavel": NOMES_ANOMALIA.get(evento.codigo, evento.codigo),
        "severidade": evento.severidade,
        "mensagem": evento.mensagem,
        "timestamp_inicio": evento.timestamp_inicio.isoformat(),
        "timestamp_fim": evento.timestamp_fim.isoformat() if evento.timestamp_fim else None,
        # versões já formatadas em horário de Brasília, pro cartão do Teams
        # não precisar lidar com fuso/ISO -- o ISO acima continua disponível
        # pra quem for processar programaticamente.
        "timestamp_inicio_local": _local(evento.timestamp_inicio),
        "timestamp_fim_local": _local(evento.timestamp_fim),
        "duracao_segundos": duracao_segundos,
    }


def enviar(url: str, payload: dict) -> None:
    """Nunca levanta -- falha de webhook não pode derrubar a task de
    coleta/diagnóstico que disparou isso. Sem retry: se o Power Automate
    estiver fora, perde essa notificação pontual (evento continua completo
    no dashboard/API, só a notificação externa que falha).
    ponytail: sem fila de retry, adicionar se perda de notificação virar
    problema real."""
    try:
        r = requests.post(url, json=payload, timeout=TIMEOUT_SEGUNDOS)
        r.raise_for_status()
    except requests.RequestException:
        logger.exception(
            "falha ao enviar webhook (evento %s, %s)", payload.get("evento_id"), payload.get("tipo"),
        )
