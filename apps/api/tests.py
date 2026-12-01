import ipaddress
import json
from unittest.mock import patch

import requests
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.medidores.models import Medidor
from apps.monitoramento.models import EstadoMedidor, Leitura

from .models import Token


class LoginAPIViewTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # limite de tentativas de login é compartilhado entre testes
        self.user = User.objects.create_user(username="ana", password="senha-forte-123")

    def test_credenciais_corretas_devolve_token(self):
        resposta = self.client.post(
            reverse("api_login"), data=json.dumps({"username": "ana", "password": "senha-forte-123"}),
            content_type="application/json",
        )
        self.assertEqual(resposta.status_code, 200)
        chave = resposta.json()["token"]
        self.assertEqual(Token.objects.get(user=self.user).key, chave)

    def test_login_reaproveita_token_existente(self):
        token_existente = Token.objects.create(user=self.user)
        resposta = self.client.post(
            reverse("api_login"), data=json.dumps({"username": "ana", "password": "senha-forte-123"}),
            content_type="application/json",
        )
        self.assertEqual(resposta.json()["token"], token_existente.key)
        self.assertEqual(Token.objects.filter(user=self.user).count(), 1)

    def test_credenciais_erradas_401(self):
        resposta = self.client.post(
            reverse("api_login"), data=json.dumps({"username": "ana", "password": "errada"}),
            content_type="application/json",
        )
        self.assertEqual(resposta.status_code, 401)

    def test_login_recusado_fica_registrado_com_ip_e_usuario(self):
        with self.assertLogs("apps.api.middleware", level="WARNING") as registro:
            self.client.post(
                reverse("api_login"), data=json.dumps({"username": "ana", "password": "errada"}),
                content_type="application/json", HTTP_CF_CONNECTING_IP="203.0.113.7", REMOTE_ADDR="10.0.0.5",
            )
        self.assertIn("usuario='ana' ip=203.0.113.7", registro.output[0])
        self.assertNotIn("errada", registro.output[0])

    def test_corpo_invalido_400(self):
        resposta = self.client.post(reverse("api_login"), data="não é json", content_type="application/json")
        self.assertEqual(resposta.status_code, 400)

    def test_json_que_nao_e_objeto_400(self):
        for corpo in ("1", "[]", '"texto"', "null"):
            resposta = self.client.post(reverse("api_login"), data=corpo, content_type="application/json")
            self.assertEqual(resposta.status_code, 400, corpo)


@override_settings(TURNSTILE_SECRET_KEY="segredo-de-teste")
class LoginTurnstileTests(TestCase):
    """Com a chave configurada (produção), o captcha é checado antes da senha.
    A chamada à Cloudflare é simulada -- nenhum teste sai pra internet."""

    def setUp(self):
        User.objects.create_user(username="ana", password="senha-forte-123")
        from django.core.cache import cache
        cache.clear()  # limite de tentativas por IP é compartilhado entre testes

    def _login(self, **extra):
        corpo = {"username": "ana", "password": "senha-forte-123", **extra}
        return self.client.post(reverse("api_login"), data=json.dumps(corpo), content_type="application/json")

    def _cloudflare_responde(self, mock_post, success):
        mock_post.return_value.json.return_value = {"success": success}

    @patch("apps.api.views.requests.post")
    def test_sem_captcha_recusa_sem_consultar_cloudflare(self, mock_post):
        self.assertEqual(self._login().status_code, 400)
        mock_post.assert_not_called()

    @patch("apps.api.views.requests.post")
    def test_captcha_invalido_recusa_mesmo_com_senha_certa(self, mock_post):
        self._cloudflare_responde(mock_post, False)
        resposta = self._login(turnstile="token-ruim")
        self.assertEqual(resposta.status_code, 400)
        self.assertNotIn("token", resposta.json())

    @patch("apps.api.views.requests.post", side_effect=requests.ConnectionError)
    def test_cloudflare_fora_do_ar_falha_fechado(self, _mock_post):
        self.assertEqual(self._login(turnstile="qualquer").status_code, 400)

    @patch("apps.api.views.requests.post")
    def test_captcha_valido_segue_para_a_senha(self, mock_post):
        self._cloudflare_responde(mock_post, True)
        self.assertEqual(self._login(turnstile="token-bom").status_code, 200)
        self.assertEqual(self._login(turnstile="token-bom", password="errada").status_code, 401)
        enviado = mock_post.call_args.kwargs["data"]
        self.assertEqual(enviado["secret"], "segredo-de-teste")
        self.assertEqual(enviado["response"], "token-bom")


class TokenRequiredMixinTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="ana", password="senha-forte-123")
        self.token = Token.objects.create(user=self.user)

    def test_sem_header_authorization_401(self):
        resposta = self.client.get(reverse("api_home"))
        self.assertEqual(resposta.status_code, 401)

    def test_token_invalido_401(self):
        resposta = self.client.get(reverse("api_home"), HTTP_AUTHORIZATION="Bearer nao-existe")
        self.assertEqual(resposta.status_code, 401)

    def test_token_valido_200(self):
        resposta = self.client.get(reverse("api_home"), HTTP_AUTHORIZATION=f"Bearer {self.token.key}")
        self.assertEqual(resposta.status_code, 200)


@override_settings(TOKEN_VALIDADE_HORAS=8, TOKEN_INATIVIDADE_MINUTOS=30)
class ValidadeTokenTests(TestCase):
    """Token da API pública: no máximo TOKEN_VALIDADE_HORAS desde o login e
    TOKEN_INATIVIDADE_MINUTOS sem uso. Vencido, é recusado e apagado, e o
    próximo login gera chave nova (rotação sem intervenção manual)."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # limite de tentativas de login é compartilhado entre testes
        self.user = User.objects.create_user(username="ana", password="senha-forte-123")
        self.token = Token.objects.create(user=self.user)

    def _envelhecer(self, criado_ha=None, usado_ha=None):
        agora = timezone.now()
        campos = {}
        if criado_ha is not None:
            campos["criado_em"] = agora - criado_ha
        if usado_ha is not None:
            campos["usado_em"] = agora - usado_ha
        Token.objects.filter(pk=self.token.pk).update(**campos)

    def _home(self, chave):
        return self.client.get(reverse("api_home"), HTTP_AUTHORIZATION=f"Bearer {chave}")

    def _login(self):
        return self.client.post(
            reverse("api_login"), data=json.dumps({"username": "ana", "password": "senha-forte-123"}),
            content_type="application/json",
        )

    def test_token_em_uso_dentro_das_8h_aceito(self):
        h = timezone.timedelta
        self._envelhecer(criado_ha=h(hours=7, minutes=50), usado_ha=h(minutes=5))
        self.assertEqual(self._home(self.token.key).status_code, 200)

    def test_passou_de_8h_recusado_mesmo_em_uso(self):
        h = timezone.timedelta
        self._envelhecer(criado_ha=h(hours=8, minutes=1), usado_ha=h(minutes=1))
        self.assertEqual(self._home(self.token.key).status_code, 401)
        self.assertFalse(Token.objects.filter(pk=self.token.pk).exists())

    def test_30_min_parado_recusado(self):
        self._envelhecer(usado_ha=timezone.timedelta(minutes=31))
        self.assertEqual(self._home(self.token.key).status_code, 401)
        self.assertFalse(Token.objects.filter(pk=self.token.pk).exists())

    def test_uso_renova_o_tempo_parado(self):
        self._envelhecer(usado_ha=timezone.timedelta(minutes=29))
        self.assertEqual(self._home(self.token.key).status_code, 200)
        self.token.refresh_from_db()
        self.assertLess(timezone.now() - self.token.usado_em, timezone.timedelta(minutes=1))

    def test_login_com_token_vencido_gera_chave_nova(self):
        self._envelhecer(usado_ha=timezone.timedelta(minutes=31))
        nova = self._login().json()["token"]
        self.assertNotEqual(nova, self.token.key)
        self.assertEqual(self._home(nova).status_code, 200)
        self.assertEqual(self._home(self.token.key).status_code, 401)

    def test_poda_apaga_vencidos_por_tempo_total_e_por_tempo_parado(self):
        from .tasks import podar_tokens_vencidos
        h = timezone.timedelta
        bia = Token.objects.create(user=User.objects.create_user(username="bia", password="x"))
        ok = Token.objects.create(user=User.objects.create_user(username="caio", password="x"))
        self._envelhecer(criado_ha=h(hours=9))
        Token.objects.filter(pk=bia.pk).update(usado_em=timezone.now() - h(minutes=40))
        podar_tokens_vencidos()
        self.assertEqual(list(Token.objects.values_list("pk", flat=True)), [ok.pk])


@override_settings(SESSAO_MAX_HORAS=8, SESSION_COOKIE_AGE=3600)
class SessaoInternaTests(TestCase):
    """Painel interno: sai em 1 h parado (expiração do Django renovada a cada
    requisição) e em 8 h no máximo desde o login, mesmo em uso."""

    def setUp(self):
        User.objects.create_user(username="ana", password="senha-forte-123")
        self.client.post(reverse("login"), {"username": "ana", "password": "senha-forte-123"})

    def _painel(self):
        return self.client.get("/")

    def test_logado_acessa(self):
        self.assertEqual(self._painel().status_code, 200)

    def test_passou_de_8h_desloga(self):
        sessao = self.client.session
        sessao["login_em"] = (timezone.now() - timezone.timedelta(hours=8, minutes=1)).timestamp()
        sessao.save()
        resposta = self._painel()
        self.assertEqual(resposta.status_code, 302)
        self.assertIn(reverse("login"), resposta["Location"])
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sessao_sem_hora_de_login_desloga(self):
        sessao = self.client.session
        del sessao["login_em"]
        sessao.save()
        self.assertEqual(self._painel().status_code, 302)

    def test_configuracao_de_tempo_parado_e_fechar_navegador(self):
        from django.conf import settings
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)
        self.assertTrue(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)


@override_settings(PAISES_PERMITIDOS=["BR"])
class BloquearPaisMiddlewareTests(TestCase):
    """Acesso pelo túnel (Cloudflare informa o país em Cf-Ipcountry): só Brasil.
    Rede interna (nginx) e chamadas locais sem o cabeçalho não são afetadas."""

    IP_DO_TUNEL = "172.30.0.5"

    def _home(self, **extra):
        return self.client.get(reverse("api_home"), REMOTE_ADDR=self.IP_DO_TUNEL, **extra)

    def test_brasil_passa(self):
        self.assertEqual(self._home(HTTP_CF_IPCOUNTRY="BR").status_code, 401)  # chega na API (sem token)

    def test_outro_pais_bloqueado_com_registro(self):
        with self.assertLogs("apps.api.middleware", level="WARNING") as registro:
            resposta = self._home(HTTP_CF_IPCOUNTRY="US", HTTP_CF_CONNECTING_IP="203.0.113.9")
        self.assertEqual(resposta.status_code, 403)
        self.assertIn("pais=US ip=203.0.113.9", registro.output[0])

    def test_tor_e_desconhecido_bloqueados(self):
        self.assertEqual(self._home(HTTP_CF_IPCOUNTRY="T1").status_code, 403)
        self.assertEqual(self._home(HTTP_CF_IPCOUNTRY="XX").status_code, 403)

    def test_bloqueio_vale_para_o_login(self):
        resposta = self.client.post(reverse("api_login"), data="{}", content_type="application/json",
                                    REMOTE_ADDR=self.IP_DO_TUNEL, HTTP_CF_IPCOUNTRY="US")
        self.assertEqual(resposta.status_code, 403)

    def test_rede_interna_nao_e_afetada(self):
        from django.conf import settings
        ip_nginx = str(next(__import__("ipaddress").ip_network(settings.REDE_NGINX_CONFIAVEL).hosts()))
        resposta = self.client.get(reverse("api_home"), REMOTE_ADDR=ip_nginx, HTTP_CF_IPCOUNTRY="US")
        self.assertEqual(resposta.status_code, 401)

    def test_sem_cabecalho_nao_bloqueia(self):
        self.assertEqual(self._home().status_code, 401)

    @override_settings(PAISES_PERMITIDOS=[])
    def test_lista_vazia_desliga_o_bloqueio(self):
        self.assertEqual(self._home(HTTP_CF_IPCOUNTRY="US").status_code, 401)


class HomeAPIViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="ana", password="senha-forte-123")
        self.token = Token.objects.create(user=self.user)
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        EstadoMedidor.objects.create(medidor=self.medidor, estado="ok", atualizado_em=timezone.now())

    def test_lista_o_medidor_cadastrado(self):
        resposta = self.client.get(reverse("api_home"), HTTP_AUTHORIZATION=f"Bearer {self.token.key}")
        corpo = resposta.json()
        self.assertEqual(corpo["total_medidores"], 1)
        self.assertEqual(corpo["estado_frota"], "ok")
        self.assertEqual(corpo["medidores"][0]["medidor_id"], "qgbt-geral")


class StatusAPIViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="ana", password="senha-forte-123")
        self.token = Token.objects.create(user=self.user)
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        Leitura.objects.create(medidor=self.medidor, timestamp_leitura=timezone.now(), tensao_trifasica=220.5)

    def test_devolve_leitura_serializada(self):
        resposta = self.client.get(
            reverse("api_status", args=["qgbt-geral"]), HTTP_AUTHORIZATION=f"Bearer {self.token.key}"
        )
        corpo = resposta.json()
        self.assertEqual(corpo["medidor"]["medidor_id"], "qgbt-geral")
        self.assertEqual(corpo["leitura"]["tensao_trifasica"], 220.5)
        # sparklines/tendências já vêm prontos de dados_status() -- confere
        # que o "spread" na view não perdeu nenhum.
        self.assertIn("tensao_sparkline", corpo)

    def test_medidor_inexistente_404(self):
        resposta = self.client.get(
            reverse("api_status", args=["nao-existe"]), HTTP_AUTHORIZATION=f"Bearer {self.token.key}"
        )
        self.assertEqual(resposta.status_code, 404)


class SerieTemporalAPIViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="ana", password="senha-forte-123")
        self.token = Token.objects.create(user=self.user)
        self.medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )

    def test_campo_invalido_400(self):
        resposta = self.client.get(
            reverse("api_serie", args=["qgbt-geral"]) + "?campo=senha&periodo=1h",
            HTTP_AUTHORIZATION=f"Bearer {self.token.key}",
        )
        self.assertEqual(resposta.status_code, 400)

    def test_campo_valido_200(self):
        resposta = self.client.get(
            reverse("api_serie", args=["qgbt-geral"]) + "?campo=tensao_trifasica&periodo=1h",
            HTTP_AUTHORIZATION=f"Bearer {self.token.key}",
        )
        self.assertEqual(resposta.status_code, 200)


@override_settings(REDE_NGINX_CONFIAVEL="172.19.0.0/16")
class BloquearRotasInternasMiddlewareTests(TestCase):
    """/admin, /medidores, /webhook nunca podem vazar pelo túnel público
    (ver apps.api.middleware -- allowlist por REMOTE_ADDR/rede Docker do
    nginx, não por Host -- Host é forjável pelo próprio cliente, mesmo
    passando pelo túnel; ver histórico de 2 achados reais no docstring
    do middleware). Fixa REDE_NGINX_CONFIAVEL pro valor real de produção
    -- o default (127.0.0.0/8) é só pra dev local sem Docker."""

    IP_FORA_DA_REDE = "198.51.100.7"  # simula o túnel público (qualquer IP fora de 172.19.0.0/16)
    IP_DA_REDE_NGINX = "172.19.0.5"  # simula o nginx compartilhado

    def test_admin_bloqueado_fora_da_rede_do_nginx(self):
        resposta = self.client.get("/admin/", REMOTE_ADDR=self.IP_FORA_DA_REDE)
        self.assertEqual(resposta.status_code, 404)

    def test_medidores_bloqueado_fora_da_rede_do_nginx(self):
        resposta = self.client.get("/medidores/", REMOTE_ADDR=self.IP_FORA_DA_REDE)
        self.assertEqual(resposta.status_code, 404)

    def test_webhook_bloqueado_fora_da_rede_do_nginx(self):
        resposta = self.client.get("/webhook/", REMOTE_ADDR=self.IP_FORA_DA_REDE)
        self.assertEqual(resposta.status_code, 404)

    def test_host_forjado_nao_contorna_o_bloqueio(self):
        # achado real #1: mandar um Host diferente bastava pra passar como
        # "interno" antes -- confirma que isso não funciona mais (decide
        # por REMOTE_ADDR, Host não tem nenhum peso nessa decisão agora).
        resposta = self.client.get("/admin/", REMOTE_ADDR=self.IP_FORA_DA_REDE, HTTP_HOST="monitoramento.exemplo")
        self.assertEqual(resposta.status_code, 404)

    def test_admin_continua_acessivel_na_rede_do_nginx(self):
        resposta = self.client.get("/admin/", REMOTE_ADDR=self.IP_DA_REDE_NGINX)
        # 302 (redirect pro login do admin) -- não 404 -- confirma que a
        # rota existe e não foi bloqueada por esse IP.
        self.assertEqual(resposta.status_code, 302)

    def test_api_continua_acessivel_fora_da_rede_do_nginx(self):
        resposta = self.client.get("/api/v1/home/", REMOTE_ADDR=self.IP_FORA_DA_REDE)
        # 401 (sem token) -- não 404 -- confirma que só as rotas internas
        # são bloqueadas, a API pública continua passando normal (esse é
        # o caminho normal do túnel público).
        self.assertEqual(resposta.status_code, 401)


class LimitarTentativasLoginMiddlewareTests(TestCase):
    """5 tentativas de POST /api/v1/login/ por IP a cada 15 min (ver
    apps.api.middleware) -- usa cache (LocMemCache em teste, ver
    core.settings.testing) pra contar."""

    IP_DO_TUNEL = "172.30.0.5"    # fora da rede do nginx
    IP_DO_NGINX = "172.19.0.16"   # dentro de REDE_NGINX_CONFIAVEL

    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def _tentar(self, ip="203.0.113.10", remoto=IP_DO_TUNEL, **cabecalhos):
        cabecalhos.setdefault("HTTP_CF_CONNECTING_IP", ip)
        return self.client.post(
            reverse("api_login"),
            data=json.dumps({"username": "ninguem", "password": "errada"}),
            content_type="application/json",
            REMOTE_ADDR=remoto,
            **cabecalhos,
        )

    @override_settings(REDE_NGINX_CONFIAVEL="172.19.0.0/16")
    def test_cf_connecting_ip_forjado_pela_rede_interna_e_ignorado(self):
        # bug real: trocar o cabeçalho a cada tentativa escapava do limite
        for i in range(5):
            self._tentar(ip=f"198.51.100.{i}", remoto=self.IP_DO_NGINX, HTTP_X_REAL_IP="10.0.4.50")
        resposta = self._tentar(ip="198.51.100.99", remoto=self.IP_DO_NGINX, HTTP_X_REAL_IP="10.0.4.50")
        self.assertEqual(resposta.status_code, 429)

    @override_settings(REDE_NGINX_CONFIAVEL="172.19.0.0/16")
    def test_via_nginx_conta_pelo_x_real_ip(self):
        for _ in range(5):
            self._tentar(remoto=self.IP_DO_NGINX, HTTP_X_REAL_IP="10.0.4.50")
        # outro usuário da rede interna (outro X-Real-IP) não foi afetado
        resposta = self._tentar(remoto=self.IP_DO_NGINX, HTTP_X_REAL_IP="10.0.4.51")
        self.assertEqual(resposta.status_code, 401)

    def test_permite_ate_o_limite(self):
        for _ in range(5):
            resposta = self._tentar()
            self.assertEqual(resposta.status_code, 401)  # credenciais erradas, não 429

    def test_bloqueia_a_partir_da_sexta_tentativa(self):
        for _ in range(5):
            self._tentar()
        resposta = self._tentar()
        self.assertEqual(resposta.status_code, 429)

    def test_ips_diferentes_contam_separado(self):
        for _ in range(5):
            self._tentar(ip="203.0.113.10")
        # outro IP não foi afetado pelas tentativas do primeiro
        resposta = self._tentar(ip="203.0.113.20")
        self.assertEqual(resposta.status_code, 401)


@override_settings(REDE_TUNEL="10.0.201.0/28")
class SomenteApiPeloTunelTests(TestCase):
    """Pelo túnel público só existe a API (/api/v1/). Tela de login interna,
    páginas do painel e qualquer outra rota respondem 404 -- não há o que
    atacar sem captcha. Healthcheck, vigia e nginx não passam pelo túnel."""

    IP_DO_TUNEL = "10.0.201.3"

    def _get(self, rota, ip):
        return self.client.get(rota, REMOTE_ADDR=ip)

    def test_paginas_internas_somem_pelo_tunel(self):
        for rota in ("/login/", "/", "/dashboard/", "/logout/", "/static/x.css", "/qualquer/"):
            self.assertEqual(self._get(rota, self.IP_DO_TUNEL).status_code, 404, rota)

    def test_api_continua_pelo_tunel(self):
        self.assertEqual(self._get(reverse("api_home"), self.IP_DO_TUNEL).status_code, 401)

    def test_post_no_login_interno_pelo_tunel_some(self):
        resposta = self.client.post("/login/", {"username": "a", "password": "b"}, REMOTE_ADDR=self.IP_DO_TUNEL)
        self.assertEqual(resposta.status_code, 404)

    def test_fora_do_tunel_login_interno_existe(self):
        self.assertEqual(self._get("/login/", "127.0.0.1").status_code, 200)  # healthcheck do container


class LimiteDeTentativasAtomicoTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def test_admin_login_tambem_conta(self):
        # IP da rede do nginx vindo da própria configuração: no container o
        # compose define REDE_NGINX_CONFIAVEL, no .venv vale o padrão (loopback);
        # fixar 127.0.0.1 dava 404 do BloquearRotasInternasMiddleware no container.
        from django.conf import settings
        ip = str(next(ipaddress.ip_network(settings.REDE_NGINX_CONFIAVEL).hosts()))
        for _ in range(5):
            self.client.post("/admin/login/", {"username": "x", "password": "y"}, REMOTE_ADDR=ip)
        resposta = self.client.post("/admin/login/", {"username": "x", "password": "y"}, REMOTE_ADDR=ip)
        self.assertEqual(resposta.status_code, 429)

    def test_contagem_usa_incremento_atomico(self):
        """Ler-e-gravar deixava N tentativas simultâneas passarem juntas."""
        from unittest.mock import patch
        from django.core.cache import cache
        with patch.object(cache, "incr", wraps=cache.incr) as incr, patch.object(cache, "set", wraps=cache.set) as set_:
            self.client.post(reverse("api_login"), data="{}", content_type="application/json", REMOTE_ADDR="127.0.0.1")
            self.client.post(reverse("api_login"), data="{}", content_type="application/json", REMOTE_ADDR="127.0.0.1")
        self.assertEqual(incr.call_count, 2)
        self.assertEqual(set_.call_count, 0)
