from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.medidores.models import Configuracao, Medidor
from apps.monitoramento.models import EventoMedidor, Leitura, LeituraEnergia, ResultadoDiagnostico
from apps.monitoramento.services import (
    atualizar_estado,
    gravar_evento_medidor,
    gravar_leitura,
    gravar_leitura_energia,
    gravar_resultado_diagnostico,
    listar_eventos_ativos_medidor,
    obter_estado,
    podar_leituras_antigas,
)


class EstadoTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_obter_estado_retorna_none_para_medidor_nunca_visto(self):
        self.assertIsNone(obter_estado("qgbt-geral"))

    def test_atualizar_estado_grava_e_obter_estado_le(self):
        atualizar_estado("qgbt-geral", "ok")
        self.assertEqual(obter_estado("qgbt-geral"), "ok")

    def test_primeira_leitura_retorna_true(self):
        self.assertTrue(atualizar_estado("qgbt-geral", "ok"))

    def test_sem_mudanca_retorna_false(self):
        atualizar_estado("qgbt-geral", "ok")
        self.assertFalse(atualizar_estado("qgbt-geral", "ok"))

    def test_com_mudanca_retorna_true_e_sobrescreve(self):
        atualizar_estado("qgbt-geral", "ok")
        self.assertTrue(atualizar_estado("qgbt-geral", "problema"))
        self.assertEqual(obter_estado("qgbt-geral"), "problema")


class GravarLeituraTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_grava_valores_nas_colunas_certas(self):
        ts = timezone.now()
        valores = {"tensao_l1_n": (220.0, "Vca"), "frequencia": (60.0, "Hz"), "codigo_erro": (0.0, None)}

        gravado = gravar_leitura("qgbt-geral", valores, ts)

        self.assertTrue(gravado)
        leitura = Leitura.objects.get(medidor_id="qgbt-geral")
        self.assertEqual(leitura.tensao_l1_n, 220.0)
        self.assertEqual(leitura.frequencia, 60.0)
        self.assertEqual(leitura.codigo_erro, 0)

    def test_nao_grava_de_novo_dentro_do_intervalo_minimo(self):
        ts = timezone.now()
        gravar_leitura("qgbt-geral", {"frequencia": (60.0, "Hz")}, ts, min_interval_seconds=300)

        gravado = gravar_leitura(
            "qgbt-geral", {"frequencia": (60.1, "Hz")}, ts + timedelta(seconds=10),
            min_interval_seconds=300,
        )

        self.assertFalse(gravado)
        self.assertEqual(Leitura.objects.count(), 1)

    def test_grava_de_novo_apos_o_intervalo_minimo(self):
        ts = timezone.now()
        gravar_leitura("qgbt-geral", {"frequencia": (60.0, "Hz")}, ts, min_interval_seconds=300)

        gravado = gravar_leitura(
            "qgbt-geral", {"frequencia": (60.1, "Hz")}, ts + timedelta(seconds=301),
            min_interval_seconds=300,
        )

        self.assertTrue(gravado)
        self.assertEqual(Leitura.objects.count(), 2)


class GravarLeituraEnergiaTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_grava_valores_de_energia(self):
        ts = timezone.now()
        valores = {"energia_ativa_positiva": (1234.5, "kWh"), "demanda_ativa": (10.0, "kW")}

        gravar_leitura_energia("qgbt-geral", valores, ts)

        leitura = LeituraEnergia.objects.get(medidor_id="qgbt-geral")
        self.assertEqual(leitura.energia_ativa_positiva, 1234.5)


class GravarResultadoDiagnosticoTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_grava_estado_criticas_e_diagnosticos(self):
        ts = timezone.now()
        diagnosticos = {"diag_severidade": (2.0, None)}

        gravar_resultado_diagnostico("qgbt-geral", "problema", ["fp_baixo"], [], diagnosticos, ts)

        resultado = ResultadoDiagnostico.objects.get(medidor_id="qgbt-geral")
        self.assertEqual(resultado.estado, "problema")
        self.assertEqual(resultado.criticas, ["fp_baixo"])
        self.assertEqual(resultado.diagnosticos["diag_severidade"], 2.0)

    def test_nao_grava_de_novo_dentro_do_intervalo_minimo(self):
        ts = timezone.now()
        gravar_resultado_diagnostico("qgbt-geral", "ok", [], [], {}, ts, min_interval_seconds=300)

        gravado = gravar_resultado_diagnostico(
            "qgbt-geral", "problema", ["fp_baixo"], [], {}, ts + timedelta(seconds=10),
            min_interval_seconds=300,
        )

        self.assertFalse(gravado)
        self.assertEqual(ResultadoDiagnostico.objects.count(), 1)


class EventoMedidorServiceTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_abre_evento_novo(self):
        gravar_evento_medidor("qgbt-geral", "subtensao", "precaria", "Subtensão", timezone.now())
        self.assertEqual(listar_eventos_ativos_medidor("qgbt-geral"), {"subtensao"})

    def test_nao_duplica_evento_ja_aberto(self):
        ts = timezone.now()
        gravar_evento_medidor("qgbt-geral", "subtensao", "precaria", "Subtensão", ts)
        gravar_evento_medidor("qgbt-geral", "subtensao", "precaria", "Subtensão", ts + timedelta(seconds=10))

        from apps.monitoramento.models import EventoMedidor
        self.assertEqual(EventoMedidor.objects.filter(medidor_id="qgbt-geral", ativo=True).count(), 1)

    def test_corrida_na_abertura_devolve_none_sem_duplicar(self):
        # simula a outra leitura ganhando a corrida: o exists() não vê o evento,
        # mas a constraint do banco barra o segundo create.
        from unittest.mock import patch

        from apps.monitoramento.models import EventoMedidor

        ts = timezone.now()
        gravar_evento_medidor("qgbt-geral", "subtensao", "precaria", "Subtensão", ts)
        with patch.object(EventoMedidor.objects, "filter") as filtro:
            filtro.return_value.exists.return_value = False
            segundo = gravar_evento_medidor("qgbt-geral", "subtensao", "precaria", "Subtensão", ts)

        self.assertIsNone(segundo)
        self.assertEqual(EventoMedidor.objects.filter(medidor_id="qgbt-geral", ativo=True).count(), 1)

    def test_fecha_evento_ativo(self):
        ts = timezone.now()
        gravar_evento_medidor("qgbt-geral", "subtensao", "precaria", "Subtensão", ts, ativo=True)

        gravar_evento_medidor("qgbt-geral", "subtensao", "informacao", "Voltou ao normal", ts + timedelta(minutes=1), ativo=False)

        self.assertEqual(listar_eventos_ativos_medidor("qgbt-geral"), set())

    def test_fechar_evento_atualiza_severidade_e_mensagem(self):
        # sem isso, o evento fica ativo=False mas com a severidade/mensagem
        # de quando foi aberto (ex: "critica") -- dot da notificação
        # continuaria vermelho pra sempre mesmo já resolvido.
        from apps.monitoramento.models import EventoMedidor

        ts = timezone.now()
        gravar_evento_medidor("qgbt-geral", "subtensao", "critica", "Subtensão - L2 - 180V", ts, ativo=True)

        gravar_evento_medidor("qgbt-geral", "subtensao", "informacao", "Voltou ao normal", ts + timedelta(minutes=1), ativo=False)

        evento = EventoMedidor.objects.get(medidor_id="qgbt-geral", codigo="subtensao")
        self.assertEqual(evento.severidade, "informacao")
        self.assertEqual(evento.mensagem, "Voltou ao normal")


class PodarLeiturasTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        Configuracao.objects.create(retencao_leituras_dias=30)

    def test_apaga_leituras_mais_velhas_que_a_retencao_configurada(self):
        antiga = timezone.now() - timedelta(days=31)
        recente = timezone.now() - timedelta(days=1)
        Leitura.objects.create(medidor_id="qgbt-geral", timestamp_leitura=antiga)
        Leitura.objects.create(medidor_id="qgbt-geral", timestamp_leitura=recente)

        apagadas = podar_leituras_antigas()

        self.assertEqual(apagadas, 1)
        self.assertEqual(Leitura.objects.count(), 1)

    def test_sem_configuracao_usa_5_anos_como_padrao(self):
        Configuracao.objects.all().delete()
        antiga = timezone.now() - timedelta(days=1826)
        Leitura.objects.create(medidor_id="qgbt-geral", timestamp_leitura=antiga)

        apagadas = podar_leituras_antigas()

        self.assertEqual(apagadas, 1)
        Leitura.objects.create(medidor_id="qgbt-geral", timestamp_leitura=timezone.now() - timedelta(days=1000))
        self.assertEqual(podar_leituras_antigas(), 0)  # 1000 dias (~2,7 anos) fica


class PodaDiagnosticoEventosTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        self.antiga = timezone.now() - timedelta(days=1826)

    def test_apaga_diagnostico_e_evento_encerrado_antigos(self):
        ResultadoDiagnostico.objects.create(medidor_id="qgbt-geral", estado="ok", timestamp_resultado=self.antiga)
        EventoMedidor.objects.create(
            medidor_id="qgbt-geral", codigo="subtensao", severidade="informacao", mensagem="",
            ativo=False, timestamp_inicio=self.antiga, timestamp_fim=self.antiga,
        )

        self.assertEqual(podar_leituras_antigas(), 2)

        self.assertFalse(ResultadoDiagnostico.objects.exists() or EventoMedidor.objects.exists())

    def test_preserva_evento_ativo_e_registros_recentes(self):
        EventoMedidor.objects.create(
            medidor_id="qgbt-geral", codigo="subtensao", severidade="critica", mensagem="",
            ativo=True, timestamp_inicio=self.antiga,
        )
        ResultadoDiagnostico.objects.create(medidor_id="qgbt-geral", estado="ok", timestamp_resultado=timezone.now())

        self.assertEqual(podar_leituras_antigas(), 0)

        self.assertEqual(EventoMedidor.objects.count(), 1)
        self.assertEqual(ResultadoDiagnostico.objects.count(), 1)


class FechamentoPreservaAlertaTests(TestCase):
    def setUp(self):
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_fechar_guarda_mensagem_e_severidade_originais(self):
        ts = timezone.now()
        gravar_evento_medidor("qgbt-geral", "subtensao", "critica", "Subtensao - L2 - 190V", ts, ativo=True, metadata={"estado": "problema", "detalhe": "L2 190 V"})
        evento = gravar_evento_medidor("qgbt-geral", "subtensao", "informacao", "Subtensao - Regularizado", ts, ativo=False, metadata={"estado": "ok"})
        self.assertEqual(evento.severidade, "informacao")
        self.assertEqual(evento.metadata, {"estado": "ok", "detalhe": "L2 190 V", "alerta_mensagem": "Subtensao - L2 - 190V", "alerta_severidade": "critica"})
