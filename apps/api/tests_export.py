import io
import zipfile
from datetime import datetime, timedelta, timezone as tz

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.medidores.models import Medidor
from apps.monitoramento.models import Leitura

from .models import Token


class ExportAPITests(TestCase):
    def setUp(self):
        cache.clear()
        user = User.objects.create_user(username="ana", password="senha-forte-123")
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {Token.objects.create(user=user).key}"}
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        base = datetime(2026, 10, 20, 12, 0, tzinfo=tz.utc)
        for i, v in enumerate([399.0, 402.0, 405.0]):
            Leitura.objects.create(medidor=self.medidor, timestamp_leitura=base + timedelta(minutes=5 * i), tensao_trifasica=v)
        self.periodo = {"inicio": "2026-10-19T00:00", "fim": "2026-10-21T00:00"}

    def test_exige_token(self):
        for nome in ("api_export_opcoes", "api_export", "api_alvo"):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 401)

    def test_opcoes(self):
        dados = self.client.get(reverse("api_export_opcoes"), **self.auth).json()
        self.assertEqual(dados["medidores"][0]["medidor_id"], "qgbt-geral")
        self.assertIn("tensao_trifasica", [c["campo"] for c in dados["campos"]])
        self.assertEqual((dados["max_dias_export"], dados["max_dias_alvo"], dados["max_condicoes"]), (7, 1825, 3))

    def test_export_devolve_arquivo_nos_3_formatos(self):
        q = {"medidor": "qgbt-geral", "campos": ["tensao_trifasica"], **self.periodo}
        pdf = self.client.get(reverse("api_export"), {**q, "formato": "pdf"}, **self.auth)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertIn("attachment; filename=", pdf["Content-Disposition"])
        xlsx = self.client.get(reverse("api_export"), {**q, "formato": "xlsx"}, **self.auth)
        self.assertTrue(xlsx.content.startswith(b"PK"))
        csv = self.client.get(reverse("api_export"), {**q, "formato": "csv"}, **self.auth)
        self.assertEqual(zipfile.ZipFile(io.BytesIO(csv.content)).namelist(), ["leituras.csv"])

    def test_export_erro_vira_400_json(self):
        r = self.client.get(reverse("api_export"), {"medidor": "qgbt-geral", "inicio": "2026-10-01T00:00", "fim": "2026-10-30T00:00",
                                                    "campos": ["tensao_trifasica"]}, **self.auth)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Período máximo de 7 dias", r.json()["erro"])

    def test_alvo_buscar_json_e_exportar_arquivo(self):
        q = {"medidor": "qgbt-geral", "campo0": "tensao_trifasica", "op0": ">=", "valor0": "401", **self.periodo}
        r = self.client.get(reverse("api_alvo"), {**q, "acao": "buscar"}, **self.auth).json()
        self.assertEqual((r["resumo"]["dias"], r["resumo"]["leituras"]), (1, 2))
        self.assertEqual(r["linhas"][0][:2], ["20/10/2026", 2])
        arq = self.client.get(reverse("api_alvo"), {**q, "acao": "exportar", "formato": "pdf"}, **self.auth)
        self.assertTrue(arq.content.startswith(b"%PDF"))
        erro = self.client.get(reverse("api_alvo"), {**q, "valor0": "abc", "acao": "buscar"}, **self.auth)
        self.assertEqual(erro.status_code, 400)

    def test_alvo_modo_leitura_corta_na_tela_mas_conta_tudo(self):
        base = datetime(2026, 10, 20, 13, 0, tzinfo=tz.utc)
        Leitura.objects.bulk_create(
            Leitura(medidor=self.medidor, timestamp_leitura=base + timedelta(seconds=i), tensao_trifasica=400.0)
            for i in range(1100)
        )
        q = {"medidor": "qgbt-geral", "campo0": "tensao_trifasica", "op0": ">=", "valor0": "0",
             "modo": "leitura", "acao": "buscar", **self.periodo}
        r = self.client.get(reverse("api_alvo"), q, **self.auth).json()
        self.assertEqual(len(r["linhas"]), 1000)
        self.assertTrue(r["cortado"])
        self.assertEqual((r["resumo"]["leituras"], r["resumo"]["dias"]), (1103, 1))

    def test_uma_consulta_por_vez_por_usuario(self):
        q = {"medidor": "qgbt-geral", "campos": ["tensao_trifasica"], "formato": "csv", **self.periodo}
        user = User.objects.get(username="ana")
        cache.add(f"export-api-ativa:{user.pk}", 1, timeout=60)  # outra consulta em andamento
        r = self.client.get(reverse("api_export"), q, **self.auth)
        self.assertEqual(r.status_code, 429)
        cache.delete(f"export-api-ativa:{user.pk}")
        self.assertEqual(self.client.get(reverse("api_export"), q, **self.auth).status_code, 200)
        # a trava é solta ao terminar (inclusive em erro de validação)
        self.client.get(reverse("api_export"), {**q, "formato": "x"}, **self.auth)
        self.assertEqual(self.client.get(reverse("api_export"), q, **self.auth).status_code, 200)

    def test_limite_por_minuto_devolve_429(self):
        q = {"medidor": "qgbt-geral", "campos": ["tensao_trifasica"], "formato": "csv", **self.periodo}
        codigos = [self.client.get(reverse("api_export"), q, **self.auth).status_code for _ in range(14)]
        self.assertEqual(codigos[:12], [200] * 12)
        self.assertEqual(codigos[12:], [429, 429])

    def test_cors_expoe_content_disposition(self):
        r = self.client.get(reverse("api_export_opcoes"), **self.auth)
        self.assertEqual(r["Access-Control-Expose-Headers"], "Content-Disposition")
