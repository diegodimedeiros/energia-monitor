"""Diagnóstico elétrico derivado das grandezas já lidas do medidor.

O iKron-03 só reporta um bit de erro (33901: inversão/falta de fase). O resto
do diagnóstico é calculado aqui a partir das instantâneas -- tensão, corrente,
frequência, FP -- comparando com limiares.

Severidade em 3 níveis, seguindo o PRODIST Módulo 8 (REN ANEEL 956/2021,
Anexo 8.A) e a REN ANEEL 1.000/2021 (revogou a REN 414/2010 em 7/dez/2021):

- 0 = adequada (nada a reportar)
- 1 = precária  -> estado do medidor vira "atencao" (não dispara alarme crítico)
- 2 = crítica   -> estado "problema"

Faixas usadas (sistema 380/220 V, ponto de conexão Vn ≤ 1 kV):

| Grandeza                | adequada (0)   | precária (1)          | crítica (2)        | fonte |
|-------------------------|----------------|-----------------------|--------------------|-------|
| Tensão fase-neutro      | 202–231 V      | 191–202 / 231–233 V   | <191 / >233 V      | Tab. de tensão, Vn ≤ 1 kV |
| Frequência              | 59,9–60,1 Hz   | 59,9–60,1 até crítica | <58,5 / >61,5 Hz   | item 8 |
| Desequilíbrio de tensão | ≤ 3,0 %        | —                     | > 3,0 %            | Tabela 3, Vn ≤ 2,3 kV |
| Fator de potência       | ≥ 0,92         | —                     | < 0,92             | item 41 / REN 1.000/2021 art. 302 |

O limiar de FP (art. 302) só vale pra unidade consumidora do grupo A (média/
alta tensão) -- grupo B nem tem fator de potência de referência (art. 303).
Não avaliado aqui porque todo medidor deste projeto é um QGBT (sempre
grupo A); se um dia monitorar um ponto de baixa tensão/grupo B, o `fp_baixo`
deixa de fazer sentido regulatório pra ele.

Falta de fase, sobrecorrente e fluxo reverso são sempre críticos. Desequilíbrio
de CORRENTE não tem base regulatória (é da carga, não do fornecimento) -- 15 %
é prática de engenharia (ordem NEMA MG-1) e entra como crítico.

`falta_fase` = as 3 fases caíram juntas (interrupção total no ponto de
medição); `falta_fase_parcial` = só 1 ou 2 (informa quais em
`diag_falta_fase_fases`). `carregamento_transformador` (50%/70% de
`transformador_kva_nominal`, total ou por fase) só é avaliado se o kVA
nominal do transformador estiver cadastrado.

Limiares sobrescritíveis por medidor via `apps.medidores.models.LimiteDiagnostico`.
"""
from apps.medidores.models import LimiteDiagnostico

LIMITES_PADRAO = {
    "tensao_nominal_fn": 220.0,        # V fase-neutro (sistema 380/220)
    "tensao_min_pu": 0.92,             # 202 V -> abaixo = precária
    "tensao_max_pu": 1.05,             # 231 V -> acima = precária
    "tensao_critica_min_pu": 0.87,     # 191 V -> abaixo = crítica
    "tensao_critica_max_pu": 1.06,     # 233 V -> acima = crítica
    "freq_min_hz": 59.9,              # PRODIST regime permanente
    "freq_max_hz": 60.1,
    "freq_critica_min_hz": 58.5,
    "freq_critica_max_hz": 61.5,
    "fp_min": 0.92,                    # REN 1.000/2021 art. 302 / PRODIST item 41
    "desbal_tensao_max_pct": 3.0,      # PRODIST Tabela 3, Vn <= 2,3 kV
    "desbal_corrente_max_pct": 15.0,   # sem base regulatória -- prática de eng.
    "corrente_nominal_a": None,        # sobrecorrente só avaliada se definida
    "checar_fluxo_reverso": True,
    "transformador_kva_nominal": None,  # carregamento só avaliado se definido
    "carregamento_alerta_pu": 0.5,      # 50% da potência nominal -- precária
    "carregamento_critico_pu": 0.7,     # 70% da potência nominal -- crítica
}

# Toda leitura grava as 9 flags como severidade (0.0 adequada / 1.0 precária /
# 2.0 crítica), mesmo quando 0 -- histórico consistente.
# ponytail: grava as 9 todo ciclo; se o volume incomodar, gravar só as != 0.
ANOMALIAS = (
    "falta_fase", "falta_fase_parcial", "subtensao", "sobretensao", "desbalanceamento_tensao",
    "desbalanceamento_corrente", "sobrecorrente", "frequencia_fora_faixa",
    "fp_baixo", "fluxo_reverso", "carregamento_transformador",
)

_CAMPOS_LIMITE = [c for c in LIMITES_PADRAO if c != "checar_fluxo_reverso"] + ["checar_fluxo_reverso"]


def carregar_limites(medidor_id: str) -> dict | None:
    """Overrides de limiar para o medidor, ou None (usa LIMITES_PADRAO)."""
    try:
        limite = LimiteDiagnostico.objects.get(medidor_id=medidor_id)
    except LimiteDiagnostico.DoesNotExist:
        return None
    return {campo: getattr(limite, campo) for campo in _CAMPOS_LIMITE}


def _desbalanceamento(valores: list[float | None]) -> float | None:
    """% de desvio máximo em relação à média (método NEMA)."""
    vals = [v for v in valores if v is not None]
    if len(vals) < 3:
        return None
    media = sum(vals) / len(vals)
    if media == 0:
        return None
    return max(abs(v - media) for v in vals) / media * 100


_FASES = ("L1", "L2", "L3")


def _fase_pior(valores: list[float | None]) -> tuple[str, float] | None:
    """Qual das 3 fases (na ordem L1/L2/L3) mais se afasta da média, e o
    valor medido nela -- usado pra enriquecer a mensagem do evento
    ("Desbalanceamento Corrente (L2: 91.9A)"), não afeta o cálculo de
    severidade."""
    vals = [(i, v) for i, v in enumerate(valores) if v is not None]
    if len(vals) < 3:
        return None
    media = sum(v for _, v in vals) / len(vals)
    if media == 0:
        return None
    idx, valor = max(vals, key=lambda iv: abs(iv[1] - media))
    return _FASES[idx], valor


def _sev_faixa(valor: float, ad_min: float, ad_max: float,
               cr_min: float, cr_max: float) -> int:
    """0 dentro de [ad_min, ad_max]; 2 fora de [cr_min, cr_max]; 1 no meio."""
    if valor < cr_min or valor > cr_max:
        return 2
    if valor < ad_min or valor > ad_max:
        return 1
    return 0


def avaliar(
    leituras: dict[str, tuple[float, str | None]],
    limites: dict | None = None,
) -> tuple[dict[str, tuple[float, str | None]], list[str], list[str]]:
    """Recebe o dict de instantâneas (campo -> (valor, unidade)).
    Devolve (campos diag_* p/ gravar, anomalias críticas, anomalias precárias).
    """
    lim = {**LIMITES_PADRAO, **(limites or {})}
    val = lambda c: leituras[c][0] if c in leituras and leituras[c][0] is not None else None

    sev: dict[str, int] = {n: 0 for n in ANOMALIAS}
    diag: dict[str, tuple[float, str | None]] = {}

    vnom = lim["tensao_nominal_fn"]
    vfn = [v for v in (val("tensao_l1_n"), val("tensao_l2_n"), val("tensao_l3_n")) if v is not None]
    if vfn:
        # falta_fase = as 3 fases caíram juntas (interrupção total, item 1
        # do pedido do cliente); falta_fase_parcial = só 1 ou 2 (item 2,
        # antes ficava misturado com o caso acima -- "qualquer fase < 50%"
        # já marcava falta_fase, mesmo com as outras 2 normais).
        ausentes = [
            f for f, v in zip(_FASES, (val("tensao_l1_n"), val("tensao_l2_n"), val("tensao_l3_n")))
            if v is not None and v < vnom * 0.5
        ]
        if len(ausentes) == 3:
            sev["falta_fase"] = 2
        elif ausentes:
            sev["falta_fase_parcial"] = 2
            diag["diag_falta_fase_fases"] = (",".join(ausentes), None)

        piores = [
            _sev_faixa(v, vnom * lim["tensao_min_pu"], vnom * lim["tensao_max_pu"],
                       vnom * lim["tensao_critica_min_pu"], vnom * lim["tensao_critica_max_pu"])
            for v in vfn
        ]
        menor, maior = min(vfn), max(vfn)
        if menor < vnom * lim["tensao_min_pu"]:
            sev["subtensao"] = max(p for v, p in zip(vfn, piores) if v == menor)
        if maior > vnom * lim["tensao_max_pu"]:
            sev["sobretensao"] = max(p for v, p in zip(vfn, piores) if v == maior)

    vfases = [val("tensao_l1_n"), val("tensao_l2_n"), val("tensao_l3_n")]
    db_v = _desbalanceamento(vfases)
    if db_v is not None:
        diag["diag_desbal_tensao_pct"] = (round(db_v, 2), "%")
        # fase/valor calculados sempre que dá pra calcular (não só quando
        # crítico) -- tasks.py usa isso tanto pra abrir quanto pra fechar
        # o evento (mensagem de "normalizado" também mostra o valor atual).
        pior = _fase_pior(vfases)
        if pior:
            diag["diag_desbal_tensao_fase"] = (pior[0], None)
            diag["diag_desbal_tensao_valor"] = (round(pior[1], 1), "V")
        if db_v > lim["desbal_tensao_max_pct"]:
            sev["desbalanceamento_tensao"] = 2

    ifases = [val("corrente_l1"), val("corrente_l2"), val("corrente_l3")]
    db_i = _desbalanceamento(ifases)
    if db_i is not None:
        diag["diag_desbal_corrente_pct"] = (round(db_i, 2), "%")
        pior = _fase_pior(ifases)
        if pior:
            diag["diag_desbal_corrente_fase"] = (pior[0], None)
            diag["diag_desbal_corrente_valor"] = (round(pior[1], 1), "A")
        if db_i > lim["desbal_corrente_max_pct"]:
            sev["desbalanceamento_corrente"] = 2

    inom = lim["corrente_nominal_a"]
    if inom:
        fases_sobrecorrente = [f for f, v in zip(_FASES, ifases) if v is not None and v > inom]
        trifasica = val("corrente_trifasica")
        if fases_sobrecorrente or (trifasica is not None and trifasica > inom):
            sev["sobrecorrente"] = 2
            if fases_sobrecorrente:
                diag["diag_sobrecorrente_fases"] = (",".join(fases_sobrecorrente), None)

    kva_nom = lim["transformador_kva_nominal"]
    if kva_nom:
        s_total = val("potencia_aparente_trifasica")
        s_fases = [val("potencia_aparente_l1"), val("potencia_aparente_l2"), val("potencia_aparente_l3")]
        percentuais_pu = [abs(s) / 1000 / kva_nom for s in [s_total, *s_fases] if s is not None]
        if percentuais_pu:
            pior_pu = max(percentuais_pu)
            diag["diag_carregamento_transformador_pct"] = (round(pior_pu * 100, 1), "%")
            if pior_pu >= lim["carregamento_critico_pu"]:
                sev["carregamento_transformador"] = 2
            elif pior_pu >= lim["carregamento_alerta_pu"]:
                sev["carregamento_transformador"] = 1

    freq = val("frequencia")
    if freq is not None and freq > 0:
        sev["frequencia_fora_faixa"] = _sev_faixa(
            freq, lim["freq_min_hz"], lim["freq_max_hz"],
            lim["freq_critica_min_hz"], lim["freq_critica_max_hz"],
        )

    fp = val("fator_potencia_trifasico")
    if fp is not None and 0 < abs(fp) < lim["fp_min"]:
        sev["fp_baixo"] = 2

    pot = val("potencia_ativa_trifasica")
    if lim["checar_fluxo_reverso"] and pot is not None and pot < -50:
        sev["fluxo_reverso"] = 2

    criticas = [n for n in ANOMALIAS if sev[n] == 2]
    precarias = [n for n in ANOMALIAS if sev[n] == 1]

    diag["diag_severidade"] = (float(max(sev.values(), default=0)), None)
    diag["diag_anomalias"] = (float(len(criticas) + len(precarias)), None)
    for nome in ANOMALIAS:
        diag[f"diag_{nome}"] = (float(sev[nome]), None)

    return diag, criticas, precarias


def _n(v: float, casas: int = 1) -> str:
    return f"{v:.{casas}f}".replace(".", ",")


def _por_fase(leituras, campos) -> list[tuple[str, float]]:
    return [
        (f, leituras[c][0]) for f, c in zip(_FASES, campos)
        if c in leituras and leituras[c][0] is not None
    ]


def detalhar_alerta(codigo: str, leituras: dict, limites: dict | None = None) -> str:
    """Texto do Export com ONDE e QUANTO: fases afetadas (L1/L2/L3), valores
    medidos nas 3 fases e o limite violado. Gravado em metadata["detalhe"]
    do evento quando ele abre. Vazio se não há o que detalhar."""
    lim = {**LIMITES_PADRAO, **(limites or {})}
    vnom = lim["tensao_nominal_fn"]
    tensoes = _por_fase(leituras, ("tensao_l1_n", "tensao_l2_n", "tensao_l3_n"))
    correntes = _por_fase(leituras, ("corrente_l1", "corrente_l2", "corrente_l3"))
    todas = lambda pares, un: " | ".join(f"{f} {_n(v)} {un}" for f, v in pares)

    def afetadas(pares, pred, un, limite_txt):
        ruins = [(f, v) for f, v in pares if pred(v)]
        outras = [(f, v) for f, v in pares if not pred(v)]
        txt = "Fase " if len(ruins) == 1 else "Fases "
        txt += ", ".join(f"{f} {_n(v)} {un}" for f, v in ruins) + f" ({limite_txt})"
        return txt + (f". Demais: {todas(outras, un)}" if outras else "")

    if codigo == "subtensao" and tensoes:
        lm = vnom * lim["tensao_min_pu"]
        return afetadas(tensoes, lambda v: v < lm, "V", f"mínimo {_n(lm)} V")
    if codigo == "sobretensao" and tensoes:
        lm = vnom * lim["tensao_max_pu"]
        return afetadas(tensoes, lambda v: v > lm, "V", f"máximo {_n(lm)} V")
    if codigo in ("falta_fase", "falta_fase_parcial") and tensoes:
        lm = vnom * 0.5
        return "Sem tensão. " + afetadas(tensoes, lambda v: v < lm, "V", f"abaixo de {_n(lm)} V")
    if codigo in ("desbalanceamento_tensao", "desbalanceamento_corrente"):
        pares, un, limite = (
            (tensoes, "V", lim["desbal_tensao_max_pct"]) if codigo.endswith("tensao")
            else (correntes, "A", lim["desbal_corrente_max_pct"])
        )
        if len(pares) == 3:
            media = sum(v for _, v in pares) / 3
            if media:
                fase, valor = max(pares, key=lambda p: abs(p[1] - media))
                desvio = (valor - media) / media * 100
                return (f"{todas(pares, un)}. Média {_n(media)} {un}. "
                        f"Maior desvio: {fase} ({_n(desvio)}% da média; limite {_n(limite)}%)")
    if codigo == "sobrecorrente" and lim["corrente_nominal_a"]:
        inom = lim["corrente_nominal_a"]
        ruins = [(f, v) for f, v in correntes if v > inom]
        if ruins:
            return f"Acima de {_n(inom)} A: " + ", ".join(f"{f} {_n(v)} A" for f, v in ruins)
    if codigo == "frequencia_fora_faixa" and leituras.get("frequencia", (None,))[0]:
        return f"{_n(leituras['frequencia'][0], 2)} Hz (faixa {_n(lim['freq_min_hz'], 2)} a {_n(lim['freq_max_hz'], 2)} Hz)"
    if codigo == "fp_baixo" and leituras.get("fator_potencia_trifasico", (None,))[0] is not None:
        return f"Fator de potência {_n(leituras['fator_potencia_trifasico'][0], 3)} (mínimo {_n(lim['fp_min'], 2)})"
    if codigo == "fluxo_reverso" and leituras.get("potencia_ativa_trifasica", (None,))[0] is not None:
        return f"Potência ativa {_n(leituras['potencia_ativa_trifasica'][0] / 1000, 1)} kW (sentido reverso)"
    if codigo == "carregamento_transformador":
        return "Carregamento do transformador acima do limite"
    return ""
