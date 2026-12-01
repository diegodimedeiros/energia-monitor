"""PDF do Export: cabeçalho com logo, e por campo 4 cartões (máx, média,
mín, amostras) + gráfico com linhas e marcas de máx/média/mín."""
import io
from datetime import timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone
from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Image, CondPageBreak, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

LOGO = Path(settings.BASE_DIR) / "static" / "img" / "logo" / "logo_caracol.png"
VERDE = colors.HexColor("#184c24")
CINZA = colors.HexColor("#64748b")
VERMELHO = colors.HexColor("#dc2626")
AZUL = colors.HexColor("#2563eb")
LARGURA = A4[0] - 30 * mm
DIAS_SEMANA = ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")
CORES_CAMPO = ["#0f766e", "#7c3aed", "#b45309", "#be123c", "#0369a1"]


CASAS = {"fator_potencia_trifasico": 3, "frequencia": 2}  # demais campos: 1 casa


def _escala(item):
    """Texto da escala do gráfico: 'hora em hora', 'de 5 em 5 min'... e,
    quando o ponto é média de várias leituras, quantas."""
    passo = item.get("passo_s")
    if not passo:
        return ""
    minutos = passo // 60
    if minutos == 1:
        txt = "minuto a minuto"
    elif minutos == 1440:
        txt = "dia a dia"
    elif minutos == 60:
        txt = "hora em hora"
    elif minutos % 60 == 0:
        txt = f"de {minutos // 60} em {minutos // 60} h"
    elif minutos < 60:
        txt = f"de {minutos} em {minutos} min"
    else:
        txt = f"de {minutos // 60} h {minutos % 60} min em {minutos // 60} h {minutos % 60} min"
    bloco = item.get("bloco", 1)
    if item.get("agrupado"):
        return f"escala: {txt} (média do intervalo)"
    return f"escala: {txt}" + (f" (mínimo e máximo de cada {bloco} leituras)" if bloco > 1 else "")


def _fmt(v, casas=1):
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _data(ts):
    return timezone.localtime(ts).strftime("%d/%m %Hh%M")


def _grafico(item, cor, inicio, fim):
    w, h, pl, pr, pt, pb = LARGURA, 158, 38, 78, 8, 26
    d = Drawing(w, h)
    pontos = item["pontos"]
    mx, mn, av = item["maximo"][1], item["minimo"][1], item["media"]
    casas = CASAS.get(item["campo"], 1)
    folga = (mx - mn) * 0.15 or 1
    lo, hi = mn - folga, mx + folga
    t0, t1 = inicio.timestamp(), fim.timestamp()
    X = lambda ts: pl + (w - pl - pr) * (ts.timestamp() - t0) / (t1 - t0)
    Y = lambda v: pb + (h - pt - pb) * (v - lo) / (hi - lo)
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        d.add(Line(pl, Y(v), w - pr, Y(v), strokeColor=colors.HexColor("#e5e7eb"), strokeWidth=0.5))
        d.add(String(pl - 4, Y(v) - 2.5, _fmt(v, casas), fontSize=6.5, fillColor=CINZA, textAnchor="end"))
    dia = timezone.localtime(inicio).replace(hour=0, minute=0, second=0, microsecond=0)
    while dia.timestamp() < t1:
        proximo = (dia + timedelta(days=1)).replace(hour=0)
        a, b = max(dia.timestamp(), t0), min(proximo.timestamp(), t1)
        xa, xb = (pl + (w - pl - pr) * (t - t0) / (t1 - t0) for t in (a, b))
        if a == dia.timestamp():
            # virada do dia (00:00): linha bem visível, passa pelo gráfico todo e desce até o rótulo
            d.add(Line(xa, 2, xa, h - pt, strokeColor=colors.HexColor("#64748b"), strokeWidth=0.8, strokeDashArray=[1, 2]))
        if xb - xa >= 24:  # dia curto demais não cabe o rótulo
            meio = (xa + xb) / 2
            d.add(String(meio, 14, DIAS_SEMANA[dia.weekday()], fontSize=7, fillColor=colors.HexColor("#334155"), textAnchor="middle", fontName="Helvetica-Bold"))
            d.add(String(meio, 5, dia.strftime("%d/%m/%y"), fontSize=6.5, fillColor=CINZA, textAnchor="middle"))
        dia = proximo
    if len(pontos) > 1:
        xy = [c for ts, v in pontos for c in (X(ts), Y(v))]
        d.add(PolyLine(xy, strokeColor=colors.HexColor(cor), strokeWidth=0.9))
    for nome, v, c, tracos in (("Máx", mx, VERMELHO, [4, 3]), ("Média", av, colors.HexColor("#475569"), [1, 2]), ("Mín", mn, AZUL, [4, 3])):
        d.add(Line(pl, Y(v), w - pr, Y(v), strokeColor=c, strokeWidth=0.8, strokeDashArray=tracos))
        d.add(String(w - pr + 4, Y(v) - 2.5, f"{nome} {_fmt(v, casas)}", fontSize=7, fillColor=c, fontName="Helvetica-Bold"))
    for (ts, v), c in ((item["maximo"], VERMELHO), (item["minimo"], AZUL)):
        d.add(Circle(X(ts), Y(v), 2.6, fillColor=colors.white, strokeColor=c, strokeWidth=1.4))
    return d


def _cartoes(item):
    est = ParagraphStyle("e", fontSize=7, textColor=CINZA, leading=9)
    val = ParagraphStyle("v", fontName="Helvetica-Bold", fontSize=13, leading=16)
    un = item["unidade"]
    casas = CASAS.get(item["campo"], 1)
    def cel(t, v, sub):
        return [Paragraph(t.upper(), est), Paragraph(f"{v} <font size=8 color='#64748b'>{escape(un)}</font>", val), Paragraph(sub, est)]
    linha = [
        cel("Máximo", _fmt(item["maximo"][1], casas), _data(item["maximo"][0])),
        cel("Média", _fmt(item["media"], casas), "no período"),
        cel("Mínimo", _fmt(item["minimo"][1], casas), _data(item["minimo"][0])),
        [Paragraph("AMOSTRAS", est), Paragraph(f"{item['amostras']:,}".replace(",", " "), val), Paragraph("leituras", est)],
    ]
    t = Table([linha], colWidths=[LARGURA / 4] * 4)
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("LINEABOVE", (0, 0), (0, 0), 2, VERMELHO), ("LINEABOVE", (1, 0), (1, 0), 2, colors.HexColor("#475569")),
        ("LINEABOVE", (2, 0), (2, 0), 2, AZUL),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


class _Canvas(canvas.Canvas):
    """Duas passadas pra escrever "Página x de y"."""
    def __init__(self, *a, rodape="", **kw):
        super().__init__(*a, **kw)
        self._paginas, self._rodape = [], rodape

    def showPage(self):
        self._paginas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._paginas)
        for estado in self._paginas:
            self.__dict__.update(estado)
            self.setFont("Helvetica", 7.5)
            self.setFillColor(CINZA)
            self.setStrokeColor(colors.HexColor("#e2e8f0"))
            self.line(15 * mm, 14 * mm, A4[0] - 15 * mm, 14 * mm)
            self.drawString(15 * mm, 10 * mm, self._rodape)
            self.drawRightString(A4[0] - 15 * mm, 10 * mm, f"Página {self._pageNumber} de {total}")
            super().showPage()
        super().save()


def _tabela_alertas(alertas):
    est = ParagraphStyle("a", fontSize=8, leading=10)
    cinza = ParagraphStyle("c", parent=est, textColor=CINZA)

    def situacao(a):
        if a["ativo"]:
            return Paragraph("<b>Ativo</b>", est)
        return Paragraph(f"Normalizado<br/>{_data_completa(a['fim'])}", cinza)

    linhas = [["Início", "Alerta", "Detalhe", "Severidade", "Situação"]] + [
        [Paragraph(_data_completa(a["inicio"]), est), Paragraph(escape(a["alerta"]), est),
         Paragraph(escape(a["detalhe"] or "—"), est), a["severidade"] or "—", situacao(a)]
        for a in alertas
    ]
    larguras = [28 * mm, 31 * mm, 0, 16 * mm, 29 * mm]
    larguras[2] = LARGURA - sum(larguras)
    t = Table(linhas, colWidths=larguras, repeatRows=1)
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("TEXTCOLOR", (0, 0), (-1, 0), CINZA), ("LINEBELOW", (0, 0), (-1, 0), 1, VERDE),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#e2e8f0")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 1), (-1, -1), 3), ("BOTTOMPADDING", (0, 1), (-1, -1), 3),
    ]))
    return t


def _data_completa(ts):
    return timezone.localtime(ts).strftime("%d/%m/%y %H:%M:%S")


def _topo(medidor, inicio, fim, quarto, titulo="Relatório de Medição"):
    """Logo + título + 4 quadros (medidor, início, fim e `quarto`=(rótulo, valor))."""
    sub = ParagraphStyle("s", fontSize=8, textColor=CINZA, alignment=2, leading=10)
    tit = ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=17, alignment=2, leading=20)
    meta_e = ParagraphStyle("me", fontSize=6.5, textColor=CINZA, leading=8)
    meta_v = ParagraphStyle("mv", fontSize=9, leading=11)
    logo = Image(str(LOGO), width=40 * mm, height=40 * mm * 972 / 2992)
    agora = timezone.localtime().strftime("%d/%m/%Y %H:%M")
    cab = Table([[logo, [Paragraph(titulo, tit), Paragraph("Monitoramento Energia", sub), Paragraph(f"Gerado em {agora}", sub)]]],
                colWidths=[LARGURA / 2] * 2)
    cab.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LINEBELOW", (0, 0), (-1, 0), 2, VERDE),
                             ("LEFTPADDING", (0, 0), (0, 0), 0), ("RIGHTPADDING", (-1, 0), (-1, 0), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    f = lambda ts: timezone.localtime(ts).strftime("%d/%m/%Y %H:%M")
    meta = Table([[[Paragraph(t, meta_e), Paragraph(v, meta_v)] for t, v in (
        ("MEDIDOR", escape(medidor.nome_local)), ("INÍCIO", f(inicio)), ("FIM", f(fim)), quarto)]],
        colWidths=[LARGURA / 4] * 4)
    meta.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")), ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                              ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return [cab, Spacer(1, 8), meta]


def gerar_pdf_alvo(medidor, resultado, inicio, fim) -> bytes:
    """PDF da aba Alvo: topo, regra + resumo e a tabela (por dia ou por leitura)."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=20 * mm,
                            title="Relatório Alvo")
    h2 = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=11.5, leading=14, spaceBefore=10)
    txt = ParagraphStyle("t", fontSize=9, leading=12)
    nota = ParagraphStyle("n", fontSize=7.5, textColor=CINZA, leading=10)
    cel = ParagraphStyle("c", fontSize=8, leading=10)
    r = resultado["resumo"]
    historia = _topo(medidor, inicio, fim, ("REGRA", escape(r["regra"])), "Relatório Alvo")
    historia += [
        Paragraph("Resultado", h2),
        Paragraph(f"<b>{r['dias']}</b> dia(s) e <b>{r['leituras']}</b> leitura(s) bateram a regra, "
                  f"de {r['total_periodo']} leituras no período.", txt),
        Paragraph("As leituras são gravadas a cada 5 minutos: um pico mais curto entre duas gravações não aparece.", nota),
        Spacer(1, 6),
    ]
    def fmt(v):
        if isinstance(v, float):
            return _fmt(v, 2)
        if hasattr(v, "strftime"):
            return v.strftime("%d/%m/%Y %H:%M:%S")
        return str(v)
    if resultado["linhas"]:
        dados = [[Paragraph(f"<b>{escape(str(c))}</b>", cel) for c in resultado["cabecalho"]]] + [
            [Paragraph(escape(fmt(v)), cel) for v in linha] for linha in resultado["linhas"]]
        t = Table(dados, repeatRows=1)
        t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 1, VERDE), ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#e2e8f0")),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        historia.append(t)
    else:
        historia.append(Paragraph("Nenhuma leitura bateu a regra no período.", txt))
    doc.build(historia, canvasmaker=lambda *a, **kw: _Canvas(*a, rodape=f"Monitoramento Energia — {medidor.nome_local}", **kw))
    return buf.getvalue()


def gerar_pdf(medidor, itens, inicio, fim, total_campos, alertas=None) -> bytes:
    buf = io.BytesIO()
    rodape = f"Monitoramento Energia — {medidor.nome_local}"  # drawString: texto puro, sem markup
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=20 * mm,
                            title="Relatório de Medição")
    sub = ParagraphStyle("s", fontSize=8, textColor=CINZA, alignment=2, leading=10)
    h2 = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=11.5, textColor=colors.black, leading=14, spaceBefore=10)

    topo = _topo(medidor, inicio, fim, ("CAMPOS", f"{len(itens)} de {total_campos}"))
    historia = topo
    for n, item in enumerate(itens):
        extra = f" &nbsp;·&nbsp; {_escala(item)}" if _escala(item) else ""
        titulo = Paragraph(f"{escape(item['label'])} <font size=8 color='#64748b'>&nbsp;{('unidade: ' + escape(item['unidade'])) if item['unidade'] else 'adimensional'}{extra}</font>", h2)
        if not item["amostras"]:
            historia.append(KeepTogether([titulo, Paragraph("Sem leituras no período.", sub)]))
            continue
        historia.append(KeepTogether([titulo, Spacer(1, 3), _cartoes(item), Spacer(1, 4),
                                      _grafico(item, CORES_CAMPO[n % len(CORES_CAMPO)], inicio, fim)]))
    if alertas is not None:  # None = caixa "Notificações" desmarcada
        titulo = Paragraph(f"Notificações <font size=8 color='#64748b'>&nbsp;alertas do período: {len(alertas)}</font>", h2)
        corpo = _tabela_alertas(alertas) if alertas else Paragraph("Nenhum alerta no período.", sub)
        historia += [Spacer(1, 4), CondPageBreak(50 * mm), titulo, Spacer(1, 4), corpo]  # título nunca fica sozinho no fim da página
    doc.build(historia, canvasmaker=lambda *a, **kw: _Canvas(*a, rodape=rodape, **kw))
    return buf.getvalue()
