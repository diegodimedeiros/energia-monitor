import io
import zipfile
from datetime import datetime, timedelta, timezone as tz

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from apps.medidores.models import Medidor
from apps.monitoramento.alvo import AlvoInvalido, buscar_alvo, validar_condicoes
from apps.monitoramento.models import Leitura


class ValidarCondicoesTests(SimpleTestCase):
    def test_ignora_linhas_vazias_e_aceita_virgula_decimal(self):
        self.assertEqual(validar_condicoes([("tensao_trifasica", ">=", "401,5"), ("", ">=", "")]), [("tensao_trifasica", ">=", 401.5)])

    def test_recusa_campo_operador_e_valor_invalidos(self):
        for bruta in (("id; drop", ">=", "1"), ("tensao_trifasica", "LIKE", "1"), ("tensao_trifasica", ">", "abc")):
            with self.assertRaises(AlvoInvalido):
                validar_condicoes([bruta])

    def test_recusa_sem_condicao_e_grupos_misturados(self):
        with self.assertRaises(AlvoInvalido):
            validar_condicoes([("", ">", "")])
        with self.assertRaises(AlvoInvalido):
            validar_condicoes([("tensao_trifasica", ">", "1"), ("demanda_ativa", ">", "1")])


class AlvoTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        self.base = datetime(2026, 10, 20, 12, 0, tzinfo=tz.utc)  # 09:00 em Brasília
        for i, (v, c) in enumerate([(399.0, 100.0), (402.0, 210.0), (405.0, 150.0), (401.0, 220.0)]):
            Leitura.objects.create(medidor=self.medidor, timestamp_leitura=self.base + timedelta(minutes=5 * i),
                                   tensao_trifasica=v, corrente_trifasica=c)
        Leitura.objects.create(medidor=self.medidor, timestamp_leitura=self.base + timedelta(days=2), tensao_trifasica=410.0)
        self.fim = self.base + timedelta(days=3)
        self.client.force_login(get_user_model().objects.create_user("u", password="x"))

    def test_por_dia_resume_pico_e_hora(self):
        r = buscar_alvo(self.medidor, [("tensao_trifasica", ">=", 401.0)], self.base, self.fim)
        self.assertEqual(r["resumo"]["dias"], 2)
        self.assertEqual(r["resumo"]["leituras"], 4)
        self.assertEqual(r["resumo"]["total_periodo"], 5)
        dia1 = r["linhas"][0]
        self.assertEqual(dia1[:4], ["20/10/2026", 3, "09:05", "09:15"])
        self.assertEqual((dia1[4], dia1[5]), (405.0, "20/10/2026 09:10"))

    def test_duas_condicoes_com_e(self):
        r = buscar_alvo(self.medidor, [("tensao_trifasica", ">=", 401.0), ("corrente_trifasica", ">", 200.0)], self.base, self.fim, por_dia=False)
        self.assertEqual(len(r["linhas"]), 2)  # 402/210 e 401/220

    def test_menor_que_usa_minimo(self):
        r = buscar_alvo(self.medidor, [("tensao_trifasica", "<", 401.0)], self.base, self.fim)
        self.assertIn("Mínimo", r["cabecalho"][4])
        self.assertEqual(r["linhas"][0][4], 399.0)

    def _get(self, **extra):
        dados = {"medidor": "qgbt-geral", "inicio": "2026-10-19T00:00", "fim": "2026-10-24T00:00", "campo0": "tensao_trifasica",
                 "op0": ">=", "valor0": "401", "modo": "dia", "formato": "pdf", "acao": "buscar"}
        dados.update(extra)
        return self.client.get("/export/alvo/", dados)

    def test_tela_mostra_resumo(self):
        resp = self._get()
        self.assertContains(resp, "bateram a regra")
        self.assertContains(resp, "20/10/2026")

    def test_exporta_pdf_xlsx_e_csv(self):
        self.assertTrue(self._get(acao="exportar").content.startswith(b"%PDF"))
        self.assertTrue(self._get(acao="exportar", formato="xlsx").content.startswith(b"PK"))
        z = zipfile.ZipFile(io.BytesIO(self._get(acao="exportar", formato="csv").content))
        self.assertEqual(z.namelist(), ["alvo.csv"])
        self.assertTrue(z.read("alvo.csv").decode("utf-8-sig").startswith("Dia;Leituras;"))

    def test_exportar_modo_leitura_acima_do_limite_recusa(self):
        # sem o limite, 5 anos de leituras viram lista gigante e o container estoura a memória
        from unittest.mock import patch

        with patch("apps.monitoramento.export_service.MAX_LINHAS_EXPORT", 1):
            resp = self._get(acao="exportar", modo="leitura", valor0="0")

        self.assertContains(resp, "mais de 100 mil linhas")

    def test_exportar_modo_leitura_dentro_do_limite_funciona(self):
        resp = self._get(acao="exportar", modo="leitura", formato="xlsx")

        self.assertTrue(resp.content.startswith(b"PK"))

    def test_erros_voltam_pra_tela(self):
        self.assertContains(self._get(valor0="abc"), "valor numérico")
        self.assertContains(self._get(fim="2032-10-24T00:00"), "Período máximo de 5 anos")

    def test_sem_login_redireciona(self):
        self.client.logout()
        self.assertEqual(self._get().status_code, 302)
