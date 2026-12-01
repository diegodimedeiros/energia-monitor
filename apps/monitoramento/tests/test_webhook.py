from unittest.mock import patch

import requests
from django.test import TestCase
from django.utils import timezone

from apps.medidores.models import Medidor
from apps.monitoramento import webhook
from apps.monitoramento.models import EventoMedidor


class MontarPayloadTests(TestCase):
    def setUp(self):
        Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT Geral",
            gateway_ip="127.0.0.1", gateway_porta=502, slave_id=1,
        )

    def test_abertura_sem_timestamp_fim(self):
        evento = EventoMedidor.objects.create(
            medidor_id="qgbt-geral", codigo="desbalanceamento_corrente", severidade="critica",
            mensagem="Desbalanceamento Corrente - L2 - 41.9A, 37,52%", ativo=True,
            timestamp_inicio=timezone.now(),
        )

        payload = webhook.montar_payload(evento, "abertura")

        self.assertEqual(payload["tipo"], "abertura")
        self.assertEqual(payload["medidor_id"], "qgbt-geral")
        self.assertEqual(payload["medidor_nome"], "QGBT Geral")
        self.assertEqual(payload["nome_amigavel"], "Desequilíbrio de corrente")
        self.assertIsNone(payload["timestamp_fim"])
        self.assertIsNone(payload["timestamp_fim_local"])
        self.assertIsNone(payload["duracao_segundos"])
        # hh:mm:ss dd/mm/aaaa -- ISO cru é ilegível direto num cartão do Teams
        self.assertRegex(payload["timestamp_inicio_local"], r"^\d{2}:\d{2}:\d{2} \d{2}/\d{2}/\d{4}$")

    def test_fechamento_calcula_duracao(self):
        inicio = timezone.now()
        evento = EventoMedidor.objects.create(
            medidor_id="qgbt-geral", codigo="subtensao", severidade="informacao",
            mensagem="Subtensão - Regularizado", ativo=False,
            timestamp_inicio=inicio, timestamp_fim=inicio + timezone.timedelta(seconds=185),
        )

        payload = webhook.montar_payload(evento, "fechamento")

        self.assertEqual(payload["duracao_segundos"], 185)
        self.assertIsNotNone(payload["timestamp_fim"])
        self.assertRegex(payload["timestamp_fim_local"], r"^\d{2}:\d{2}:\d{2} \d{2}/\d{2}/\d{4}$")


class EnviarTests(TestCase):
    @patch("apps.monitoramento.webhook.requests.post")
    def test_posta_payload_na_url(self, mock_post):
        mock_post.return_value.raise_for_status.return_value = None

        webhook.enviar("https://exemplo.com/webhook", {"foo": "bar"})

        mock_post.assert_called_once_with(
            "https://exemplo.com/webhook", json={"foo": "bar"}, timeout=webhook.TIMEOUT_SEGUNDOS,
        )

    @patch("apps.monitoramento.webhook.requests.post", side_effect=requests.exceptions.ConnectionError("timeout"))
    def test_falha_de_rede_nao_levanta(self, _mock_post):
        # não pode derrubar a task de coleta que chamou isso
        webhook.enviar("https://exemplo.com/webhook", {"foo": "bar"})
