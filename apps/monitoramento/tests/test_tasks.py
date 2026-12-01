"""Testes de integração das tasks -- usam um fake client Modbus em vez de
hardware/simulador real (o simulador do legado não foi portado nesta rodada,
ver spec). `task_always_eager` (Task 14) faz `.delay()` rodar na hora, sem
precisar de worker/Redis."""
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.medidores.models import Medidor
from apps.monitoramento import tasks
from apps.monitoramento.models import EstadoMedidor, EventoMedidor, Leitura, ResultadoDiagnostico
from apps.monitoramento.services import atualizar_estado


class _RegistrosFake:
    def __init__(self, registers):
        self.registers = registers

    def isError(self):
        return False


class _ClienteFake:
    """Substitui ModbusTcpClient -- devolve sempre uma leitura saudável fixa
    de iKron-03, sem abrir socket nenhum."""

    connected = True

    def connect(self):
        return True

    def read_input_registers(self, address, count, slave):
        # 64 registros zerados bastam pros testes que só checam se a linha
        # foi gravada/estado não é None -- não servem pra testar um estado
        # "ok" de verdade: tensao_l1_n=0 dispara falta_fase crítica no
        # diagnóstico real (0V é falta de fase de verdade, ver
        # diagnostico.avaliar). Testes que dependem de um resultado "ok"
        # mockam avaliar_diagnostico em vez de confiar nesses zeros.
        return _RegistrosFake([0] * max(count, 1))


def _medidor_dict(**over):
    base = {
        "medidor_id": "qgbt-geral", "tipo": "ikron03",
        "gateway_ip": "127.0.0.1", "gateway_porta": 5020, "slave_id": 1,
    }
    base.update(over)
    return base


class LerMedidorInstantaneasTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        tasks._clientes.clear()

    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_grava_leitura_no_postgres(self, _mock_client):
        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertEqual(Leitura.objects.filter(medidor_id="qgbt-geral").count(), 1)

    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_grava_resultado_diagnostico(self, _mock_client):
        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertEqual(ResultadoDiagnostico.objects.filter(medidor_id="qgbt-geral").count(), 1)

    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_atualiza_estado_medidor(self, _mock_client):
        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertIsNotNone(EstadoMedidor.objects.get(medidor_id="qgbt-geral").estado)

    def test_falha_de_leitura_nao_levanta_excecao_e_marca_problema(self):
        # gateway_porta=1 -- nada escutando, ModbusTcpClient real vai falhar
        # ao ler (connect() ou read_input_registers() levantam ConnectionException).
        tasks.ler_medidor_instantaneas(_medidor_dict(gateway_porta=1))

        self.assertEqual(Leitura.objects.filter(medidor_id="qgbt-geral").count(), 0)
        self.assertEqual(EstadoMedidor.objects.get(medidor_id="qgbt-geral").estado, "problema")

    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_anomalia_critica_sem_persistencia_vira_problema_na_hora(self, _mock_client, mock_avaliar):
        # falta_fase tem persistência 0 (crítico de verdade, ver
        # tasks.PERSISTENCIA_SEGUNDOS) -- estado visível reflete o evento
        # já promovido no mesmo ciclo, não precisa de 2ª chamada.
        mock_avaliar.return_value = ({}, ["falta_fase"], [])

        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertEqual(EstadoMedidor.objects.get(medidor_id="qgbt-geral").estado, "problema")

    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_falta_fase_parcial_informa_quais_fases(self, _mock_client, mock_avaliar):
        # bug real: diagnostico.py já calculava diag_falta_fase_fases, mas
        # tasks.py nunca usava esse valor -- mensagem ficava só "Falta Fase
        # Parcial", sem dizer qual fase (item 2 do pedido do cliente: tem
        # que informar quais fases foram afetadas).
        mock_avaliar.return_value = (
            {"diag_falta_fase_fases": ("L1,L3", None)}, ["falta_fase_parcial"], [],
        )

        tasks.ler_medidor_instantaneas(_medidor_dict())

        evento = EventoMedidor.objects.get(medidor_id="qgbt-geral", codigo="falta_fase_parcial")
        self.assertIn("Fases: L1, L3", evento.mensagem)

    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_sobrecorrente_informa_quais_fases(self, _mock_client, mock_avaliar):
        mock_avaliar.return_value = (
            {"diag_sobrecorrente_fases": ("L2", None)}, ["sobrecorrente"], [],
        )

        tasks.ler_medidor_instantaneas(_medidor_dict())

        evento = EventoMedidor.objects.get(medidor_id="qgbt-geral", codigo="sobrecorrente")
        self.assertIn("Fases: L2", evento.mensagem)

    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_anomalia_com_persistencia_nao_muda_estado_antes_de_persistir(self, _mock_client, mock_avaliar):
        # bug real encontrado ao vivo: o badge de estado usava o
        # `estado_atual` bruto (pré-persistência) e piscava "atencao" na
        # mesma oscilação de 10s que a persistência existe pra filtrar,
        # ficando inconsistente com a coluna "Alertas" (0 alertas ativos).
        mock_avaliar.return_value = ({}, [], ["subtensao"])

        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertEqual(EstadoMedidor.objects.get(medidor_id="qgbt-geral").estado, "ok")

    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_anomalia_precaria_vira_atencao_apos_persistir(self, _mock_client, mock_avaliar):
        mock_avaliar.return_value = ({}, [], ["subtensao"])
        tasks.ler_medidor_instantaneas(_medidor_dict())
        pendencia = EventoMedidor.objects.get(
            medidor_id="qgbt-geral", codigo="subtensao", ativo=False, timestamp_fim__isnull=True,
        )
        pendencia.timestamp_inicio = timezone.now() - timedelta(seconds=200)
        pendencia.save(update_fields=["timestamp_inicio"])

        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertEqual(EstadoMedidor.objects.get(medidor_id="qgbt-geral").estado, "atencao")

    # ponytail: leituras zeradas do _ClienteFake não são "saudáveis" de
    # verdade pro diagnóstico real -- tensao_l1_n=0 dispara falta_fase
    # crítica (correto: 0V é falta de fase de verdade). Mocka avaliar_
    # diagnostico aqui também (mesmo padrão dos dois testes acima) pra
    # isolar o que este teste quer verificar: a transição problema -> ok.
    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_recupera_de_problema_para_ok(self, _mock_client, mock_avaliar):
        mock_avaliar.return_value = ({}, [], [])
        atualizar_estado("qgbt-geral", "problema")

        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertEqual(EstadoMedidor.objects.get(medidor_id="qgbt-geral").estado, "ok")

    def test_falha_de_leitura_abre_evento_comunicacao_perdida(self):
        tasks.ler_medidor_instantaneas(_medidor_dict(gateway_porta=1))

        self.assertTrue(EventoMedidor.objects.filter(
            medidor_id="qgbt-geral", codigo="comunicacao_perdida", ativo=True,
        ).exists())

    def test_falha_de_leitura_descarta_pendencias(self):
        # sem isso, um pico pontual logo após a volta da comunicação abriria
        # evento com o horário de antes da queda (persistência já "cumprida").
        EventoMedidor.objects.create(
            medidor_id="qgbt-geral", codigo="subtensao", severidade="pendente", mensagem="",
            ativo=False, timestamp_inicio=timezone.now() - timedelta(hours=1), metadata={},
        )

        tasks.ler_medidor_instantaneas(_medidor_dict(gateway_porta=1))

        self.assertFalse(EventoMedidor.objects.filter(codigo="subtensao").exists())

    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_recuperacao_de_comunicacao_fecha_evento(self, _mock_client, mock_avaliar):
        mock_avaliar.return_value = ({}, [], [])
        EventoMedidor.objects.create(
            medidor_id="qgbt-geral", codigo="comunicacao_perdida", severidade="critica",
            mensagem="Comunicação Perdida", ativo=True, timestamp_inicio=timezone.now(),
        )

        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertFalse(EventoMedidor.objects.filter(
            medidor_id="qgbt-geral", codigo="comunicacao_perdida", ativo=True,
        ).exists())

    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_anomalia_critica_abre_evento_na_hora_sem_persistencia(self, _mock_client, mock_avaliar):
        mock_avaliar.return_value = ({}, ["falta_fase"], [])

        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertTrue(EventoMedidor.objects.filter(
            medidor_id="qgbt-geral", codigo="falta_fase", ativo=True,
        ).exists())

    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_anomalia_com_persistencia_nao_abre_no_primeiro_ciclo(self, _mock_client, mock_avaliar):
        # pedido do cliente: desbalanceamento_corrente oscilou 10x em 90min
        # no qgbt-geral antes desta mudança -- não pode abrir/notificar no
        # primeiro ciclo em que aparece, só depois de persistir.
        mock_avaliar.return_value = ({}, [], ["desbalanceamento_corrente"])

        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertFalse(EventoMedidor.objects.filter(
            medidor_id="qgbt-geral", codigo="desbalanceamento_corrente", ativo=True,
        ).exists())
        self.assertTrue(EventoMedidor.objects.filter(
            medidor_id="qgbt-geral", codigo="desbalanceamento_corrente", ativo=False, timestamp_fim__isnull=True,
        ).exists())

    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_anomalia_com_persistencia_abre_apos_tempo_minimo(self, _mock_client, mock_avaliar):
        mock_avaliar.return_value = ({}, [], ["desbalanceamento_corrente"])
        tasks.ler_medidor_instantaneas(_medidor_dict())
        pendencia = EventoMedidor.objects.get(
            medidor_id="qgbt-geral", codigo="desbalanceamento_corrente", ativo=False, timestamp_fim__isnull=True,
        )
        pendencia.timestamp_inicio = timezone.now() - timedelta(seconds=200)
        pendencia.save(update_fields=["timestamp_inicio"])

        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertTrue(EventoMedidor.objects.filter(
            medidor_id="qgbt-geral", codigo="desbalanceamento_corrente", ativo=True,
        ).exists())

    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_anomalia_com_persistencia_que_some_descarta_pendencia(self, _mock_client, mock_avaliar):
        mock_avaliar.return_value = ({}, [], ["desbalanceamento_corrente"])
        tasks.ler_medidor_instantaneas(_medidor_dict())
        self.assertTrue(EventoMedidor.objects.filter(
            medidor_id="qgbt-geral", codigo="desbalanceamento_corrente", ativo=False, timestamp_fim__isnull=True,
        ).exists())

        mock_avaliar.return_value = ({}, [], [])
        tasks.ler_medidor_instantaneas(_medidor_dict())

        self.assertFalse(EventoMedidor.objects.filter(
            medidor_id="qgbt-geral", codigo="desbalanceamento_corrente",
        ).exists())


@override_settings(WEBHOOK_URL_POWER_AUTOMATE="https://exemplo.com/webhook")
class DisparoWebhookTests(TestCase):
    """Sem WEBHOOK_URL_POWER_AUTOMATE no .env (a maioria dos ambientes),
    disparar_webhook_evento é no-op -- ver test_webhook.py pros testes de
    montar_payload/enviar em si. Aqui só confirma que os pontos certos do
    ciclo de eventos chamam .delay() quando a URL existe."""

    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        tasks._clientes.clear()

    @patch("apps.monitoramento.tasks.webhook.enviar")
    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_abertura_imediata_dispara_webhook(self, _mock_client, mock_avaliar, mock_enviar):
        mock_avaliar.return_value = ({}, ["falta_fase"], [])

        tasks.ler_medidor_instantaneas(_medidor_dict())

        mock_enviar.assert_called_once()
        url, payload = mock_enviar.call_args[0]
        self.assertEqual(url, "https://exemplo.com/webhook")
        self.assertEqual(payload["tipo"], "abertura")
        self.assertEqual(payload["codigo"], "falta_fase")

    @patch("apps.monitoramento.tasks.webhook.enviar")
    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_promocao_de_pendencia_dispara_webhook(self, _mock_client, mock_avaliar, mock_enviar):
        mock_avaliar.return_value = ({}, [], ["subtensao"])
        tasks.ler_medidor_instantaneas(_medidor_dict())
        mock_enviar.assert_not_called()  # 1º ciclo -- só registrou a pendência

        pendencia = EventoMedidor.objects.get(
            medidor_id="qgbt-geral", codigo="subtensao", ativo=False, timestamp_fim__isnull=True,
        )
        pendencia.timestamp_inicio = timezone.now() - timedelta(seconds=200)
        pendencia.save(update_fields=["timestamp_inicio"])

        tasks.ler_medidor_instantaneas(_medidor_dict())

        mock_enviar.assert_called_once()
        self.assertEqual(mock_enviar.call_args[0][1]["tipo"], "abertura")

    @patch("apps.monitoramento.tasks.webhook.enviar")
    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_fechamento_dispara_webhook(self, _mock_client, mock_avaliar, mock_enviar):
        mock_avaliar.return_value = ({}, ["falta_fase"], [])
        tasks.ler_medidor_instantaneas(_medidor_dict())
        mock_enviar.reset_mock()

        mock_avaliar.return_value = ({}, [], [])
        tasks.ler_medidor_instantaneas(_medidor_dict())

        mock_enviar.assert_called_once()
        self.assertEqual(mock_enviar.call_args[0][1]["tipo"], "fechamento")

    @patch("apps.monitoramento.tasks.webhook.enviar")
    def test_falha_de_comunicacao_dispara_webhook(self, mock_enviar):
        tasks.ler_medidor_instantaneas(_medidor_dict(gateway_porta=1))

        mock_enviar.assert_called_once()
        self.assertEqual(mock_enviar.call_args[0][1]["codigo"], "comunicacao_perdida")

    @override_settings(WEBHOOK_URL_POWER_AUTOMATE="")
    @patch("apps.monitoramento.tasks.webhook.enviar")
    @patch("apps.monitoramento.tasks.avaliar_diagnostico")
    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_sem_url_no_env_nao_dispara(self, _mock_client, mock_avaliar, mock_enviar):
        mock_avaliar.return_value = ({}, ["falta_fase"], [])

        tasks.ler_medidor_instantaneas(_medidor_dict())

        mock_enviar.assert_not_called()


class LerMedidorAcumulativasTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        tasks._clientes.clear()

    @patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake())
    def test_grava_leitura_energia(self, _mock_client):
        from apps.monitoramento.models import LeituraEnergia

        tasks.ler_medidor_acumulativas(_medidor_dict())

        self.assertEqual(LeituraEnergia.objects.filter(medidor_id="qgbt-geral").count(), 1)


class LerTodosMedidoresTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="ativo", tipo="ikron03", nome_local="Ativo",
            gateway_ip="127.0.0.1", gateway_porta=1, slave_id=1, ativo=True,
        )
        Medidor.objects.create(
            medidor_id="inativo", tipo="ikron03", nome_local="Inativo",
            gateway_ip="127.0.0.1", gateway_porta=1, slave_id=2, ativo=False,
        )
        tasks._clientes.clear()

    @patch("apps.monitoramento.tasks.ler_medidor_instantaneas.apply_async")
    def test_dispara_so_para_medidores_ativos(self, mock_apply):
        tasks.ler_todos_medidores()

        self.assertEqual(mock_apply.call_count, 1)
        self.assertEqual(mock_apply.call_args.kwargs["args"][0]["medidor_id"], "ativo")

    @patch("apps.monitoramento.tasks.ler_medidor_instantaneas.apply_async")
    def test_leitura_enfileirada_expira(self, mock_apply):
        # sem expires, gateway lento acumula fila e grava leitura velha com horário novo
        tasks.ler_todos_medidores()

        self.assertEqual(mock_apply.call_args.kwargs["expires"], tasks.LEITURA_EXPIRA_S)

    @patch("apps.monitoramento.tasks.ModbusTcpClient")
    def test_cliente_modbus_com_timeout_curto(self, mock_cliente):
        tasks.get_client({"gateway_ip": "10.255.255.1", "gateway_porta": 502})

        kwargs = mock_cliente.call_args.kwargs
        self.assertEqual(kwargs["timeout"], tasks.MODBUS_TIMEOUT_S)
        self.assertEqual(kwargs["retries"], tasks.MODBUS_RETRIES)


class PodarLeiturasTaskTests(TestCase):
    def test_nao_levanta_excecao_sem_leituras(self):
        tasks.podar_leituras()


class CicloDeEventoTests(TestCase):
    """Fluxo inteiro de uma anomalia com persistência: aparece -> pendente ->
    abre -> some -> fecha, e a queda de comunicação no meio do caminho."""

    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        tasks._clientes.clear()

    def _ciclo(self, precarias):
        with patch("apps.monitoramento.tasks.avaliar_diagnostico", return_value=({}, [], precarias)), \
                patch("apps.monitoramento.tasks.get_client", return_value=_ClienteFake()):
            tasks.ler_medidor_instantaneas(_medidor_dict())

    def _envelhecer_pendencia(self, segundos=200):
        EventoMedidor.objects.filter(codigo="subtensao", ativo=False, timestamp_fim__isnull=True).update(
            timestamp_inicio=timezone.now() - timedelta(seconds=segundos),
        )

    def _eventos(self):
        return EventoMedidor.objects.filter(medidor_id="qgbt-geral", codigo="subtensao")

    def test_aparece_persiste_abre_some_fecha(self):
        self._ciclo(["subtensao"])
        self.assertEqual(self._eventos().filter(ativo=True).count(), 0)  # só pendente
        self.assertEqual(self._eventos().count(), 1)

        self._envelhecer_pendencia()
        self._ciclo(["subtensao"])
        self.assertEqual(self._eventos().filter(ativo=True).count(), 1)  # persistiu: abriu
        self.assertEqual(EstadoMedidor.objects.get(medidor_id="qgbt-geral").estado, "atencao")

        self._ciclo([])
        evento = self._eventos().get()
        self.assertFalse(evento.ativo)
        self.assertIsNotNone(evento.timestamp_fim)
        self.assertEqual(EstadoMedidor.objects.get(medidor_id="qgbt-geral").estado, "ok")

    def test_oscilacao_curta_nao_abre_evento(self):
        self._ciclo(["subtensao"])
        self._ciclo([])

        self.assertFalse(self._eventos().exists())

    def test_queda_no_meio_reinicia_a_persistencia(self):
        self._ciclo(["subtensao"])
        self._envelhecer_pendencia()

        tasks.ler_medidor_instantaneas(_medidor_dict(gateway_porta=1))  # gateway fora
        self._ciclo(["subtensao"])  # volta com a anomalia

        self.assertEqual(self._eventos().filter(ativo=True).count(), 0)  # recomeçou a contar
