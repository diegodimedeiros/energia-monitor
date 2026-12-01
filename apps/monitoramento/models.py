from django.db import models

from apps.medidores.models import Medidor
from apps.monitoramento.modbus.multk2 import CAMPOS_INSTANTANEAS as _CAMPOS_MULTK2

# Nomes das 31 grandezas instantâneas (Mult-K2 é superset do iKron-03) --
# usado aqui pra documentar as colunas de Leitura e por
# apps.monitoramento.services.gravar_leitura pra filtrar o dict decodificado.
CAMPOS_LEITURA: list[str] = [nome for nome, _offset, _unidade in _CAMPOS_MULTK2]


class Leitura(models.Model):
    """Grandezas elétricas instantâneas medidas cruas (ciclo de 10s).

    Colunas tipadas (não EAV) -- grandezas são fixas e conhecidas pro
    hardware suportado (ver docs/superpowers/specs/2026-09-12-migracao-coletor-django-design.md).
    Campos exclusivos do Mult-K2 (corrente_neutro, frequencia_l2/l3) ficam
    null em leituras de medidores iKron-03 -- o hardware não reporta essa
    grandeza, não é ausência de dado.
    """

    medidor = models.ForeignKey(
        Medidor, to_field="medidor_id", db_column="medidor_id", on_delete=models.CASCADE,
    )
    timestamp_leitura = models.DateTimeField(db_index=True)

    tensao_trifasica = models.FloatField(null=True)
    tensao_l1_l2 = models.FloatField(null=True)
    tensao_l2_l3 = models.FloatField(null=True)
    tensao_l3_l1 = models.FloatField(null=True)
    tensao_l1_n = models.FloatField(null=True)
    tensao_l2_n = models.FloatField(null=True)
    tensao_l3_n = models.FloatField(null=True)
    corrente_trifasica = models.FloatField(null=True)
    corrente_l1 = models.FloatField(null=True)
    corrente_l2 = models.FloatField(null=True)
    corrente_l3 = models.FloatField(null=True)
    corrente_neutro = models.FloatField(null=True)
    frequencia = models.FloatField(null=True)
    frequencia_l2 = models.FloatField(null=True)
    frequencia_l3 = models.FloatField(null=True)
    potencia_ativa_trifasica = models.FloatField(null=True)
    potencia_ativa_l1 = models.FloatField(null=True)
    potencia_ativa_l2 = models.FloatField(null=True)
    potencia_ativa_l3 = models.FloatField(null=True)
    potencia_reativa_trifasica = models.FloatField(null=True)
    potencia_reativa_l1 = models.FloatField(null=True)
    potencia_reativa_l2 = models.FloatField(null=True)
    potencia_reativa_l3 = models.FloatField(null=True)
    potencia_aparente_trifasica = models.FloatField(null=True)
    potencia_aparente_l1 = models.FloatField(null=True)
    potencia_aparente_l2 = models.FloatField(null=True)
    potencia_aparente_l3 = models.FloatField(null=True)
    fator_potencia_trifasico = models.FloatField(null=True)
    fator_potencia_l1 = models.FloatField(null=True)
    fator_potencia_l2 = models.FloatField(null=True)
    fator_potencia_l3 = models.FloatField(null=True)

    codigo_erro = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "leituras"
        indexes = [models.Index(fields=["medidor", "timestamp_leitura"])]

    def __str__(self):
        return f"{self.medidor_id} @ {self.timestamp_leitura}"


class LeituraEnergia(models.Model):
    """Grandezas acumulativas de energia/demanda (ciclo de 5min)."""

    medidor = models.ForeignKey(
        Medidor, to_field="medidor_id", db_column="medidor_id", on_delete=models.CASCADE,
    )
    timestamp_leitura = models.DateTimeField(db_index=True)

    energia_ativa_positiva = models.FloatField(null=True)
    energia_reativa_positiva = models.FloatField(null=True)
    energia_ativa_negativa = models.FloatField(null=True)
    energia_reativa_negativa = models.FloatField(null=True)
    demanda_ativa_maxima = models.FloatField(null=True)
    demanda_ativa = models.FloatField(null=True)
    demanda_aparente_maxima = models.FloatField(null=True)
    demanda_aparente = models.FloatField(null=True)

    class Meta:
        db_table = "leituras_energia"
        indexes = [models.Index(fields=["medidor", "timestamp_leitura"])]

    def __str__(self):
        return f"{self.medidor_id} energia @ {self.timestamp_leitura}"


class ResultadoDiagnostico(models.Model):
    """Resumo derivado do diagnóstico do medidor -- espelha `resultados_gerados`
    do projeto legado."""

    medidor = models.ForeignKey(
        Medidor, to_field="medidor_id", db_column="medidor_id", on_delete=models.CASCADE,
    )
    estado = models.CharField(max_length=20)
    criticas = models.JSONField(default=list)
    precarias = models.JSONField(default=list)
    diagnosticos = models.JSONField(default=dict)
    timestamp_resultado = models.DateTimeField(db_index=True)

    class Meta:
        db_table = "resultados_gerados"
        indexes = [models.Index(fields=["medidor", "timestamp_resultado"])]

    def __str__(self):
        return f"{self.medidor_id}: {self.estado} @ {self.timestamp_resultado}"


class EventoMedidor(models.Model):
    """Abertura/fechamento de anomalia -- estilo evento Zabbix. Abre quando a
    condição aparece, fecha quando deixa de existir."""

    medidor = models.ForeignKey(
        Medidor, to_field="medidor_id", db_column="medidor_id", on_delete=models.CASCADE,
    )
    codigo = models.CharField(max_length=50)
    severidade = models.CharField(max_length=20)
    mensagem = models.CharField(max_length=200)
    ativo = models.BooleanField(default=True)
    timestamp_inicio = models.DateTimeField()
    timestamp_fim = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict)

    class Meta:
        db_table = "eventos_medidor"
        indexes = [models.Index(fields=["medidor", "timestamp_inicio"])]
        constraints = [
            # só 1 evento ativo por medidor+código: duas leituras simultâneas
            # do mesmo medidor não criam evento duplicado.
            models.UniqueConstraint(
                fields=["medidor", "codigo"], condition=models.Q(ativo=True), name="evento_ativo_unico",
            ),
        ]

    def __str__(self):
        return f"{self.medidor_id}: {self.codigo} ({'ativo' if self.ativo else 'fechado'})"


class EstadoMedidor(models.Model):
    """Estado de comunicação/diagnóstico atual (ok/atencao/problema) por
    medidor -- 1 linha por medidor, usada por `services.atualizar_estado`
    pra decidir, de forma atômica, quando houve transição de estado."""

    medidor = models.OneToOneField(
        Medidor, to_field="medidor_id", db_column="medidor_id",
        on_delete=models.CASCADE, primary_key=True,
    )
    estado = models.CharField(max_length=20)
    atualizado_em = models.DateTimeField()

    class Meta:
        db_table = "estado_medidor"

    def __str__(self):
        return f"{self.medidor_id}: {self.estado}"
