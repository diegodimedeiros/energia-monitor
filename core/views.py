"""Views do painel interno (HTML). A API pública fica em apps.api.views."""
import ipaddress
import logging
import socket
from urllib.parse import urlparse

import requests
from django.contrib import admin, messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import include, path, reverse
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from apps.medidores.forms import MedidorForm
from apps.medidores.models import Medidor
from apps.monitoramento.alvo import MAX_CONDICOES, MAX_LINHAS_TELA, OPERADORES, AlvoInvalido
from apps.monitoramento.export_service import (
    EXPORT_CAMPOS_PADRAO,
    EXPORT_ESCALAS,
    EXPORT_MAX_DIAS,
    alvo,
    export_dados,
    resposta_http,
)
from apps.monitoramento.selectors import (
    CAMPOS_SERIE_TEMPORAL,
    dados_home,
    dados_serie_temporal,
    dados_status,
)

logger = logging.getLogger(__name__)


# Destinos aceitos no "testar webhook": serviços de webhook conhecidos.
WEBHOOK_DOMINIOS = (
    ".environment.api.powerplatform.com",  # Power Automate
    ".logic.azure.com",                     # Logic Apps
    ".webhook.office.com",                  # Teams (Workflows/Incoming Webhook)
    "outlook.office.com",                   # Teams (conector antigo)
)


def _url_webhook_permitida(url: str) -> bool:
    """Evita SSRF no "testar webhook": um usuário logado não pode usar o
    servidor para sondar a rede interna. Exige https, porta 443, sem
    usuário/senha na URL, domínio de WEBHOOK_DOMINIOS e todos os IPs
    resolvidos públicos. A lista de domínios fecha o DNS rebinding (domínio
    do atacante que responde IP público na validação e interno no envio)."""
    try:
        partes = urlparse(url)
        porta = partes.port
    except ValueError:
        return False
    host = (partes.hostname or "").lower()
    if partes.scheme != "https" or porta not in (None, 443) or partes.username or partes.password:
        return False
    if not any(host.endswith(d) if d.startswith(".") else host == d for d in WEBHOOK_DOMINIOS):
        return False
    try:
        enderecos = socket.getaddrinfo(host, 443)
    except socket.gaierror:
        return False
    for *_ignorado, sockaddr in enderecos:
        ip = ipaddress.ip_address(sockaddr[0])
        if not ip.is_global:
            return False
    return True


class HomeView(LoginRequiredMixin, TemplateView):
    """Visão geral da frota -- lista de medidores (launcher pro dashboard de
    cada um), consumo agregado e alertas ativos de todas as unidades. O
    dashboard de verdade (grandezas, diagnóstico) é por medidor, em
    StatusView; aqui é só o resumo de "o que precisa da minha atenção"."""

    template_name = "painel/home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(dados_home())
        return context


class SerieTemporalDataView(LoginRequiredMixin, View):
    """JSON pro gráfico "Série temporal" (status.html) -- 1 campo + 1
    período por chamada. Sessão/cookie (uso local, mesma origem); a
    versão pública por token é apps.api.views.SerieTemporalAPIView."""

    def get(self, request, medidor_id):
        medidor = get_object_or_404(Medidor, medidor_id=medidor_id)
        campo = request.GET.get("campo")
        periodo = request.GET.get("periodo", "1h")
        dados = dados_serie_temporal(medidor, campo, periodo)
        if dados is None:
            return JsonResponse({"erro": "campo ou período inválido"}, status=400)
        return JsonResponse(dados)


class StatusView(LoginRequiredMixin, TemplateView):
    template_name = "painel/status.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # com medidor_id na URL (dropdown "Dashboards" do menu, 1 item por
        # medidor ativo): mostra esse medidor. Sem medidor_id (link "/dashboard/"
        # cru, ex: link_dashboard do teste de webhook): cai no primeiro ativo.
        medidor_id = self.kwargs.get("medidor_id")
        if medidor_id:
            medidor = get_object_or_404(Medidor, medidor_id=medidor_id, ativo=True)
        else:
            medidor = Medidor.objects.filter(ativo=True).order_by("nome_local").first()
        context["medidor_nome"] = medidor.nome_local if medidor else "QGBT"
        context["medidor"] = medidor
        if medidor is None:
            return context

        context.update(dados_status(medidor))
        return context


class ExportView(LoginRequiredMixin, TemplateView):
    """Aba "Exportar dados": sem `inicio` na querystring mostra o formulário;
    com `inicio` valida e devolve o arquivo (erro volta pro formulário).
    Regras em apps.monitoramento.export_service (compartilhadas com a API)."""
    template_name = "painel/export.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        marcados = self.request.GET.getlist("campos") or EXPORT_CAMPOS_PADRAO
        for chave, tipo in (("campos_leitura", "leitura"), ("campos_energia", "energia")):
            context[chave] = [(c, i[0], c in marcados) for c, i in CAMPOS_SERIE_TEMPORAL.items() if i[1] == tipo]
        context["form"] = self.request.GET
        # sem querystring (1ª visita) a caixa vem marcada; depois respeita o que foi enviado
        context["notificacoes"] = "notificacoes" in self.request.GET or "inicio" not in self.request.GET
        context["max_dias"] = EXPORT_MAX_DIAS
        context["escalas"] = [(m, rotulo, str(m) == self.request.GET.get("escala", "0")) for m, rotulo in EXPORT_ESCALAS.items()]
        context["formato"] = self.request.GET.get("formato", "pdf")
        return context

    def get(self, request, *args, **kwargs):
        if "inicio" not in request.GET:
            return super().get(request, *args, **kwargs)
        try:
            return resposta_http(export_dados(request.GET))
        except AlvoInvalido as erro:
            messages.error(request, str(erro))
            return super().get(request, *args, **kwargs)


class AlvoView(LoginRequiredMixin, TemplateView):
    """Aba "Alvo": regra (até 3 condições com E) -> dias/leituras que
    bateram. `acao=buscar` mostra na tela; `acao=exportar` baixa o arquivo."""
    template_name = "painel/alvo.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        get = self.request.GET
        context["campos"] = [(c, i[0]) for c, i in CAMPOS_SERIE_TEMPORAL.items()]
        context["operadores"] = list(OPERADORES)
        context["linhas_condicao"] = [
            {"campo": get.get(f"campo{n}", "tensao_trifasica" if n == 0 else ""),
             "operador": get.get(f"op{n}", ">="), "valor": get.get(f"valor{n}", "")}
            for n in range(MAX_CONDICOES)
        ]
        context["form"] = get
        context["modo"] = get.get("modo", "dia")
        context["formato"] = get.get("formato", "pdf")
        context["max_linhas_tela"] = MAX_LINHAS_TELA
        context["resultado"] = getattr(self, "resultado", None)
        return context

    def get(self, request, *args, **kwargs):
        if "acao" not in request.GET:
            return super().get(request, *args, **kwargs)
        try:
            saida = alvo(request.GET)
        except AlvoInvalido as erro:
            messages.error(request, str(erro))
            return super().get(request, *args, **kwargs)
        if request.GET["acao"] == "buscar":
            self.resultado = saida
            return super().get(request, *args, **kwargs)
        return resposta_http(saida)


class SomenteStaffMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Cadastro de medidor grava IP/porta de gateway que o coletor passa a
    conectar: só staff, senão qualquer usuário logado aponta o servidor para
    um destino interno qualquer."""

    def test_func(self):
        return self.request.user.is_staff


class MedidorListaView(SomenteStaffMixin, TemplateView):
    """Lista os medidores cadastrados de verdade (Rodada 1), cada um com um
    botão Editar. Remover fica só no admin."""
    template_name = "painel/medidor_lista.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["medidores"] = Medidor.objects.all().order_by("nome_local")
        return context


class MedidorFormView(SomenteStaffMixin, TemplateView):
    """Base comum das telas de cadastro/edição de medidor -- persiste de
    verdade via MedidorForm (ModelForm). Remover fica só no Django admin
    (não replicado aqui)."""
    template_name = "painel/medidor_form.html"
    modo = None  # "adicionar" ou "editar", definido nas subclasses

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["modo"] = self.modo
        context.setdefault("medidor", self.get_medidor())
        return context

    def get_medidor(self):
        return None

    def post(self, request, *args, **kwargs):
        form = MedidorForm(request.POST, instance=self.get_medidor())
        if form.is_valid():
            form.save()
            acao = "cadastrado" if self.modo == "adicionar" else "atualizado"
            messages.success(request, f"Medidor {acao} com sucesso.")
            return redirect("medidor_lista")
        for erro in form.errors.values():
            messages.error(request, "; ".join(erro))
        # re-renderiza o form com os valores digitados (request.POST se
        # comporta como o dict que o template já espera em `medidor`).
        return self.render_to_response(self.get_context_data(medidor=request.POST))


class MedidorAdicionarView(MedidorFormView):
    modo = "adicionar"


class MedidorEditarView(MedidorFormView):
    modo = "editar"

    def get_medidor(self):
        return get_object_or_404(Medidor, pk=self.kwargs["pk"])


class WebhookAdicionarView(LoginRequiredMixin, TemplateView):
    """Tela do webhook. O webhook de alarme de verdade vem do .env
    (WEBHOOK_URL_POWER_AUTOMATE); aqui só funciona o botão "Testar conexão"
    (WebhookTestarView) -- o POST não persiste nada."""
    template_name = "painel/webhook_form.html"

    def post(self, request, *args, **kwargs):
        messages.info(request, "Cadastro de webhook entra quando a feature for implementada (etapa futura, ver spec).")
        return redirect("home")


class WebhookTestarView(LoginRequiredMixin, View):
    """Manda um payload de exemplo pra URL digitada no formulário e reporta
    se respondeu -- não depende de Configuracao existir, testa a URL que
    a pessoa está digitando na hora, antes mesmo de "salvar"."""

    def post(self, request, *args, **kwargs):
        url = request.POST.get("webhook_url", "").strip()
        if not url:
            return JsonResponse({"ok": False, "erro": "Informe uma URL antes de testar."})
        if not _url_webhook_permitida(url):
            return JsonResponse({
                "ok": False,
                "erro": "URL não permitida -- use o endereço https de um webhook do Power Automate, Logic Apps ou Teams.",
            })

        payload = {
            "medidor_id": "qgbt-geral",
            "nome_local": "QGBT Geral",
            "estado": "problema",
            "motivo": "teste_manual",
            "severidade": "critica",
            "criticas": ["teste_manual"],
            "precarias": [],
            "timestamp": timezone.now().isoformat(),
            # ponytail: aponta pro dashboard atual (único medidor); quando a
            # Rodada 1 tiver dashboard por medidor, troca por reverse com o id.
            "link_dashboard": request.build_absolute_uri(reverse("status")),
        }
        try:
            # allow_redirects=False: um redirect poderia levar de um host
            # público (já validado acima) pra um IP interno -- não seguimos
            # sem revalidar.
            resposta = requests.post(url, json=payload, timeout=5, allow_redirects=False)
            resposta.raise_for_status()
            return JsonResponse({"ok": True, "status_code": resposta.status_code})
        except requests.RequestException as exc:
            # sem traceback nem str(exc): a URL do webhook (com token na query)
            # vem na mensagem da exceção e não pode ir pro log.
            logger.warning(
                "falha ao testar webhook (usuario=%s, host=%s): %s",
                request.user, urlparse(url).hostname, type(exc).__name__,
            )
            return JsonResponse({"ok": False, "erro": "Não foi possível conectar -- verifique a URL e tente de novo."})
