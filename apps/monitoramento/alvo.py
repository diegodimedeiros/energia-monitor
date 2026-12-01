"""Aba "Alvo" do Export: busca as leituras que batem uma regra (até 3
condições com E) e resume por dia ou lista cada leitura."""
from django.db.models import Q
from django.utils import timezone

from .models import Leitura, LeituraEnergia
from .selectors import CAMPOS_SERIE_TEMPORAL

OPERADORES = {">": "gt", ">=": "gte", "<": "lt", "<=": "lte", "=": "exact"}
MAX_CONDICOES = 3
MAX_LINHAS_TELA = 1000
MAX_LINHAS_EXPORT = 100_000  # modo leitura: acima disso a lista estoura a memória do container


class AlvoInvalido(ValueError):
    """Mensagem já pronta pro usuário."""


def validar_condicoes(brutas) -> list[tuple[str, str, float]]:
    """`brutas`: lista de (campo, operador, valor_texto); linhas totalmente
    vazias são ignoradas. Campo e operador só passam se estiverem nas listas
    fixas (o campo vira nome de coluna). Todos do mesmo grupo (leitura OU
    energia): as duas tabelas têm horários diferentes, E entre elas não faz
    sentido."""
    condicoes = []
    for campo, operador, valor in brutas:
        if not campo and not valor.strip():
            continue
        if campo not in CAMPOS_SERIE_TEMPORAL or operador not in OPERADORES:
            raise AlvoInvalido("Condição inválida: escolha o campo e o operador.")
        try:
            numero = float(valor.strip().replace(",", "."))
        except ValueError:
            raise AlvoInvalido("Informe um valor numérico em cada condição.") from None
        condicoes.append((campo, operador, numero))
    if not condicoes:
        raise AlvoInvalido("Monte pelo menos uma condição.")
    if len({CAMPOS_SERIE_TEMPORAL[c][1] for c, _, _ in condicoes}) > 1:
        raise AlvoInvalido("Use campos do mesmo grupo: leituras ou energia/demanda, sem misturar.")
    return condicoes


def _rotulo(campo):
    label, _, un = CAMPOS_SERIE_TEMPORAL[campo]
    return f"{label} ({un})" if un else label


def descrever(condicoes) -> str:
    return " E ".join(f"{CAMPOS_SERIE_TEMPORAL[c][0]} {op} {str(v).rstrip('0').rstrip('.').replace('.', ',')}" for c, op, v in condicoes)


def buscar_alvo(medidor, condicoes, inicio, fim, por_dia=True, limite_linhas=None) -> dict:
    """Devolve {"resumo": {...}, "cabecalho": [...], "linhas": [[...]]}.
    Uma passada só pelo banco (iterator), agregando por dia em Python.
    `limite_linhas` (só modo leitura): guarda no máximo essas linhas, mas
    continua contando todas as leituras e dias do resumo."""
    Model = Leitura if CAMPOS_SERIE_TEMPORAL[condicoes[0][0]][1] == "leitura" else LeituraEnergia
    base = Model.objects.filter(medidor=medidor, timestamp_leitura__gte=inicio, timestamp_leitura__lte=fim)
    filtro = Q()
    for campo, op, valor in condicoes:
        filtro &= Q(**{f"{campo}__{OPERADORES[op]}": valor})
    campos = list(dict.fromkeys(c for c, _, _ in condicoes))
    achadas = base.filter(filtro).order_by("timestamp_leitura").values_list("timestamp_leitura", *campos).iterator()

    campo0, op0, _ = condicoes[0]
    maior = op0 in (">", ">=")
    menor = op0 in ("<", "<=")
    nome_pico = "Pico" if maior else "Mínimo" if menor else "Valor"
    dias: dict = {}
    leituras = []
    dias_leitura = set()
    total_achadas = 0
    for ts, *valores in achadas:
        total_achadas += 1
        v0 = valores[0]
        if por_dia:
            d = timezone.localtime(ts).date()
            est = dias.get(d)
            if est is None:
                dias[d] = {"n": 1, "primeira": ts, "ultima": ts, "extremo": (ts, v0)}
            else:
                est["n"] += 1
                est["ultima"] = ts
                if (maior and v0 > est["extremo"][1]) or (menor and v0 < est["extremo"][1]):
                    est["extremo"] = (ts, v0)
        else:
            dias_leitura.add(timezone.localtime(ts).date())
            if limite_linhas is None or len(leituras) < limite_linhas:
                leituras.append([timezone.localtime(ts).replace(tzinfo=None), *(round(v, 3) for v in valores)])

    hora = lambda ts: timezone.localtime(ts).strftime("%H:%M")
    if por_dia:
        cabecalho = ["Dia", "Leituras", "Primeira", "Última", f"{nome_pico} — {_rotulo(campo0)}", "Quando"]
        linhas = [
            [d.strftime("%d/%m/%Y"), e["n"], hora(e["primeira"]), hora(e["ultima"]), round(e["extremo"][1], 3),
             timezone.localtime(e["extremo"][0]).strftime("%d/%m/%Y %H:%M")]
            for d, e in sorted(dias.items())
        ]
    else:
        cabecalho = ["Data/hora"] + [_rotulo(c) for c in campos]
        linhas = leituras
    return {
        "resumo": {
            "regra": descrever(condicoes), "dias": len(dias) if por_dia else len(dias_leitura),
            "leituras": total_achadas, "total_periodo": base.count(),
        },
        "cabecalho": cabecalho, "linhas": linhas, "por_dia": por_dia,
    }
