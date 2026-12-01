"""Regras do Export (aba "Exportar dados" e aba "Alvo") compartilhadas entre
a view Django do painel interno (core/urls.py) e a API do dashboard público
(apps/api/views.py): validação dos parâmetros, limites e geração dos
arquivos. Os parâmetros chegam como QueryDict (get/getlist). Erro de
validação = AlvoInvalido (ValueError) com a mensagem pronta pro usuário; nenhum valor
recebido vira nome de coluna sem passar pelo catálogo CAMPOS_SERIE_TEMPORAL."""
from collections import namedtuple
from datetime import timedelta

from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.medidores.models import Medidor

from .alvo import MAX_CONDICOES, MAX_LINHAS_EXPORT, MAX_LINHAS_TELA, AlvoInvalido, buscar_alvo, validar_condicoes
from .exportacao import gerar_xlsx, gerar_xlsx_tabela, gerar_zip_csv, gerar_zip_csv_tabela
from .relatorio_pdf import gerar_pdf, gerar_pdf_alvo
from .selectors import CAMPOS_SERIE_TEMPORAL, dados_export, eventos_export, linhas_export

EXPORT_MAX_DIAS = 7
ALVO_MAX_DIAS = 1825  # 5 anos, igual à retenção de leituras
# escala do gráfico do PDF, em minutos por ponto (0 = cada leitura)
EXPORT_ESCALAS = {0: "Cada leitura (5 em 5 min)", 15: "15 em 15 minutos", 30: "30 em 30 minutos",
                  60: "Hora em hora", 180: "3 em 3 horas", 360: "6 em 6 horas", 1440: "Dia a dia"}
EXPORT_CAMPOS_PADRAO = ("tensao_trifasica", "corrente_trifasica", "potencia_ativa_trifasica")
FORMATOS = ("pdf", "xlsx", "csv")

def resposta_http(arquivo):
    resposta = HttpResponse(arquivo.conteudo, content_type=arquivo.tipo)
    resposta["Content-Disposition"] = f'attachment; filename="{arquivo.nome}"'
    return resposta


Arquivo = namedtuple("Arquivo", "conteudo tipo nome")
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def parse_periodo(get, max_dias):
    """(inicio, fim) aware a partir de ?inicio=&fim= (datetime-local, horário de Brasília)."""
    datas = []
    for nome in ("inicio", "fim"):
        valor = parse_datetime(get.get(nome, ""))
        if valor is None:
            raise AlvoInvalido("Informe a data/hora inicial e final.")
        datas.append(timezone.make_aware(valor) if timezone.is_naive(valor) else valor)
    inicio, fim = datas
    if fim <= inicio:
        raise AlvoInvalido("A data final precisa ser depois da inicial.")
    if fim - inicio > timedelta(days=max_dias):
        raise AlvoInvalido(f"Período máximo de {max_dias} dias." if max_dias < 365 else "Período máximo de 5 anos.")
    return inicio, fim


def _medidor(get):
    medidor = Medidor.objects.filter(medidor_id=get.get("medidor", ""), ativo=True).first()
    if medidor is None:
        raise AlvoInvalido("Escolha um medidor ativo.")
    return medidor


def _nome(prefixo, medidor, inicio, fim):
    return f"{prefixo}-{medidor.medidor_id}-{timezone.localtime(inicio):%Y%m%d}-{timezone.localtime(fim):%Y%m%d}"


def export_dados(get) -> Arquivo:
    """Aba "Exportar dados": valida e gera PDF, XLSX ou zip de CSV."""
    medidor = _medidor(get)
    campos = [c for c in dict.fromkeys(get.getlist("campos")) if c in CAMPOS_SERIE_TEMPORAL]
    notificacoes = "notificacoes" in get
    formato = get.get("formato", "pdf")
    if formato not in FORMATOS:
        raise AlvoInvalido("Formato inválido.")
    try:
        escala = int(get.get("escala", "0"))
    except ValueError:  # int() do texto recebido
        escala = -1
    if escala not in EXPORT_ESCALAS:
        raise AlvoInvalido("Escala inválida.")
    if not campos and not notificacoes:
        raise AlvoInvalido("Marque pelo menos um campo ou as notificações.")
    inicio, fim = parse_periodo(get, EXPORT_MAX_DIAS)
    base = _nome("relatorio", medidor, inicio, fim)
    if formato == "pdf":
        itens = dados_export(medidor, campos, inicio, fim, escala)
        alertas = eventos_export(medidor, inicio, fim) if notificacoes else None
        return Arquivo(gerar_pdf(medidor, itens, inicio, fim, len(CAMPOS_SERIE_TEMPORAL), alertas), "application/pdf", f"{base}.pdf")
    linhas = linhas_export(medidor, campos, inicio, fim)
    eventos = eventos_export(medidor, inicio, fim) if notificacoes else None
    if formato == "xlsx":
        return Arquivo(gerar_xlsx(linhas, eventos), _XLSX, f"{base}.xlsx")
    return Arquivo(gerar_zip_csv(linhas, eventos), "application/zip", f"{base}.zip")


def alvo(get):
    """Aba "Alvo". `acao=buscar` devolve o resultado (dict, cortado em
    MAX_LINHAS_TELA); `acao=exportar` devolve um Arquivo. AlvoInvalido com a
    mensagem pro usuário."""
    medidor = _medidor(get)
    formato = get.get("formato", "pdf")
    modo = get.get("modo", "dia")
    if formato not in FORMATOS or modo not in ("dia", "leitura"):
        raise AlvoInvalido("Formato ou modo inválido.")
    acao = get.get("acao", "buscar")
    if acao not in ("buscar", "exportar"):
        raise AlvoInvalido("Ação inválida.")
    condicoes = validar_condicoes(
        [(get.get(f"campo{n}", ""), get.get(f"op{n}", ""), get.get(f"valor{n}", "")) for n in range(MAX_CONDICOES)]
    )
    inicio, fim = parse_periodo(get, ALVO_MAX_DIAS)
    # só limite+1 linhas ficam na memória (a +1 marca o corte)
    limite = MAX_LINHAS_TELA if acao == "buscar" else MAX_LINHAS_EXPORT
    resultado = buscar_alvo(medidor, condicoes, inicio, fim, modo == "dia", limite_linhas=limite + 1)
    if acao == "buscar":
        if len(resultado["linhas"]) > MAX_LINHAS_TELA:
            resultado = {**resultado, "linhas": resultado["linhas"][:MAX_LINHAS_TELA], "cortado": True}
        return resultado
    if len(resultado["linhas"]) > MAX_LINHAS_EXPORT:
        raise AlvoInvalido("Resultado com mais de 100 mil linhas. Reduza o período ou use o modo por dia.")
    base = _nome("alvo", medidor, inicio, fim)
    if formato == "pdf":
        return Arquivo(gerar_pdf_alvo(medidor, resultado, inicio, fim), "application/pdf", f"{base}.pdf")
    if formato == "xlsx":
        return Arquivo(gerar_xlsx_tabela("Alvo", resultado["cabecalho"], resultado["linhas"]), _XLSX, f"{base}.xlsx")
    return Arquivo(gerar_zip_csv_tabela("alvo", resultado["cabecalho"], resultado["linhas"]), "application/zip", f"{base}.zip")
