from django.test import TestCase
from django.utils import timezone

from apps.medidores.models import Medidor
from apps.monitoramento.models import (
    CAMPOS_LEITURA,
    EstadoMedidor,
    EventoMedidor,
    Leitura,
    LeituraEnergia,
    ResultadoDiagnostico,
)


class LeituraTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_campos_leitura_tem_31_nomes(self):
        self.assertEqual(len(CAMPOS_LEITURA), 31)
        self.assertIn("tensao_l1_n", CAMPOS_LEITURA)
        self.assertIn("corrente_neutro", CAMPOS_LEITURA)

    def test_cria_leitura_com_campos_parciais(self):
        leitura = Leitura.objects.create(
            medidor=self.medidor,
            timestamp_leitura=timezone.now(),
            tensao_l1_n=220.0,
            frequencia=60.0,
        )
        self.assertEqual(leitura.tensao_l1_n, 220.0)
        self.assertIsNone(leitura.corrente_neutro)
        self.assertEqual(leitura.codigo_erro, 0)

    def test_cria_leitura_energia(self):
        leitura = LeituraEnergia.objects.create(
            medidor=self.medidor,
            timestamp_leitura=timezone.now(),
            energia_ativa_positiva=1234.5,
            demanda_ativa=10.0,
        )
        self.assertEqual(leitura.energia_ativa_positiva, 1234.5)


class ResultadoDiagnosticoTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_cria_com_listas_e_dict_vazios_por_padrao(self):
        resultado = ResultadoDiagnostico.objects.create(
            medidor=self.medidor, estado="ok", timestamp_resultado=timezone.now(),
        )
        self.assertEqual(resultado.criticas, [])
        self.assertEqual(resultado.precarias, [])
        self.assertEqual(resultado.diagnosticos, {})

    def test_grava_criticas_e_diagnosticos(self):
        resultado = ResultadoDiagnostico.objects.create(
            medidor=self.medidor, estado="problema",
            criticas=["fp_baixo"], precarias=[],
            diagnosticos={"diag_severidade": 2.0},
            timestamp_resultado=timezone.now(),
        )
        resultado.refresh_from_db()
        self.assertEqual(resultado.criticas, ["fp_baixo"])
        self.assertEqual(resultado.diagnosticos["diag_severidade"], 2.0)


class EventoMedidorTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_cria_evento_ativo_por_padrao(self):
        evento = EventoMedidor.objects.create(
            medidor=self.medidor, codigo="subtensao", severidade="precaria",
            mensagem="Subtensão", timestamp_inicio=timezone.now(),
        )
        self.assertTrue(evento.ativo)
        self.assertIsNone(evento.timestamp_fim)

    def test_metadata_default_e_dict_vazio(self):
        evento = EventoMedidor.objects.create(
            medidor=self.medidor, codigo="subtensao", severidade="precaria",
            mensagem="Subtensão", timestamp_inicio=timezone.now(),
        )
        self.assertEqual(evento.metadata, {})


class EstadoMedidorTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_pk_e_medidor_id(self):
        estado = EstadoMedidor.objects.create(
            medidor=self.medidor, estado="ok", atualizado_em=timezone.now(),
        )
        self.assertEqual(estado.pk, "qgbt-geral")
