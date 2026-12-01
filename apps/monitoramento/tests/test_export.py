from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.medidores.models import Medidor
from apps.monitoramento.models import EventoMedidor, Leitura
from apps.monitoramento.selectors import dados_export, eventos_export


class ExportTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        self.fim = timezone.now().replace(microsecond=0)
        self.inicio = self.fim - timedelta(days=1)
        for i, v in enumerate([380.0, 390.0, 370.0, 380.0]):
            Leitura.objects.create(medidor=self.medidor, timestamp_leitura=self.inicio + timedelta(hours=i), tensao_trifasica=v)
        self.client.force_login(get_user_model().objects.create_user("u", password="x"))

    def _get(self, **extra):
        dados = {
            "medidor": "qgbt-geral", "campos": ["tensao_trifasica"],
            "inicio": timezone.localtime(self.inicio).strftime("%Y-%m-%dT%H:%M"),
            "fim": timezone.localtime(self.fim).strftime("%Y-%m-%dT%H:%M"),
        }
        dados.update(extra)
        return self.client.get("/export/", dados)

    def test_estatisticas_usam_todas_as_leituras(self):
        item = dados_export(self.medidor, ["tensao_trifasica"], self.inicio, self.fim)[0]
        self.assertEqual((item["maximo"][1], item["minimo"][1], item["media"], item["amostras"]), (390.0, 370.0, 380.0, 4))

    def test_gera_pdf(self):
        resp = self._get()
        self.assertEqual(resp["Content-Type"], "application/pdf")
        self.assertTrue(resp.content.startswith(b"%PDF"))

    def test_periodo_maior_que_7_dias_volta_pro_formulario(self):
        resp = self._get(inicio=timezone.localtime(self.fim - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M"))
        self.assertEqual(resp["Content-Type"].split(";")[0], "text/html")
        self.assertContains(resp, "Período máximo de 7 dias")

    def test_campo_fora_do_catalogo_e_ignorado(self):
        resp = self._get(campos=["id; drop table"])
        self.assertContains(resp, "Marque pelo menos um campo")

    def test_sem_login_redireciona(self):
        self.client.logout()
        self.assertEqual(self._get().status_code, 302)

    def test_nome_do_medidor_com_markup_nao_quebra_o_pdf(self):
        self.medidor.nome_local = "QGBT <b>&</para> <font"
        self.medidor.save()
        resp = self._get()
        self.assertTrue(resp.content.startswith(b"%PDF"))

    def test_eventos_com_acento_detalhe_e_severidade_do_alerta_original(self):
        ev = lambda **kw: EventoMedidor.objects.create(medidor=self.medidor, timestamp_inicio=self.inicio + timedelta(hours=1), **kw)
        ev(codigo="subtensao", severidade="critica", mensagem="Subtensao - L2 - 190V", ativo=True, metadata={"detalhe": "Fase L2 190,0 V (mínimo 202,4 V)"})
        ev(codigo="desbalanceamento_corrente", severidade="informacao", mensagem="Desbalanceamento Corrente - Regularizado - L3 - 80A",
           ativo=False, timestamp_fim=self.fim,
           metadata={"alerta_mensagem": "Desbalanceamento Corrente - L2 - 91.9A, 22,10%", "alerta_severidade": "precaria"})
        ev(codigo="sobretensao", severidade="informacao", mensagem="Sobretensao - Regularizado", ativo=False,
           timestamp_fim=self.fim, metadata={})  # fechado antes da mudança: sem detalhe
        ev(codigo="fp_baixo", severidade="pendente", mensagem="", ativo=False, metadata={})  # pendência: fora
        EventoMedidor.objects.create(medidor=self.medidor, codigo="x", severidade="critica", mensagem="Antigo", ativo=True,
                                     timestamp_inicio=self.inicio - timedelta(days=2), metadata={})
        linhas = [(e["alerta"], e["detalhe"], e["severidade"], e["ativo"]) for e in eventos_export(self.medidor, self.inicio, self.fim)]
        self.assertCountEqual(linhas, [
            ("Subtensão", "Fase L2 190,0 V (mínimo 202,4 V)", "Crítica", True),
            ("Desbalanceamento de Corrente", "L2 - 91.9A, 22,10%", "Precária", False),
            ("Sobretensão", "", "", False),
        ])

    def test_pdf_so_com_notificacoes(self):
        resp = self._get(campos=[], notificacoes="1")
        self.assertTrue(resp.content.startswith(b"%PDF"))

    def test_xlsx_tem_abas_leituras_e_notificacoes(self):
        import io
        from openpyxl import load_workbook
        EventoMedidor.objects.create(
            medidor=self.medidor, codigo="subtensao", severidade="informacao", mensagem="Subtensao - Regularizado - 380V",
            ativo=False, timestamp_inicio=self.inicio + timedelta(hours=1), timestamp_fim=self.inicio + timedelta(hours=2),
            metadata={"alerta_mensagem": "Subtensao - L2 - 190V", "alerta_severidade": "critica"})
        resp = self._get(formato="xlsx", notificacoes="1")
        wb = load_workbook(io.BytesIO(resp.content))
        self.assertEqual(wb.sheetnames, ["Leituras", "Notificações"])
        linhas = list(wb["Leituras"].iter_rows(values_only=True))
        self.assertEqual(len(linhas), 5)  # cabeçalho + 4 leituras
        self.assertEqual(linhas[0], ("Data/hora", "Tensão Trifásica (V)"))
        self.assertEqual(list(wb["Notificações"].iter_rows(values_only=True))[1][2:], ("Subtensão", "L2 - 190V", "Crítica", "Normalizado"))

    def test_csv_vem_em_zip_com_ponto_e_virgula_e_virgula_decimal(self):
        import io, zipfile
        resp = self._get(formato="csv")
        self.assertEqual(resp["Content-Type"], "application/zip")
        z = zipfile.ZipFile(io.BytesIO(resp.content))
        self.assertEqual(z.namelist(), ["leituras.csv"])
        texto = z.read("leituras.csv").decode("utf-8-sig").splitlines()
        self.assertEqual(texto[0], "Data/hora;Tensão Trifásica (V)")
        self.assertTrue(texto[1].endswith(";380,0"))

    def test_formato_invalido(self):
        self.assertContains(self._get(formato="exe"), "Formato inválido")

    def test_escala_do_grafico(self):
        from apps.monitoramento.relatorio_pdf import _escala
        item = dados_export(self.medidor, ["tensao_trifasica"], self.inicio, self.fim)[0]
        self.assertEqual(_escala(item), "escala: hora em hora")  # leituras de hora em hora no setUp, 1 ponto por leitura
        self.assertEqual(_escala({"passo_s": 3600}), "escala: hora em hora")
        self.assertEqual(_escala({"passo_s": 60}), "escala: minuto a minuto")
        self.assertEqual(_escala({"passo_s": 1500, "bloco": 5}), "escala: de 25 em 25 min (mínimo e máximo de cada 5 leituras)")

    def test_linha_do_grafico_passa_pelo_maximo_e_minimo_reais(self):
        item = dados_export(self.medidor, ["tensao_trifasica"], self.inicio, self.fim)[0]
        self.assertIn(item["maximo"], item["pontos"])
        self.assertIn(item["minimo"], item["pontos"])

    def test_decimacao_mantem_maximo_e_minimo(self):
        from unittest import mock
        for i in range(60):  # 60 leituras com um pico e um vale escondidos no meio
            Leitura.objects.create(medidor=self.medidor, timestamp_leitura=self.inicio + timedelta(minutes=10 + i),
                                   tensao_trifasica=380.0 + (50.0 if i == 33 else -50.0 if i == 41 else 0.0))
        with mock.patch("apps.monitoramento.selectors.EXPORT_MAX_PONTOS", 10):
            item = dados_export(self.medidor, ["tensao_trifasica"], self.inicio, self.fim)[0]
        self.assertLess(len(item["pontos"]), item["amostras"])
        self.assertIn(item["maximo"], item["pontos"])
        self.assertIn(item["minimo"], item["pontos"])
        self.assertEqual((item["maximo"][1], item["minimo"][1]), (430.0, 330.0))

    def test_escala_agrupa_por_media_e_maximo_vem_dos_pontos_do_grafico(self):
        # período fixo, alinhado a hora cheia par (UTC): 380, 390 | 370, 380 -> escala de 2 h = médias 385 e 375
        from datetime import datetime, timezone as tz
        base = datetime(2026, 1, 1, 0, 0, tzinfo=tz.utc)
        for i, v in enumerate([380.0, 390.0, 370.0, 380.0]):
            Leitura.objects.create(medidor=self.medidor, timestamp_leitura=base + timedelta(hours=i), tensao_trifasica=v)
        item = dados_export(self.medidor, ["tensao_trifasica"], base, base + timedelta(hours=4), 120)[0]
        self.assertEqual([v for _, v in item["pontos"]], [385.0, 375.0])
        self.assertEqual((item["maximo"][1], item["minimo"][1]), (385.0, 375.0))
        self.assertEqual(item["amostras"], 4)  # contagem bruta
        self.assertEqual(item["media"], 380.0)  # média de todas as leituras

    def test_escala_do_pdf_validada_e_texto(self):
        from apps.monitoramento.relatorio_pdf import _escala
        self.assertContains(self._get(escala="7"), "Escala inválida")
        self.assertTrue(self._get(escala="60").content.startswith(b"%PDF"))
        self.assertEqual(_escala({"passo_s": 3600, "agrupado": True}), "escala: hora em hora (média do intervalo)")
        self.assertEqual(_escala({"passo_s": 86400, "agrupado": True}), "escala: dia a dia (média do intervalo)")

    def test_evento_antigo_sem_detalhe_e_reconstruido_pela_leitura_mais_proxima(self):
        from datetime import datetime, timezone as tz
        base = datetime(2026, 3, 1, 12, 0, tzinfo=tz.utc)
        Leitura.objects.create(medidor=self.medidor, timestamp_leitura=base - timedelta(minutes=2),
                               corrente_l1=90.0, corrente_l2=90.0, corrente_l3=140.0)
        EventoMedidor.objects.create(
            medidor=self.medidor, codigo="desbalanceamento_corrente", severidade="informacao",
            mensagem="Desbalanceamento Corrente - Regularizado - L3 - 80A", ativo=False,
            timestamp_inicio=base, timestamp_fim=base + timedelta(minutes=30), metadata={})
        # sem leitura a até 10 min: não estima
        EventoMedidor.objects.create(
            medidor=self.medidor, codigo="desbalanceamento_corrente", severidade="informacao",
            mensagem="Desbalanceamento Corrente - Regularizado", ativo=False,
            timestamp_inicio=base + timedelta(hours=3), timestamp_fim=base + timedelta(hours=4), metadata={})
        a, b = eventos_export(self.medidor, base - timedelta(hours=1), base + timedelta(hours=5))
        self.assertIn("L1 90,0 A | L2 90,0 A | L3 140,0 A", a["detalhe"])
        self.assertIn("estimado pela leitura de", a["detalhe"])
        self.assertEqual(a["severidade"], "Crítica")
        self.assertNotIn("estimado", b["detalhe"])
        self.assertEqual(b["severidade"], "")
