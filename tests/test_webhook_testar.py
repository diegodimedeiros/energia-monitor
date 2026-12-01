from types import SimpleNamespace
from unittest.mock import patch

import requests

from django.contrib.auth import get_user_model
from django.test import RequestFactory, SimpleTestCase, TestCase

from core.views import WebhookTestarView, _url_webhook_permitida

PUBLICO = [(2, 1, 6, "", ("52.1.2.3", 443))]


@patch("core.views.socket.getaddrinfo", return_value=PUBLICO)
class UrlWebhookPermitidaTests(SimpleTestCase):
    """Botão "testar webhook": só destinos conhecidos de webhook, https, porta
    443 e IP público. Lista de domínios fecha o DNS rebinding (domínio do
    atacante que responde IP público na validação e interno no envio)."""

    def test_destinos_conhecidos_aceitos(self, _dns):
        for url in (
            "https://default480ec.4f.environment.api.powerplatform.com:443/powerautomate/x",
            "https://prod-123.westus.logic.azure.com/workflows/x",
            "https://empresa.webhook.office.com/webhookb2/x",
            "https://outlook.office.com/webhook/x",
        ):
            self.assertTrue(_url_webhook_permitida(url), url)

    def test_outros_destinos_recusados(self, _dns):
        for url in (
            "http://prod-1.westus.logic.azure.com/x",          # sem https
            "https://atacante.example.com/x",                   # domínio fora da lista
            "https://logic.azure.com.atacante.com/x",           # sufixo falso
            "https://prod-1.westus.logic.azure.com:6379/x",     # porta diferente de 443
            "https://user@outlook.office.com/x",                # credencial na URL
            "https://52.1.2.3/x",                               # IP direto
        ):
            self.assertFalse(_url_webhook_permitida(url), url)

    def test_dominio_conhecido_resolvendo_para_ip_interno_recusado(self, dns):
        dns.return_value = [(2, 1, 6, "", ("10.0.0.5", 443))]
        self.assertFalse(_url_webhook_permitida("https://outlook.office.com/webhook/x"))


class PaginaWebhookTests(TestCase):
    def test_pagina_renderiza_com_botao_testar(self):
        self.client.force_login(get_user_model().objects.create_user("u", password="x"))

        resposta = self.client.get("/webhook/adicionar/")

        self.assertContains(resposta, "btn-testar-webhook")
        self.assertContains(resposta, "Exemplo do corpo enviado")


@patch("core.views.socket.getaddrinfo", return_value=PUBLICO)
class WebhookTestarLogTests(SimpleTestCase):
    def test_falha_nao_loga_url_nem_token(self, _dns):
        url = "https://prod-1.westus.logic.azure.com/workflows/x?sig=TOKEN-SECRETO"
        request = RequestFactory().post("/webhook/testar/", {"webhook_url": url})
        request.user = SimpleNamespace(is_authenticated=True)
        erro = requests.ConnectionError(f"falhou em {url}")

        with patch("core.views.requests.post", side_effect=erro):
            with self.assertLogs("core.views", level="WARNING") as logs:
                resposta = WebhookTestarView.as_view()(request)

        saida = "\n".join(logs.output)
        self.assertNotIn("TOKEN-SECRETO", saida)
        self.assertIn("prod-1.westus.logic.azure.com", saida)
        self.assertEqual(resposta.status_code, 200)
