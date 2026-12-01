from django.db import models


class Medidor(models.Model):
    TIPO_CHOICES = [
        ("ikron03", "iKron-03"),
        ("multk2", "Mult-K Série 2"),
    ]

    medidor_id = models.SlugField(unique=True)
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES)
    nome_local = models.CharField(max_length=100)
    gateway_ip = models.CharField(max_length=100)
    gateway_porta = models.PositiveIntegerField(default=502)
    slave_id = models.PositiveSmallIntegerField()
    tl = models.PositiveSmallIntegerField(null=True, blank=True)
    ativo = models.BooleanField(default=True)
    data_cadastro = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "medidores"

    def __str__(self):
        return f"{self.medidor_id} ({self.nome_local})"


class Configuracao(models.Model):
    """URL do webhook (Power Automate) fica em WEBHOOK_URL_POWER_AUTOMATE
    no .env, não aqui -- é segredo (assinatura na querystring), settings
    já tem o padrão de env var pra isso (ver core/settings/base.py)."""

    retencao_leituras_dias = models.PositiveIntegerField(
        "Retenção de leituras (dias)", default=1825,
        help_text="Leituras mais antigas que isso são apagadas na poda diária.",
    )

    class Meta:
        db_table = "configuracao"

    def __str__(self):
        return "Configuração"


class LimiteDiagnostico(models.Model):
    """Limiares de diagnóstico elétrico por medidor. Defaults seguem PRODIST
    Módulo 8 (ANEEL) e REN 1.000/2021 (revogou a REN 414/2010) — mesmos
    usados quando não há linha para o medidor (ver
    apps.monitoramento.diagnostico.LIMITES_PADRAO)."""

    medidor = models.OneToOneField(
        Medidor, to_field="medidor_id", db_column="medidor_id",
        on_delete=models.CASCADE, primary_key=True,
    )
    tensao_nominal_fn = models.FloatField("Tensão nominal fase-neutro (V)", default=220.0)
    tensao_min_pu = models.FloatField("Tensão adequada mín. (pu)", default=0.92)
    tensao_max_pu = models.FloatField("Tensão adequada máx. (pu)", default=1.05)
    tensao_critica_min_pu = models.FloatField("Tensão crítica abaixo de (pu)", default=0.87)
    tensao_critica_max_pu = models.FloatField("Tensão crítica acima de (pu)", default=1.06)
    freq_min_hz = models.FloatField("Frequência adequada mín. (Hz)", default=59.9)
    freq_max_hz = models.FloatField("Frequência adequada máx. (Hz)", default=60.1)
    freq_critica_min_hz = models.FloatField("Frequência crítica abaixo de (Hz)", default=58.5)
    freq_critica_max_hz = models.FloatField("Frequência crítica acima de (Hz)", default=61.5)
    fp_min = models.FloatField("Fator de potência mín.", default=0.92)
    desbal_tensao_max_pct = models.FloatField("Desequilíbrio de tensão máx. (%)", default=3.0)
    desbal_corrente_max_pct = models.FloatField("Desequilíbrio de corrente máx. (%)", default=15.0)
    corrente_nominal_a = models.FloatField(
        "Corrente nominal (A)", null=True, blank=True,
        help_text="Sobrecorrente só é avaliada se preenchida.",
    )
    checar_fluxo_reverso = models.BooleanField("Alarmar fluxo reverso", default=True)
    transformador_kva_nominal = models.FloatField(
        "Potência nominal do transformador (kVA)", null=True, blank=True,
        help_text="Carregamento do transformador só é avaliado se preenchido.",
    )
    carregamento_alerta_pu = models.FloatField("Carregamento adequado até (pu)", default=0.5)
    carregamento_critico_pu = models.FloatField("Carregamento crítico a partir de (pu)", default=0.7)

    class Meta:
        db_table = "limites_diagnostico"
        verbose_name = "limite de diagnóstico"
        verbose_name_plural = "limites de diagnóstico"

    def __str__(self):
        return f"Limites de {self.medidor_id}"
