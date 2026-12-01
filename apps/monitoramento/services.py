"""Serviços de escrita usados pelas tasks Celery de coleta (Task 15)."""
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.medidores.models import Configuracao
from apps.monitoramento.models import (
    CAMPOS_LEITURA,
    EstadoMedidor,
    EventoMedidor,
    Leitura,
    LeituraEnergia,
    ResultadoDiagnostico,
)

_CAMPOS_ENERGIA = [
    "energia_ativa_positiva", "energia_reativa_positiva",
    "energia_ativa_negativa", "energia_reativa_negativa",
    "demanda_ativa_maxima", "demanda_ativa",
    "demanda_aparente_maxima", "demanda_aparente",
]

RETENCAO_LEITURAS_DIAS_PADRAO = 1825  # 5 anos (decisão do dono, 2026-11-09)


def _extrair_valores(valores: dict[str, tuple[float, str | None]], campos: list[str]) -> dict:
    return {campo: valores[campo][0] for campo in campos if campo in valores}


def obter_estado(medidor_id: str) -> str | None:
    try:
        return EstadoMedidor.objects.get(medidor_id=medidor_id).estado
    except EstadoMedidor.DoesNotExist:
        return None


def atualizar_estado(medidor_id: str, estado: str) -> bool:
    """UPSERT atômico e condicional: só efetiva a escrita (e retorna True) se
    `estado` for diferente do que já estava gravado. `tasks.py` usa o retorno
    como único ponto de decisão sobre uma transição real ter ocorrido --
    isso evita que duas leituras concorrentes do mesmo medidor (ex: ciclo
    anterior ainda preso numa conexão Modbus lenta) cada uma leia o estado
    antigo e decida, por conta própria, que houve transição.
    """
    with transaction.atomic():
        obj, criado = EstadoMedidor.objects.select_for_update().get_or_create(
            medidor_id=medidor_id, defaults={"estado": estado, "atualizado_em": timezone.now()},
        )
        if criado:
            return True
        if obj.estado == estado:
            return False
        obj.estado = estado
        obj.atualizado_em = timezone.now()
        obj.save(update_fields=["estado", "atualizado_em"])
        return True


def gravar_leitura(
    medidor_id: str,
    valores: dict[str, tuple[float, str | None]],
    ts,
    min_interval_seconds: int = 300,
) -> bool:
    """Grava uma linha de instantâneas, dedupando por medidor dentro do
    intervalo mínimo (mesmo papel do `INTERVALO_GRAVACAO_PADRAO` do legado,
    agora por linha inteira em vez de por campo -- consequência natural de
    ter deixado de ser EAV)."""
    ultimo = (
        Leitura.objects.filter(medidor_id=medidor_id)
        .order_by("-timestamp_leitura")
        .values_list("timestamp_leitura", flat=True)
        .first()
    )
    if ultimo is not None and (ts - ultimo).total_seconds() < min_interval_seconds:
        return False

    kwargs = _extrair_valores(valores, CAMPOS_LEITURA)
    if "codigo_erro" in valores:
        kwargs["codigo_erro"] = int(valores["codigo_erro"][0])
    Leitura.objects.create(medidor_id=medidor_id, timestamp_leitura=ts, **kwargs)
    return True


def gravar_leitura_energia(
    medidor_id: str,
    valores: dict[str, tuple[float, str | None]],
    ts,
    min_interval_seconds: int = 300,
) -> bool:
    ultimo = (
        LeituraEnergia.objects.filter(medidor_id=medidor_id)
        .order_by("-timestamp_leitura")
        .values_list("timestamp_leitura", flat=True)
        .first()
    )
    if ultimo is not None and (ts - ultimo).total_seconds() < min_interval_seconds:
        return False

    kwargs = _extrair_valores(valores, _CAMPOS_ENERGIA)
    LeituraEnergia.objects.create(medidor_id=medidor_id, timestamp_leitura=ts, **kwargs)
    return True


def gravar_resultado_diagnostico(
    medidor_id: str,
    estado: str,
    criticas: list[str],
    precarias: list[str],
    diagnosticos: dict[str, tuple[float, str | None]],
    ts,
    min_interval_seconds: int = 300,
) -> bool:
    ultimo = (
        ResultadoDiagnostico.objects.filter(medidor_id=medidor_id)
        .order_by("-timestamp_resultado")
        .values_list("timestamp_resultado", flat=True)
        .first()
    )
    if ultimo is not None and (ts - ultimo).total_seconds() < min_interval_seconds:
        return False

    diagnosticos_planos = {k: v[0] if isinstance(v, tuple) else v for k, v in diagnosticos.items()}
    ResultadoDiagnostico.objects.create(
        medidor_id=medidor_id, estado=estado, criticas=criticas, precarias=precarias,
        diagnosticos=diagnosticos_planos, timestamp_resultado=ts,
    )
    return True


def gravar_evento_medidor(
    medidor_id: str,
    codigo: str,
    severidade: str,
    mensagem: str,
    ts,
    ativo: bool = True,
    metadata: dict | None = None,
) -> EventoMedidor | None:
    """Abre ou fecha um evento de diagnóstico/alarme. Se `ativo`, abre o
    evento se ainda não houver um em aberto do mesmo código; se não, fecha o
    mais recente em aberto. Devolve o evento criado/fechado, ou None se não
    fez nada (já tinha um aberto / não tinha o que fechar) -- retorno usado
    por tasks.py pra disparar o webhook só quando algo de fato mudou."""
    if ativo:
        if EventoMedidor.objects.filter(medidor_id=medidor_id, codigo=codigo, ativo=True).exists():
            return None
        try:
            with transaction.atomic():
                return EventoMedidor.objects.create(
                    medidor_id=medidor_id, codigo=codigo, severidade=severidade, mensagem=mensagem,
                    ativo=True, timestamp_inicio=ts, metadata=metadata or {},
                )
        except IntegrityError:  # outra leitura do mesmo medidor abriu o evento primeiro
            return None

    evento = (
        EventoMedidor.objects.filter(medidor_id=medidor_id, codigo=codigo, ativo=True)
        .order_by("-timestamp_inicio")
        .first()
    )
    if evento is None:
        return None
    evento.ativo = False
    evento.timestamp_fim = ts
    # severidade/mensagem também atualizam ao fechar -- sem isso o evento
    # fica marcado ativo=False mas continua com a severidade/mensagem de
    # quando foi ABERTO (ex: "critica"), então o dot da notificação
    # continua vermelho pra sempre mesmo já resolvido.
    # guarda o alerta original (mensagem com fase/valor + severidade) antes de
    # sobrescrever -- o Export mostra "o quê e em qual fase" também dos
    # alertas já normalizados. Só guarda na 1ª vez (evento ainda com a
    # severidade de alerta).
    original = {}
    if evento.severidade != "informacao":
        original = {"alerta_mensagem": evento.mensagem, "alerta_severidade": evento.severidade}
    evento.severidade = severidade
    evento.mensagem = mensagem
    evento.metadata = {**evento.metadata, **(metadata or {}), **original}
    evento.save(update_fields=["ativo", "timestamp_fim", "severidade", "mensagem", "metadata"])
    return evento


def listar_eventos_ativos_medidor(medidor_id: str) -> set[str]:
    return set(
        EventoMedidor.objects.filter(medidor_id=medidor_id, ativo=True).values_list("codigo", flat=True)
    )


# --- persistência mínima antes de abrir evento (pedido do cliente: evitar
# notificação por oscilação pontual -- ver apps.monitoramento.tasks.PERSISTENCIA_SEGUNDOS).
# Reaproveita EventoMedidor em vez de criar tabela nova: ativo=False +
# timestamp_fim=None = "pendente" (condição vista, ainda não confirmada);
# não aparece em listar_eventos_ativos_medidor nem no card de notificações
# (os dois só olham ativo=True / timestamp_fim preenchido).

def obter_pendencia(medidor_id: str, codigo: str) -> EventoMedidor | None:
    return EventoMedidor.objects.filter(
        medidor_id=medidor_id, codigo=codigo, ativo=False, timestamp_fim__isnull=True,
    ).first()


def registrar_pendencia(medidor_id: str, codigo: str, ts) -> EventoMedidor:
    return EventoMedidor.objects.create(
        medidor_id=medidor_id, codigo=codigo, severidade="pendente", mensagem="",
        ativo=False, timestamp_inicio=ts, metadata={},
    )


def descartar_pendencias_medidor(medidor_id: str) -> int:
    """Apaga todas as pendências do medidor. Usado quando a leitura falha: a
    condição não foi observada durante a queda, então o tempo de persistência
    recomeça do zero na volta (senão um pico pontual abriria evento com o
    horário de antes da queda)."""
    apagadas, _ = EventoMedidor.objects.filter(
        medidor_id=medidor_id, ativo=False, timestamp_fim__isnull=True,
    ).delete()
    return apagadas


def descartar_pendencia(pendencia: EventoMedidor) -> None:
    pendencia.delete()


def promover_pendencia(pendencia: EventoMedidor, severidade: str, mensagem: str, metadata: dict) -> EventoMedidor:
    pendencia.ativo = True
    pendencia.severidade = severidade
    pendencia.mensagem = mensagem
    pendencia.metadata = metadata
    pendencia.save(update_fields=["ativo", "severidade", "mensagem", "metadata"])
    return pendencia


def podar_leituras_antigas() -> int:
    """Apaga leituras (instantâneas e de energia), resultados de diagnóstico e
    eventos encerrados mais velhos que `Configuracao.retencao_leituras_dias`
    (ou 5 anos se não houver Configuracao cadastrada). Devolve o total."""
    from datetime import timedelta

    from django.utils import timezone

    config = Configuracao.objects.first()
    dias = config.retencao_leituras_dias if config else RETENCAO_LEITURAS_DIAS_PADRAO
    corte = timezone.now() - timedelta(days=dias)

    apagadas, _ = Leitura.objects.filter(timestamp_leitura__lt=corte).delete()
    apagadas_energia, _ = LeituraEnergia.objects.filter(timestamp_leitura__lt=corte).delete()
    # diagnósticos (1 linha com JSON a cada 5 min) e eventos já encerrados
    # (ativo=False, inclui pendências órfãs) seguem a mesma retenção; evento
    # ativo nunca é apagado.
    apagados_diag, _ = ResultadoDiagnostico.objects.filter(timestamp_resultado__lt=corte).delete()
    apagados_eventos, _ = EventoMedidor.objects.filter(ativo=False, timestamp_inicio__lt=corte).delete()
    return apagadas + apagadas_energia + apagados_diag + apagados_eventos
