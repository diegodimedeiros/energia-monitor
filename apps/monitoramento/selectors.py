"""Consultas de leitura (sem escrita) reaproveitadas tanto pelas views HTML
(StatusView/HomeView/SerieTemporalDataView, core/urls.py) quanto pela API
pública (apps/api/views.py, consumida pelo dashboard no Cloudflare Pages) --
1 única fonte de verdade pros dois, sem duplicar consulta/agregação.
Ver apps.monitoramento.services pro lado de escrita (services.py)."""

from bisect import bisect_left
from datetime import datetime, timedelta

from django.utils import timezone

from apps.medidores.models import Medidor

from .diagnostico import avaliar, carregar_limites, detalhar_alerta
from .models import EstadoMedidor, EventoMedidor, Leitura, LeituraEnergia, ResultadoDiagnostico

# nomes legíveis das 9 anomalias (ver apps.monitoramento.diagnostico.ANOMALIAS)
# -- usado só pra exibição, o código (chave) é o que fica gravado no banco.
NOMES_ANOMALIA = {
    "falta_fase": "Falta de fase (interrupção total)",
    "falta_fase_parcial": "Falta de fase",
    "subtensao": "Subtensão",
    "sobretensao": "Sobretensão",
    "desbalanceamento_tensao": "Desequilíbrio de tensão",
    "desbalanceamento_corrente": "Desequilíbrio de corrente",
    "sobrecorrente": "Sobrecorrente",
    "frequencia_fora_faixa": "Frequência fora da faixa",
    "fp_baixo": "FP baixo",
    "fluxo_reverso": "Fluxo reverso",
    "carregamento_transformador": "Carregamento do transformador",
    "comunicacao_perdida": "Comunicação perdida",
}


# catálogo dos campos que o card "Série temporal" pode plotar -- 1 campo
# por vez, de propósito (misturar unidades diferentes no mesmo eixo Y só
# atrapalha a leitura do gráfico). "modelo" decide se dados_serie_temporal
# consulta Leitura (ciclo de 10s) ou LeituraEnergia (ciclo de 5min).
CAMPOS_SERIE_TEMPORAL = {
    "tensao_trifasica": ("Tensão Trifásica", "leitura", "V"),
    "tensao_l1_n": ("Tensão L1-N", "leitura", "V"),
    "tensao_l2_n": ("Tensão L2-N", "leitura", "V"),
    "tensao_l3_n": ("Tensão L3-N", "leitura", "V"),
    "tensao_l1_l2": ("Tensão L1-L2", "leitura", "V"),
    "tensao_l2_l3": ("Tensão L2-L3", "leitura", "V"),
    "tensao_l3_l1": ("Tensão L3-L1", "leitura", "V"),
    "corrente_trifasica": ("Corrente Trifásica", "leitura", "A"),
    "corrente_l1": ("Corrente L1", "leitura", "A"),
    "corrente_l2": ("Corrente L2", "leitura", "A"),
    "corrente_l3": ("Corrente L3", "leitura", "A"),
    "frequencia": ("Frequência", "leitura", "Hz"),
    "fator_potencia_trifasico": ("Fator de Potência", "leitura", ""),
    "potencia_ativa_trifasica": ("Potência Ativa", "leitura", "W"),
    "potencia_reativa_trifasica": ("Potência Reativa", "leitura", "VAr"),
    "potencia_aparente_trifasica": ("Potência Aparente", "leitura", "VA"),
    "energia_ativa_positiva": ("Energia Ativa +", "energia", "kWh"),
    "energia_reativa_positiva": ("Energia Reativa +", "energia", "kVArh"),
    "demanda_ativa": ("Demanda Ativa", "energia", "kW"),
    "demanda_aparente": ("Demanda Aparente", "energia", "kVA"),
}

PERIODOS_SERIE_TEMPORAL = {
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "1d": timedelta(days=1),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}


_SEM_OBJ = object()  # sentinela pra _tendencia_campo (ver comentário lá)


def _tendencia(atual: float | None, anterior: float | None) -> dict | None:
    """Compara a leitura atual com a anterior pra decidir a seta de
    tendência (Frequência/FP viram "big number", ver status.html) --
    None quando não há leitura anterior pra comparar (ex: 1º ciclo)."""
    if atual is None or anterior is None or anterior == 0:
        return None
    delta_pct = (atual - anterior) / abs(anterior) * 100
    if abs(delta_pct) < 0.005:
        return {"direcao": "flat", "delta_pct": 0.0}
    return {"direcao": "up" if delta_pct > 0 else "down", "delta_pct": delta_pct}


def dados_home() -> dict:
    """Visão geral da frota pra Home (painel/home.html e apps.api.HomeAPIView)."""
    medidores = list(Medidor.objects.filter(ativo=True).order_by("nome_local"))
    estados = {e.medidor_id: e for e in EstadoMedidor.objects.filter(medidor__in=medidores)}

    # contagem de eventos ativos por medidor -- pra mostrar na tabela da
    # frota junto com o resto (antes só existia o total agregado do topo,
    # sem dar pra ver qual medidor específico está gerando alerta).
    alertas_por_medidor: dict[str, int] = {}
    for medidor_id in EventoMedidor.objects.filter(ativo=True, medidor__in=medidores).values_list(
        "medidor_id", flat=True
    ):
        alertas_por_medidor[medidor_id] = alertas_por_medidor.get(medidor_id, 0) + 1

    contagem_estado = {"ok": 0, "atencao": 0, "problema": 0, "sem_dados": 0}
    linhas_medidores = []
    potencia_total = 0.0
    tem_potencia = False
    for medidor in medidores:
        # ponytail: 1 query de última leitura por medidor -- N+1, mas
        # a frota é pequena (dezenas, não milhares); se crescer muito,
        # trocar por 1 query com distinct("medidor") (Postgres).
        leitura = Leitura.objects.filter(medidor=medidor).order_by("-timestamp_leitura").first()
        estado = estados.get(medidor.medidor_id)
        contagem_estado[estado.estado if estado else "sem_dados"] += 1
        if leitura and leitura.potencia_ativa_trifasica is not None:
            potencia_total += leitura.potencia_ativa_trifasica
            tem_potencia = True
        linhas_medidores.append({
            "medidor": medidor, "estado": estado, "leitura": leitura,
            "alertas_ativos": alertas_por_medidor.get(medidor.medidor_id, 0),
        })

    # pior estado da frota, pra virar 1 badge só no topo -- mesma
    # prioridade problema > atenção > ok que cada EstadoMedidor usa
    # individualmente (apps.monitoramento.tasks).
    if contagem_estado["problema"]:
        estado_frota = "problema"
    elif contagem_estado["atencao"]:
        estado_frota = "atencao"
    elif contagem_estado["ok"]:
        estado_frota = "ok"
    else:
        estado_frota = "sem_dados"

    # sparkline do consumo agregado só quando dá pra confiar no
    # resultado: com 1 medidor ativo, o "agregado" É a série dele.
    # ponytail: com 2+ medidores, somar séries de relógios/timestamps
    # diferentes pede alinhamento por bucket de tempo -- YAGNI
    # enquanto só existe 1 medidor real; fica só o big number até lá.
    consumo_sparkline = None
    com_leitura = [l for l in linhas_medidores if l["leitura"] and l["leitura"].potencia_ativa_trifasica is not None]
    if len(com_leitura) == 1:
        historico = Leitura.objects.filter(medidor=com_leitura[0]["medidor"]).order_by("-timestamp_leitura")[:20]
        consumo_sparkline = [
            {
                "x": timezone.localtime(l.timestamp_leitura).strftime("%H:%M:%S %d/%m/%y"),
                "y": l.potencia_ativa_trifasica / 1000 if l.potencia_ativa_trifasica is not None else None,
            }
            for l in reversed(historico)
        ]

    eventos_ativos = EventoMedidor.objects.filter(ativo=True, medidor__in=medidores)
    return {
        "linhas_medidores": linhas_medidores,
        "total_medidores": len(medidores),
        "contagem_estado": contagem_estado,
        "estado_frota": estado_frota,
        "potencia_total_kw": (potencia_total / 1000) if tem_potencia else None,
        "consumo_sparkline": consumo_sparkline,
        "eventos_ativos": eventos_ativos.select_related("medidor").order_by("-timestamp_inicio")[:10],
        "criticos_ativos": eventos_ativos.filter(severidade="critica").count(),
    }


def dados_status(medidor: Medidor) -> dict:
    """Dashboard completo de 1 medidor (grandezas, tendências, sparklines/
    histogramas, diagnóstico, eventos) pra StatusView e apps.api.StatusAPIView."""
    # últimas 20 leituras (mais recente primeiro) -- reaproveitada pra
    # tendência (compara [0] com [1]) e pro sparkline de cada uma das
    # 5 grandezas do topo do dashboard (ponytail: 20 pontos de 5 em 5
    # min cobre ~1h40, suficiente sem precisar de seletor de período
    # -- isso é o card "Série temporal", que tem seletor próprio).
    ultimas_leituras = list(Leitura.objects.filter(medidor=medidor).order_by("-timestamp_leitura")[:20])
    leitura = ultimas_leituras[0] if ultimas_leituras else None
    leitura_anterior = ultimas_leituras[1] if len(ultimas_leituras) > 1 else None
    energia = LeituraEnergia.objects.filter(medidor=medidor).order_by("-timestamp_leitura").first()
    resultado = ResultadoDiagnostico.objects.filter(medidor=medidor).order_by("-timestamp_resultado").first()
    estado_medidor = EstadoMedidor.objects.filter(medidor=medidor).first()

    dados = {
        "leitura": leitura,
        "energia": energia,
        "resultado": resultado,
        "estado_medidor": estado_medidor,
        "diag": resultado.diagnosticos if resultado else {},
        # ponytail: mais recente primeiro, capado em 20 -- card "Notificações"
        # (templates/painel/status.html) mostra dot colorido por severidade.
        # exclude() tira as pendências de persistência mínima (ativo=False,
        # timestamp_fim=None -- ver apps.monitoramento.tasks.PERSISTENCIA_SEGUNDOS):
        # não é evento de verdade ainda, não deve aparecer na lista.
        "eventos": EventoMedidor.objects.filter(medidor=medidor)
        .exclude(ativo=False, timestamp_fim__isnull=True)
        .order_by("-timestamp_inicio")[:20],
    }

    # eventos ATIVOS agora (tempo real, ~10s) -- usado no rodapé de
    # cada card de domínio ("Alerta: ..." / "Sem alertas"). De propósito
    # não usa `resultado` (ResultadoDiagnostico só grava a cada 5min,
    # ver remoção do card "Severidade" -- mesma defasagem aconteceria aqui).
    eventos_ativos_agora = list(EventoMedidor.objects.filter(medidor=medidor, ativo=True))

    def _alertas_dominio(codigos_dominio):
        ativos_dom = [e for e in eventos_ativos_agora if e.codigo in codigos_dominio]
        if not ativos_dom:
            return {"texto": "Sem alertas", "nivel": None}
        nomes = [NOMES_ANOMALIA.get(e.codigo, e.codigo) for e in ativos_dom]
        nivel = "critica" if any(e.severidade == "critica" for e in ativos_dom) else "precaria"
        return {"texto": "Alerta: " + ", ".join(nomes), "nivel": nivel}

    dados["tensao_alerta"] = _alertas_dominio({"falta_fase", "falta_fase_parcial", "subtensao", "sobretensao", "desbalanceamento_tensao"})
    dados["corrente_alerta"] = _alertas_dominio({"sobrecorrente", "desbalanceamento_corrente"})
    dados["potencia_alerta"] = _alertas_dominio({"fp_baixo", "fluxo_reverso", "carregamento_transformador"})

    def _sparkline(campo, transformar=lambda v: v, fonte=None):
        """{x,y} por leitura (mais antiga primeiro, pro sparkline
        desenhar da esquerda pra direita), x/y pareados pro tooltip
        mostrar quando cada ponto foi coletado, não só o valor.
        `fonte` (default ultimas_leituras) permite reaproveitar pra
        outra lista, ex: ultimas_leituras_energia (LeituraEnergia)."""
        pontos = []
        for l in reversed(fonte if fonte is not None else ultimas_leituras):
            valor = getattr(l, campo)
            pontos.append({
                "x": timezone.localtime(l.timestamp_leitura).strftime("%H:%M:%S %d/%m/%y"),
                "y": transformar(valor) if valor is not None else None,
            })
        return pontos

    def _tendencia_campo(campo, transformar=lambda v: v, obj_atual=_SEM_OBJ, obj_anterior=_SEM_OBJ):
        # bug real corrigido aqui: obj_atual/obj_anterior=None é um valor
        # válido pra passar de propósito (ex: energia_atual ainda não
        # existe, card "Energia & Demanda" antes da 1ª LeituraEnergia) --
        # comparar com None pra decidir "não foi passado" confundia esse
        # caso com "usa o padrão", caindo de volta pra `leitura` (objeto
        # errado, sem os campos de energia) e estourando AttributeError.
        # Sentinela distingue "não passou o argumento" de "passou None".
        obj_atual = leitura if obj_atual is _SEM_OBJ else obj_atual
        obj_anterior = leitura_anterior if obj_anterior is _SEM_OBJ else obj_anterior
        atual = getattr(obj_atual, campo) if obj_atual else None
        anterior = getattr(obj_anterior, campo) if obj_anterior else None
        return _tendencia(
            transformar(atual) if atual is not None else None,
            transformar(anterior) if anterior is not None else None,
        )

    _kw = lambda v: v / 1000  # potência: W -> kW, mesma unidade exibida

    dados["tensao_sparkline"] = _sparkline("tensao_trifasica")
    dados["tensao_tendencia"] = _tendencia_campo("tensao_trifasica")
    dados["corrente_sparkline"] = _sparkline("corrente_trifasica")
    dados["corrente_tendencia"] = _tendencia_campo("corrente_trifasica")
    dados["freq_sparkline"] = _sparkline("frequencia")
    dados["freq_tendencia"] = _tendencia_campo("frequencia")
    dados["fp_sparkline"] = _sparkline("fator_potencia_trifasico")
    dados["fp_tendencia"] = _tendencia_campo("fator_potencia_trifasico")
    dados["potencia_sparkline"] = _sparkline("potencia_ativa_trifasica", _kw)
    dados["potencia_tendencia"] = _tendencia_campo("potencia_ativa_trifasica", _kw)
    dados["potencia_kw"] = _kw(leitura.potencia_ativa_trifasica) if leitura and leitura.potencia_ativa_trifasica is not None else None

    # histograma (barras) por tile do card "Tensão" -- mesma ideia dos
    # sparklines de cima, reaproveitando ultimas_leituras/_sparkline.
    for campo in ("tensao_l1_n", "tensao_l2_n", "tensao_l3_n", "tensao_l1_l2", "tensao_l2_l3", "tensao_l3_l1"):
        dados[f"{campo}_hist"] = _sparkline(campo)
        dados[f"{campo}_tendencia"] = _tendencia_campo(campo)

    # mesmo padrão pros tiles do card "Corrente" (L1/L2/L3).
    for campo in ("corrente_l1", "corrente_l2", "corrente_l3"):
        dados[f"{campo}_hist"] = _sparkline(campo)
        dados[f"{campo}_tendencia"] = _tendencia_campo(campo)

    # mesmo padrão pros tiles do card "Potência" (reativa/aparente --
    # ativa e FP reaproveitam potencia_sparkline/fp_sparkline, já
    # calculados acima pros stat tiles do topo).
    for campo in ("potencia_reativa_trifasica", "potencia_aparente_trifasica"):
        dados[f"{campo}_hist"] = _sparkline(campo)
        dados[f"{campo}_tendencia"] = _tendencia_campo(campo)

    # L1/L2/L3 da aparente já em kVA (mesma unidade do tile, ver _kw acima)
    # -- diferente do trifásico logo acima, que ainda fica em VA/VAr cru.
    for campo in ("potencia_aparente_l1", "potencia_aparente_l2", "potencia_aparente_l3"):
        dados[f"{campo}_hist"] = _sparkline(campo, _kw)
        dados[f"{campo}_tendencia"] = _tendencia_campo(campo, _kw)

    # card "Energia & Demanda" usa LeituraEnergia (série própria, grava
    # a cada 5min via ler_medidor_acumulativas) -- não dá pra reusar
    # ultimas_leituras/leitura, que são do ciclo de 10s de Leitura.
    ultimas_leituras_energia = list(LeituraEnergia.objects.filter(medidor=medidor).order_by("-timestamp_leitura")[:20])
    energia_atual = ultimas_leituras_energia[0] if ultimas_leituras_energia else None
    energia_anterior = ultimas_leituras_energia[1] if len(ultimas_leituras_energia) > 1 else None
    for campo in ("energia_ativa_positiva", "energia_reativa_positiva", "demanda_ativa", "demanda_aparente"):
        dados[f"{campo}_hist"] = _sparkline(campo, fonte=ultimas_leituras_energia)
        dados[f"{campo}_tendencia"] = _tendencia_campo(campo, obj_atual=energia_atual, obj_anterior=energia_anterior)

    # card "Série temporal" -- lista (valor, label) pro <select> do
    # template; dados_serie_temporal usa o mesmo catálogo pra validar
    # o que vem da querystring.
    dados["campos_serie_temporal"] = [(campo, info[0]) for campo, info in CAMPOS_SERIE_TEMPORAL.items()]
    return dados


def dados_serie_temporal(medidor: Medidor, campo: str, periodo: str) -> dict | None:
    """Pontos {x,y} de 1 campo/período pro gráfico "Série temporal" --
    None quando campo/período não batem no catálogo (view devolve 400).
    campo/periodo nunca são confiados direto da querystring antes dessa
    checagem (nunca vira getattr/nome de coluna sem validar primeiro)."""
    if campo not in CAMPOS_SERIE_TEMPORAL or periodo not in PERIODOS_SERIE_TEMPORAL:
        return None
    label, modelo, unidade = CAMPOS_SERIE_TEMPORAL[campo]
    Model = Leitura if modelo == "leitura" else LeituraEnergia
    desde = timezone.now() - PERIODOS_SERIE_TEMPORAL[periodo]
    linhas = (
        Model.objects.filter(medidor=medidor, timestamp_leitura__gte=desde)
        .order_by("timestamp_leitura")
        .values_list("timestamp_leitura", campo)
    )
    # x em epoch ms (eixo datetime do ApexCharts) -- string formatada por
    # ponto deixava o eixo "category": 30d (~6,6k pontos) levava ~28s pra
    # desenhar, e o localtime+strftime por linha era o grosso do tempo da API.
    # ponytail: sem agregação; com coleta de 10s, 30d vira ~260k pontos --
    # aí agregar no banco (date_bin) mirando ~2k pontos.
    pontos = [
        {"x": int(ts.timestamp() * 1000), "y": valor}
        for ts, valor in linhas
        if valor is not None
    ]
    return {"pontos": pontos, "label": label, "unidade": unidade}


EXPORT_MAX_PONTOS = 4000  # 7 dias a cada 5 min = ~2.000 pontos: nunca decima na prática


def _decimar_min_max(serie, bloco):
    """Reduz a série guardando o mínimo e o máximo de cada bloco (em ordem
    cronológica): a linha continua passando pelos extremos reais, o que a
    média por bloco não garante."""
    saida = []
    for k in range(0, len(serie), bloco):
        parte = serie[k:k + bloco]
        extremos = {min(parte, key=lambda p: p[1]), max(parte, key=lambda p: p[1])}
        saida.extend(sorted(extremos, key=lambda p: p[0]))
    return saida


def _agrupar_media(serie, passo_min):
    """Média por intervalo fixo (alinhado às horas cheias; 1440 = dia local).
    Cada ponto fica na hora de início do intervalo."""
    grupos: dict = {}
    for ts, v in serie:
        if passo_min >= 1440:
            local = timezone.localtime(ts)
            chave = local.replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            base = int(ts.timestamp() // (passo_min * 60)) * passo_min * 60
            chave = datetime.fromtimestamp(base, tz=ts.tzinfo)
        grupos.setdefault(chave, []).append(v)
    return [(k, sum(vs) / len(vs)) for k, vs in grupos.items()]


def dados_export(medidor: Medidor, campos: list[str], inicio, fim, passo_min: int = 0) -> list[dict]:
    """Estatísticas e pontos de cada campo pro PDF do Export. Máx/mín/média
    saem de TODAS as leituras do período; o gráfico usa todas as leituras
    (cada ponto é uma leitura real, então a linha toca o máximo e o mínimo) e
    só acima de EXPORT_MAX_PONTOS decima guardando mín./máx. de cada bloco.
    Com `passo_min` > 0 (escala escolhida) cada ponto é a média do intervalo;
    aí máx./mín. são os do GRÁFICO (a linha toca neles) e a média continua
    a de todas as leituras. "amostras" é sempre a contagem bruta. `campos` precisa já estar
    validado contra CAMPOS_SERIE_TEMPORAL (vira nome de coluna)."""
    resultado = []
    for modelo_nome, Model in (("leitura", Leitura), ("energia", LeituraEnergia)):
        escolhidos = [c for c in campos if CAMPOS_SERIE_TEMPORAL[c][1] == modelo_nome]
        if not escolhidos:
            continue
        linhas = list(
            Model.objects.filter(medidor=medidor, timestamp_leitura__gte=inicio, timestamp_leitura__lte=fim)
            .order_by("timestamp_leitura")
            .values_list("timestamp_leitura", *escolhidos)
        )
        for i, campo in enumerate(escolhidos, start=1):
            serie = [(l[0], l[i]) for l in linhas if l[i] is not None]
            label, _, unidade = CAMPOS_SERIE_TEMPORAL[campo]
            item = {"campo": campo, "label": label, "unidade": unidade, "amostras": len(serie), "pontos": []}
            if serie:
                media_bruta = sum(v for _, v in serie) / len(serie)
                plotada = _agrupar_media(serie, passo_min) if passo_min else serie
                maximo = max(plotada, key=lambda p: p[1])
                minimo = min(plotada, key=lambda p: p[1])
                bloco = -(-len(plotada) // EXPORT_MAX_PONTOS)
                if passo_min:
                    item["passo_s"] = passo_min * 60
                    item["agrupado"] = True
                else:
                    # passo entre leituras = mediana dos intervalos (robusta a buracos na coleta)
                    difs = sorted((b[0] - a[0]).total_seconds() for a, b in zip(serie, serie[1:]))
                    if difs:
                        item["passo_s"] = max(60, round(difs[len(difs) // 2] / 60) * 60) * bloco
                item["bloco"] = bloco
                item["pontos"] = plotada if bloco == 1 else _decimar_min_max(plotada, bloco)
                item.update(
                    maximo=maximo, minimo=minimo, media=media_bruta,
                )
            resultado.append(item)
    ordem = {c: n for n, c in enumerate(campos)}
    return sorted(resultado, key=lambda r: ordem[r["campo"]])


def linhas_export(medidor: Medidor, campos: list[str], inicio, fim) -> dict:
    """Todas as linhas do período, sem agregar, pro XLSX/CSV. Devolve
    {"leitura": (campos, linhas), "energia": (campos, linhas)} só pros tipos
    que têm campo escolhido; cada linha é (timestamp, valor, ...). `campos`
    precisa já estar validado contra CAMPOS_SERIE_TEMPORAL."""
    saida = {}
    for tipo, Model in (("leitura", Leitura), ("energia", LeituraEnergia)):
        escolhidos = [c for c in campos if CAMPOS_SERIE_TEMPORAL[c][1] == tipo]
        if escolhidos:
            linhas = (
                Model.objects.filter(medidor=medidor, timestamp_leitura__gte=inicio, timestamp_leitura__lte=fim)
                .order_by("timestamp_leitura")
                .values_list("timestamp_leitura", *escolhidos)
                .iterator()
            )
            saida[tipo] = (escolhidos, linhas)
    return saida


NOMES_ALERTA = {
    "falta_fase": "Falta de Fase",
    "falta_fase_parcial": "Falta de Fase Parcial",
    "subtensao": "Subtensão",
    "sobretensao": "Sobretensão",
    "desbalanceamento_tensao": "Desbalanceamento de Tensão",
    "desbalanceamento_corrente": "Desbalanceamento de Corrente",
    "sobrecorrente": "Sobrecorrente",
    "frequencia_fora_faixa": "Frequência Fora da Faixa",
    "fp_baixo": "Fator de Potência Baixo",
    "fluxo_reverso": "Fluxo Reverso",
    "carregamento_transformador": "Carregamento do Transformador",
    "comunicacao_perdida": "Comunicação Perdida",
}
SEVERIDADES_ALERTA = {"critica": "Crítica", "precaria": "Precária"}


def eventos_export(medidor: Medidor, inicio, fim) -> list[dict]:
    """Notificações do período (1 por evento, pelo início), já normalizadas
    ou não -- o PDF mostra como "alertas", sem linha de normalização. Nome
    com acento (pelo código) e detalhe/severidade do alerta ORIGINAL: o
    fechamento reescreve a mensagem, então vêm de metadata["detalhe"]
    (diagnostico.detalhar_alerta, gravado na abertura) e metadata["alerta_*"]
    (guardado por services.gravar_evento_medidor); eventos fechados antes
    dessa mudança não têm detalhe nem severidade (""). Pendências de
    persistência ficam de fora, como no card Notificações."""
    eventos = (
        EventoMedidor.objects.filter(medidor=medidor, timestamp_inicio__gte=inicio, timestamp_inicio__lte=fim)
        .exclude(ativo=False, timestamp_fim__isnull=True)
        .order_by("timestamp_inicio")
    )
    eventos = list(eventos)
    sem_detalhe = [e for e in eventos if not e.metadata.get("detalhe") and e.codigo != "comunicacao_perdida"]
    reconstruir = _reconstruidor(medidor, sem_detalhe)
    resultado = []
    for e in eventos:
        original = e.metadata.get("alerta_mensagem") or (e.mensagem if e.ativo else "")
        severidade = e.metadata.get("alerta_severidade") or (e.severidade if e.ativo else "")
        detalhe = e.metadata.get("detalhe") or original.partition(" - ")[2]
        if not e.metadata.get("detalhe"):
            if e.codigo == "comunicacao_perdida":
                detalhe, severidade = "Sem resposta do medidor/gateway", severidade or "critica"
            else:
                estimado = reconstruir(e)
                if estimado:
                    detalhe = estimado[0] or detalhe
                    severidade = severidade or estimado[1]
        resultado.append({
            "inicio": e.timestamp_inicio, "fim": e.timestamp_fim,
            "alerta": NOMES_ALERTA.get(e.codigo, e.codigo.replace("_", " ").title()),
            "detalhe": detalhe,
            "severidade": SEVERIDADES_ALERTA.get(severidade, ""),
            "ativo": e.ativo,
        })
    return resultado


RECONSTRUCAO_TOLERANCIA = timedelta(minutes=10)


def _reconstruidor(medidor, eventos):
    """Devolve f(evento) -> (detalhe, severidade) ou None, estimando pela
    leitura gravada mais próxima do início do alerta (a 5 min de intervalo,
    no máximo 10 min de distância) -- só pra eventos de antes de o detalhe
    ser gravado na abertura. O diagnóstico é reaplicado nessa leitura."""
    if not eventos:
        return lambda e: None
    campos = [
        f.name for f in Leitura._meta.get_fields()
        if getattr(f, "get_internal_type", lambda: "")() == "FloatField"
    ]
    leituras = list(
        Leitura.objects.filter(
            medidor=medidor,
            timestamp_leitura__gte=min(e.timestamp_inicio for e in eventos) - RECONSTRUCAO_TOLERANCIA,
            timestamp_leitura__lte=max(e.timestamp_inicio for e in eventos) + RECONSTRUCAO_TOLERANCIA,
        ).order_by("timestamp_leitura").values("timestamp_leitura", *campos)
    )
    instantes = [l["timestamp_leitura"] for l in leituras]
    limites = carregar_limites(medidor.medidor_id)

    def reconstruir(e):
        i = bisect_left(instantes, e.timestamp_inicio)
        candidatas = [j for j in (i - 1, i) if 0 <= j < len(leituras)]
        if not candidatas:
            return None
        j = min(candidatas, key=lambda k: abs(instantes[k] - e.timestamp_inicio))
        if abs(instantes[j] - e.timestamp_inicio) > RECONSTRUCAO_TOLERANCIA:
            return None
        dados = {c: (v, None) for c, v in leituras[j].items() if c != "timestamp_leitura" and v is not None}
        _, criticas, precarias = avaliar(dados, limites)
        texto = detalhar_alerta(e.codigo, dados, limites)
        if not texto:
            return None
        hora = timezone.localtime(instantes[j]).strftime("%d/%m %H:%M")
        severidade = "critica" if e.codigo in criticas else "precaria" if e.codigo in precarias else ""
        return f"{texto} (estimado pela leitura de {hora})", severidade

    return reconstruir
