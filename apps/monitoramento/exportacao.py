"""XLSX e CSV (zip) do Export: todas as linhas do período, sem agregar.
Abas/arquivos: Leituras (gravadas a cada 5 min), Energia (5 min) e Notificações -- cada um só
se foi pedido."""
import csv
import io
import zipfile

from django.utils import timezone
from openpyxl import Workbook

from .selectors import CAMPOS_SERIE_TEMPORAL

ABAS = {"leitura": "Leituras", "energia": "Energia"}
CABECALHO_EVENTOS = ["Início", "Normalização", "Alerta", "Detalhe", "Severidade", "Situação"]


def _cabecalho(campos):
    return ["Data/hora"] + [
        f"{CAMPOS_SERIE_TEMPORAL[c][0]} ({CAMPOS_SERIE_TEMPORAL[c][2]})" if CAMPOS_SERIE_TEMPORAL[c][2]
        else CAMPOS_SERIE_TEMPORAL[c][0]
        for c in campos
    ]


def _local(ts):
    """Horário de Brasília sem fuso: o Excel não aceita datetime com tzinfo."""
    return timezone.localtime(ts).replace(tzinfo=None) if ts else None


def _linhas_eventos(eventos):
    return (
        [_local(e["inicio"]), _local(e["fim"]), e["alerta"], e["detalhe"], e["severidade"],
         "Ativo" if e["ativo"] else "Normalizado"]
        for e in eventos
    )


def gerar_xlsx(linhas: dict, eventos: list | None) -> bytes:
    wb = Workbook(write_only=True)
    for tipo, (campos, dados) in linhas.items():
        ws = wb.create_sheet(ABAS[tipo])
        ws.append(_cabecalho(campos))
        for ts, *valores in dados:
            ws.append([_local(ts), *valores])
    if eventos is not None:
        ws = wb.create_sheet("Notificações")
        ws.append(CABECALHO_EVENTOS)
        for linha in _linhas_eventos(eventos):
            ws.append(linha)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _csv(cabecalho, linhas) -> bytes:
    """`;` e vírgula decimal: abre direto no Excel pt-BR. UTF-8 com BOM
    pro Excel não estragar os acentos."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(cabecalho)
    for linha in linhas:
        w.writerow([
            "" if v is None else v.strftime("%d/%m/%Y %H:%M:%S") if hasattr(v, "strftime")
            else str(v).replace(".", ",") if isinstance(v, float) else v
            for v in linha
        ])
    return buf.getvalue().encode("utf-8-sig")


def gerar_zip_csv(linhas: dict, eventos: list | None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for tipo, (campos, dados) in linhas.items():
            z.writestr(f"{ABAS[tipo].lower()}.csv", _csv(
                _cabecalho(campos), ([_local(ts), *valores] for ts, *valores in dados)))
        if eventos is not None:
            z.writestr("notificacoes.csv", _csv(CABECALHO_EVENTOS, _linhas_eventos(eventos)))
    return buf.getvalue()


def gerar_xlsx_tabela(nome_aba: str, cabecalho, linhas) -> bytes:
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(nome_aba)
    ws.append(cabecalho)
    for linha in linhas:
        ws.append(linha)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def gerar_zip_csv_tabela(nome_arquivo: str, cabecalho, linhas) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{nome_arquivo}.csv", _csv(cabecalho, linhas))
    return buf.getvalue()
