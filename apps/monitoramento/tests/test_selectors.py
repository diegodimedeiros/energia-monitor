from django.test import TestCase
from django.utils import timezone

from apps.medidores.models import Medidor
from apps.monitoramento.models import EstadoMedidor, Leitura
from apps.monitoramento.selectors import dados_home, dados_serie_temporal, dados_status


class DadosHomeTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_sem_estado_medidor_conta_como_sem_dados(self):
        dados = dados_home()
        self.assertEqual(dados["total_medidores"], 1)
        self.assertEqual(dados["estado_frota"], "sem_dados")
        self.assertEqual(dados["contagem_estado"]["sem_dados"], 1)

    def test_estado_problema_vira_pior_estado_da_frota(self):
        EstadoMedidor.objects.create(medidor=self.medidor, estado="problema", atualizado_em=timezone.now())
        self.assertEqual(dados_home()["estado_frota"], "problema")


class DadosStatusTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_sem_leitura_nao_quebra(self):
        dados = dados_status(self.medidor)
        self.assertIsNone(dados["leitura"])
        self.assertIsNone(dados["potencia_kw"])

    def test_com_leitura_calcula_sparkline(self):
        Leitura.objects.create(medidor=self.medidor, timestamp_leitura=timezone.now(), tensao_trifasica=220.0)
        dados = dados_status(self.medidor)
        self.assertEqual(len(dados["tensao_sparkline"]), 1)
        self.assertEqual(dados["tensao_sparkline"][0]["y"], 220.0)


class DadosSerieTemporalTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_campo_invalido_retorna_none(self):
        self.assertIsNone(dados_serie_temporal(self.medidor, "senha", "1h"))

    def test_periodo_invalido_retorna_none(self):
        self.assertIsNone(dados_serie_temporal(self.medidor, "tensao_trifasica", "1mes"))

    def test_campo_valido_retorna_pontos(self):
        ts = timezone.now()
        Leitura.objects.create(medidor=self.medidor, timestamp_leitura=ts, tensao_trifasica=220.0)
        dados = dados_serie_temporal(self.medidor, "tensao_trifasica", "1h")
        self.assertEqual(dados["unidade"], "V")
        self.assertEqual(len(dados["pontos"]), 1)
        # epoch ms (eixo datetime do ApexCharts), não string formatada
        self.assertEqual(dados["pontos"][0]["x"], int(ts.timestamp() * 1000))
