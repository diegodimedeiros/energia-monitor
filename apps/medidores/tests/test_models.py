from django.test import TestCase

from apps.medidores.models import Configuracao, LimiteDiagnostico, Medidor


class MedidorTests(TestCase):
    def test_str_mostra_id_e_nome_local(self):
        medidor = Medidor.objects.create(
            medidor_id="qgbt-geral",
            tipo="ikron03",
            nome_local="QGBT Geral",
            gateway_ip="127.0.0.1",
            gateway_porta=5020,
            slave_id=1,
        )

        self.assertEqual(str(medidor), "qgbt-geral (QGBT Geral)")

    def test_medidor_id_e_unico(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="A",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        with self.assertRaises(Exception):
            Medidor.objects.create(
                medidor_id="qgbt-geral", tipo="multk2", nome_local="B",
                gateway_ip="127.0.0.1", gateway_porta=5021, slave_id=2,
            )

    def test_ativo_padrao_e_true(self):
        medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        self.assertTrue(medidor.ativo)


class ConfiguracaoTests(TestCase):
    def test_str_e_configuracao(self):
        config = Configuracao.objects.create()
        self.assertEqual(str(config), "Configuração")

    def test_retencao_leituras_dias_padrao_e_5_anos(self):
        config = Configuracao.objects.create()
        self.assertEqual(config.retencao_leituras_dias, 1825)


class LimiteDiagnosticoTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_criado_com_defaults_prodist(self):
        limite = LimiteDiagnostico.objects.create(medidor=self.medidor)

        self.assertEqual(limite.tensao_nominal_fn, 220.0)
        self.assertEqual(limite.fp_min, 0.92)
        self.assertEqual(limite.desbal_corrente_max_pct, 15.0)
        self.assertTrue(limite.checar_fluxo_reverso)

    def test_pk_e_o_medidor_id_do_medidor(self):
        limite = LimiteDiagnostico.objects.create(medidor=self.medidor)
        self.assertEqual(limite.pk, "qgbt-geral")

    def test_str(self):
        limite = LimiteDiagnostico.objects.create(medidor=self.medidor)
        self.assertEqual(str(limite), "Limites de qgbt-geral")
