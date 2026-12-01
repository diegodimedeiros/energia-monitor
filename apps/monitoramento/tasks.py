"""Tasks Celery: orquestram a leitura periódica dos medidores cadastrados."""
import logging
from datetime import datetime, timezone as dt_timezone

from celery import shared_task
from django.conf import settings
from pymodbus.client import ModbusTcpClient
from pymodbus.framer import ModbusRtuFramer

from apps.medidores.models import Medidor
from apps.monitoramento import webhook
from apps.monitoramento.diagnostico import ANOMALIAS as ANOMALIAS_DIAGNOSTICO
from apps.monitoramento.diagnostico import avaliar as avaliar_diagnostico, carregar_limites, detalhar_alerta
from apps.monitoramento.modbus.ikron03 import ler_instantaneas_ikron03
from apps.monitoramento.modbus.kron import ler_acumulativas, ler_codigo_erro
from apps.monitoramento.modbus.multk2 import ler_instantaneas_multk2
from apps.monitoramento.models import EventoMedidor
from apps.monitoramento.services import (
    atualizar_estado,
    descartar_pendencia,
    descartar_pendencias_medidor,
    gravar_evento_medidor,
    gravar_leitura,
    gravar_leitura_energia,
    gravar_resultado_diagnostico,
    listar_eventos_ativos_medidor,
    obter_pendencia,
    podar_leituras_antigas,
    promover_pendencia,
    registrar_pendencia,
)

logger = logging.getLogger(__name__)

LEITORES_POR_TIPO = {
    "ikron03": ler_instantaneas_ikron03,
    "multk2": ler_instantaneas_multk2,
}

# Tempo mínimo (segundos) que a condição precisa persistir antes de abrir o
# evento -- pedido do cliente por e-mail (2026-09-19): eventos críticos
# notificam na hora, o resto espera pra não virar ruído por oscilação
# pontual (ex: desbalanceamento_corrente oscilando 10x em 90min visto ao
# vivo no qgbt-geral antes desta mudança). 0 = abre no primeiro ciclo em
# que aparece, igual ao comportamento antigo.
PERSISTENCIA_SEGUNDOS = {
    "falta_fase": 0,             # interrupção total -- crítico, notifica na hora
    "falta_fase_parcial": 0,     # falta de 1/2 fases -- crítico, notifica na hora
    "sobrecorrente": 0,          # proteção -- crítico, notifica na hora
    "fluxo_reverso": 0,          # crítico, notifica na hora
    "comunicacao_perdida": 0,    # crítico, notifica na hora
    "carregamento_transformador": 60,  # "carga sustentada" -- pedido explícito do cliente
}
PERSISTENCIA_PADRAO_SEGUNDOS = 120  # demais anomalias (desequilíbrio, tensão, FP, freq.)
# só esses códigos chegam a criar pendência (persistência > 0) -- os de
# persistência 0 nunca passam por obter_pendencia, não precisam entrar aqui.
_CODIGOS_COM_PERSISTENCIA = {
    c for c in ANOMALIAS_DIAGNOSTICO if PERSISTENCIA_SEGUNDOS.get(c, PERSISTENCIA_PADRAO_SEGUNDOS) > 0
}

MODBUS_TIMEOUT_S = 2
MODBUS_RETRIES = 1
# leitura que ficou na fila mais que isso é descartada: o próximo ciclo já traz dado novo
# e a task grava com o horário em que roda, não em que foi agendada.
LEITURA_EXPIRA_S = 20

_clientes: dict[str, ModbusTcpClient] = {}


def get_client(medidor: dict) -> ModbusTcpClient:
    ip = medidor["gateway_ip"]
    cliente = _clientes.get(ip)
    if cliente is None:
        # timeout/retries curtos: gateway morto não pode segurar o worker além do ciclo de 10s
        cliente = ModbusTcpClient(
            ip, port=medidor["gateway_porta"], framer=ModbusRtuFramer, timeout=MODBUS_TIMEOUT_S, retries=MODBUS_RETRIES,
        )
        _clientes[ip] = cliente
    # reconecta se o gateway caiu e voltou -- sem isso um cliente com socket
    # morto fica cacheado pra sempre e o medidor nunca sai de "problema".
    if not cliente.connected:
        cliente.connect()
    return cliente


@shared_task
def disparar_webhook_evento(evento_id: int, tipo: str) -> None:
    """Task própria (não inline em ler_medidor_instantaneas) pra não segurar
    o ciclo de coleta esperando o POST -- Celery já enfileira e roda
    separado. Sem WEBHOOK_URL_POWER_AUTOMATE no .env é um no-op silencioso
    (feature opcional, a maioria dos ambientes de dev/teste não tem)."""
    if not settings.WEBHOOK_URL_POWER_AUTOMATE:
        return
    try:
        evento = EventoMedidor.objects.select_related("medidor").get(id=evento_id)
    except EventoMedidor.DoesNotExist:
        return
    webhook.enviar(settings.WEBHOOK_URL_POWER_AUTOMATE, webhook.montar_payload(evento, tipo))


def _detalhe_str(codigo: str, diag: dict) -> str:
    """' - L2 - 91.9A, 22,10%' quando o diagnóstico tem fase/valor/% pra esse
    código (desbalanceamentos); ' - Fases: L1, L3' quando só tem a lista de
    fases afetadas (falta de fase parcial, sobrecorrente); '' se não tem
    nenhum dos dois. Enriquece a mensagem do evento, ex: "Desbalanceamento
    Corrente - L2 - 91.9A, 22,10%"."""
    desvio = {
        "desbalanceamento_tensao": ("diag_desbal_tensao_fase", "diag_desbal_tensao_valor", "diag_desbal_tensao_pct"),
        "desbalanceamento_corrente": ("diag_desbal_corrente_fase", "diag_desbal_corrente_valor", "diag_desbal_corrente_pct"),
    }.get(codigo)
    if desvio:
        fase, valor, percentual = (diag.get(chave) for chave in desvio)
        if fase and valor and percentual:
            pct_str = f"{percentual[0]:.2f}".replace(".", ",")
            return f" - {fase[0]} - {valor[0]}{valor[1]}, {pct_str}%"
    chave_fases = {"falta_fase_parcial": "diag_falta_fase_fases", "sobrecorrente": "diag_sobrecorrente_fases"}.get(codigo)
    fases = diag.get(chave_fases) if chave_fases else None
    if fases:
        return f" - Fases: {fases[0].replace(',', ', ')}"
    return ""


def _registrar_falha_leitura(medidor: dict, ts) -> None:
    """Medidor/gateway não respondeu: abre "comunicação perdida" e marca o estado."""
    medidor_id = medidor["medidor_id"]
    try:
        evento = gravar_evento_medidor(
            medidor_id, "comunicacao_perdida", "critica", "Comunicação Perdida", ts,
            ativo=True, metadata={"detalhe": "Sem resposta do medidor/gateway"},
        )
        if evento is not None:
            disparar_webhook_evento.delay(evento.id, "abertura")
    except Exception:
        logger.exception("falha ao gravar evento de comunicação perdida do medidor %s", medidor_id)
    try:
        descartar_pendencias_medidor(medidor_id)
    except Exception:
        logger.exception("falha ao descartar pendências do medidor %s", medidor_id)
    atualizar_estado(medidor_id, "problema")


def _fechar_comunicacao_perdida(medidor_id: str, ts) -> None:
    """Leitura funcionou -- se havia evento de comunicação perdida aberto,
    fecha ("Regularizado"), igual ao resto das anomalias."""
    try:
        if "comunicacao_perdida" in listar_eventos_ativos_medidor(medidor_id):
            evento = gravar_evento_medidor(
                medidor_id, "comunicacao_perdida", "informacao",
                "Comunicação Perdida - Regularizado", ts, ativo=False, metadata={},
            )
            if evento is not None:
                disparar_webhook_evento.delay(evento.id, "fechamento")
    except Exception:
        logger.exception("falha ao fechar evento de comunicação perdida do medidor %s", medidor_id)


def _atualizar_eventos(medidor_id, ts, leituras, limites, diag, criticas, precarias, estado_atual) -> None:
    """Abre (respeitando a persistência mínima), mantém e fecha os eventos de
    anomalia do ciclo."""
    eventos_ativos = listar_eventos_ativos_medidor(medidor_id)
    codigos_atuais = set(criticas) | set(precarias)

    for codigo in sorted(codigos_atuais - eventos_ativos):
        severidade = "critica" if codigo in criticas else "precaria"
        mensagem = codigo.replace("_", " ").title() + _detalhe_str(codigo, diag)
        detalhe = detalhar_alerta(codigo, leituras, limites)  # onde/quanto, pro Export
        persistencia = PERSISTENCIA_SEGUNDOS.get(codigo, PERSISTENCIA_PADRAO_SEGUNDOS)
        try:
            if persistencia <= 0:
                evento = gravar_evento_medidor(
                    medidor_id, codigo, severidade, mensagem, ts,
                    ativo=True, metadata={"estado": estado_atual, "detalhe": detalhe},
                )
                if evento is not None:
                    disparar_webhook_evento.delay(evento.id, "abertura")
                continue
            pendencia = obter_pendencia(medidor_id, codigo)
            if pendencia is None:
                registrar_pendencia(medidor_id, codigo, ts)
            elif (ts - pendencia.timestamp_inicio).total_seconds() >= persistencia:
                evento = promover_pendencia(pendencia, severidade, mensagem, {"estado": estado_atual, "detalhe": detalhe})
                disparar_webhook_evento.delay(evento.id, "abertura")
        except Exception:
            logger.exception("falha ao gravar evento do medidor %s (%s)", medidor_id, codigo)

    # condição desapareceu antes de completar a persistência -- descarta a
    # pendência (próxima vez que aparecer, conta o tempo do zero de novo).
    for codigo in sorted(_CODIGOS_COM_PERSISTENCIA - codigos_atuais):
        try:
            pendencia = obter_pendencia(medidor_id, codigo)
            if pendencia is not None:
                descartar_pendencia(pendencia)
        except Exception:
            logger.exception("falha ao descartar pendência do medidor %s (%s)", medidor_id, codigo)

    for codigo in sorted(eventos_ativos - codigos_atuais):
        # "Regularizado" + valor no momento em que voltou ao normal.
        mensagem = codigo.replace("_", " ").title() + " - Regularizado" + _detalhe_str(codigo, diag)
        try:
            evento = gravar_evento_medidor(
                medidor_id, codigo, "informacao", mensagem, ts,
                ativo=False, metadata={"estado": estado_atual},
            )
            if evento is not None:
                disparar_webhook_evento.delay(evento.id, "fechamento")
        except Exception:
            logger.exception("falha ao fechar evento do medidor %s (%s)", medidor_id, codigo)


def _estado_visivel(medidor_id: str, codigo_erro, criticas: list[str], precarias: list[str]) -> str:
    """Estado do badge (Home/dashboard): usa os eventos REALMENTE ativos agora
    (pós-persistência), não o estado bruto do ciclo -- sem isso o badge piscava
    "Atenção"/"Problema" na oscilação de 10s que a persistência mínima filtra,
    ficando inconsistente com a coluna "Alertas"."""
    if codigo_erro != 0:
        return "problema"
    ativos = listar_eventos_ativos_medidor(medidor_id)
    if ativos & set(criticas):
        return "problema"
    if ativos & set(precarias):
        return "atencao"
    return "ok"


@shared_task
def ler_medidor_instantaneas(medidor: dict) -> None:
    medidor_id = medidor["medidor_id"]
    ts = datetime.now(dt_timezone.utc)
    try:
        client = get_client(medidor)
        ler_fn = LEITORES_POR_TIPO[medidor["tipo"]]
        leituras = ler_fn(client, medidor["slave_id"])
        codigo_erro = ler_codigo_erro(client, medidor["slave_id"])
        leituras["codigo_erro"] = (float(codigo_erro), None)
    except Exception:
        logger.exception("falha ao ler instantâneas do medidor %s", medidor_id)
        _registrar_falha_leitura(medidor, ts)
        return

    _fechar_comunicacao_perdida(medidor_id, ts)

    diag: dict = {}
    limites = None
    criticas: list[str] = []
    precarias: list[str] = []
    try:
        limites = carregar_limites(medidor_id)
        diag, criticas, precarias = avaliar_diagnostico(leituras, limites)
    except Exception:
        logger.exception("falha no diagnóstico do medidor %s", medidor_id)

    try:
        gravar_leitura(medidor_id, leituras, ts)
    except Exception:
        logger.exception("falha ao gravar instantâneas do medidor %s", medidor_id)

    if codigo_erro != 0 or criticas:
        estado_atual = "problema"
    elif precarias:
        estado_atual = "atencao"
    else:
        estado_atual = "ok"

    try:
        gravar_resultado_diagnostico(medidor_id, estado_atual, criticas, precarias, diag, ts)
    except Exception:
        logger.exception("falha ao gravar resultados do medidor %s", medidor_id)

    _atualizar_eventos(medidor_id, ts, leituras, limites, diag, criticas, precarias, estado_atual)

    try:
        atualizar_estado(medidor_id, _estado_visivel(medidor_id, codigo_erro, criticas, precarias))
    except Exception:
        logger.exception("falha ao atualizar estado do medidor %s", medidor_id)


@shared_task
def ler_medidor_acumulativas(medidor: dict) -> None:
    ts = datetime.now(dt_timezone.utc)
    try:
        client = get_client(medidor)
        leituras = ler_acumulativas(client, medidor["slave_id"])
    except Exception:
        logger.exception("falha ao ler acumulativas do medidor %s", medidor["medidor_id"])
        return

    try:
        gravar_leitura_energia(medidor["medidor_id"], leituras, ts)
    except Exception:
        logger.exception("falha ao gravar acumulativas do medidor %s", medidor["medidor_id"])


@shared_task
def ler_todos_medidores() -> None:
    for medidor in Medidor.objects.filter(ativo=True).values(
        "medidor_id", "tipo", "gateway_ip", "gateway_porta", "slave_id"
    ):
        ler_medidor_instantaneas.apply_async(args=[medidor], expires=LEITURA_EXPIRA_S)


@shared_task
def ler_todos_medidores_energia() -> None:
    for medidor in Medidor.objects.filter(ativo=True).values(
        "medidor_id", "tipo", "gateway_ip", "gateway_porta", "slave_id"
    ):
        ler_medidor_acumulativas.apply_async(args=[medidor], expires=LEITURA_EXPIRA_S)


@shared_task
def podar_leituras() -> None:
    try:
        apagadas = podar_leituras_antigas()
        logger.info("poda de leituras: %d linhas apagadas", apagadas)
    except Exception:
        logger.exception("falha ao podar leituras antigas")
