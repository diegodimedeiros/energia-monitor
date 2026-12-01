"""API pública (/api/v1/) -- consumida cross-origin pelo dashboard
hospedado no Cloudflare Pages (Home + status por medidor, só leitura;
CRUD/admin continuam só no Django local, ver apps.api.auth). Views finas:
toda consulta/agregação vem de apps.monitoramento.selectors, a mesma
fonte usada pelas views HTML (StatusView/HomeView, core/urls.py) -- aqui
só serializa o resultado pra JSON."""

import json
import logging
from datetime import datetime

import requests
from django.conf import settings
from django.contrib.auth import authenticate
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from apps.medidores.models import Medidor
from apps.monitoramento import export_service
from apps.monitoramento.alvo import MAX_CONDICOES, AlvoInvalido, MAX_LINHAS_TELA, OPERADORES
from apps.monitoramento.selectors import CAMPOS_SERIE_TEMPORAL, dados_home, dados_serie_temporal, dados_status

from .auth import TokenRequiredMixin
from .limite import contar_chamadas
from .models import Token


def _serializar_model(instancia, excluir=("id", "medidor_id")):
    """dict genérico dos campos de 1 model instance (Leitura/LeituraEnergia
    têm ~30 campos cada -- listar um por um manualmente seria a mesma
    informação 2x desatualizável). Usa `attname` (não `name`) pra FK virar
    o valor cru (ex: "medidor_id") sem seguir a relação/disparar query."""
    saida = {}
    for campo in instancia._meta.fields:
        nome = campo.attname
        if nome in excluir:
            continue
        valor = getattr(instancia, nome)
        if isinstance(valor, datetime):
            valor = valor.isoformat()
        saida[nome] = valor
    return saida


def _serializar_evento(evento):
    return {
        "id": evento.id,
        "codigo": evento.codigo,
        "severidade": evento.severidade,
        "mensagem": evento.mensagem,
        "ativo": evento.ativo,
        "timestamp_inicio": evento.timestamp_inicio.isoformat(),
        "timestamp_fim": evento.timestamp_fim.isoformat() if evento.timestamp_fim else None,
    }


def _serializar_medidor(medidor):
    return {"medidor_id": medidor.medidor_id, "nome_local": medidor.nome_local, "tipo": medidor.get_tipo_display()}


logger = logging.getLogger(__name__)

TURNSTILE_SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def _captcha_valido(token, ip):
    """Confere o token do Turnstile na Cloudflare. Falha fechado: sem resposta
    da Cloudflare, o login é recusado (não deixa passar sem verificação)."""
    if not token:
        return False
    try:
        resposta = requests.post(
            TURNSTILE_SITEVERIFY,
            data={"secret": settings.TURNSTILE_SECRET_KEY, "response": token, "remoteip": ip},
            timeout=5,
        )
        return resposta.json().get("success") is True
    except (requests.RequestException, ValueError):
        logger.warning("Turnstile indisponível -- login recusado", exc_info=True)
        return False


@method_decorator(csrf_exempt, name="dispatch")
class LoginAPIView(View):
    """POST {"username", "password", "turnstile"} -> {"token": "..."}.
    csrf_exempt: esse endpoint não estabelece sessão/cookie -- só devolve
    um token pro cliente guardar e mandar em `Authorization` nas próximas
    chamadas -- o cenário que CSRF protege (ação usando cookie de sessão
    alheio sem o dono perceber) não existe aqui.
    Força bruta: limite por IP no middleware (LimitarTentativasLoginMiddleware)
    + captcha Turnstile, checado ANTES da senha (bot sem captcha nem chega a
    testar credencial)."""

    def post(self, request):
        try:
            dados = json.loads(request.body or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"erro": "corpo inválido"}, status=400)
        if not isinstance(dados, dict):  # JSON válido mas não objeto (número, lista...)
            return JsonResponse({"erro": "corpo inválido"}, status=400)
        if settings.TURNSTILE_SECRET_KEY:
            ip = request.META.get("HTTP_CF_CONNECTING_IP") or request.META.get("REMOTE_ADDR")
            if not _captcha_valido(dados.get("turnstile"), ip):
                return JsonResponse({"erro": "verificação de segurança falhou, tente de novo"}, status=400)
        usuario = authenticate(request, username=dados.get("username"), password=dados.get("password"))
        if usuario is None:
            return JsonResponse({"erro": "credenciais inválidas"}, status=401)
        Token.vencidos().filter(user=usuario).delete()
        token, _ = Token.objects.get_or_create(user=usuario)
        return JsonResponse({"token": token.key})


class HomeAPIView(TokenRequiredMixin, View):
    """Espelho em JSON de HomeView (painel/home.html) -- visão geral da frota."""

    def get(self, request):
        dados = dados_home()
        return JsonResponse({
            "total_medidores": dados["total_medidores"],
            "contagem_estado": dados["contagem_estado"],
            "estado_frota": dados["estado_frota"],
            "potencia_total_kw": dados["potencia_total_kw"],
            "consumo_sparkline": dados["consumo_sparkline"],
            "criticos_ativos": dados["criticos_ativos"],
            "medidores": [
                {
                    **_serializar_medidor(linha["medidor"]),
                    "estado": linha["estado"].estado if linha["estado"] else None,
                    "atualizado_em": linha["estado"].atualizado_em.isoformat() if linha["estado"] else None,
                    "potencia_w": linha["leitura"].potencia_ativa_trifasica if linha["leitura"] else None,
                    "alertas_ativos": linha["alertas_ativos"],
                }
                for linha in dados["linhas_medidores"]
            ],
            "eventos_ativos": [
                {**_serializar_evento(e), "medidor_id": e.medidor_id, "medidor_nome": e.medidor.nome_local}
                for e in dados["eventos_ativos"]
            ],
        })


class StatusAPIView(TokenRequiredMixin, View):
    """Espelho em JSON de StatusView (painel/status.html) -- dashboard
    completo de 1 medidor. `campos_serie_temporal`/sparklines/tendências/
    alertas já vêm prontos pra JSON de dados_status(); só medidor/leitura/
    energia/estado/eventos (model instances) precisam de serialização."""

    def get(self, request, medidor_id):
        medidor = get_object_or_404(Medidor, medidor_id=medidor_id, ativo=True)
        dados = dados_status(medidor)
        pronto_pra_json = {
            k: v for k, v in dados.items()
            if k not in {"leitura", "energia", "estado_medidor", "eventos", "resultado"}
        }
        return JsonResponse({
            "medidor": _serializar_medidor(medidor),
            "leitura": _serializar_model(dados["leitura"]) if dados["leitura"] else None,
            "energia": _serializar_model(dados["energia"]) if dados["energia"] else None,
            "estado_medidor": {
                "estado": dados["estado_medidor"].estado,
                "atualizado_em": dados["estado_medidor"].atualizado_em.isoformat(),
            } if dados["estado_medidor"] else None,
            "eventos": [_serializar_evento(e) for e in dados["eventos"]],
            **pronto_pra_json,
        })


class SerieTemporalAPIView(TokenRequiredMixin, View):
    """Espelho em JSON de SerieTemporalDataView (mesma validação de
    campo/período, mesmo seletor -- dados_serie_temporal)."""

    def get(self, request, medidor_id):
        medidor = get_object_or_404(Medidor, medidor_id=medidor_id, ativo=True)
        dados = dados_serie_temporal(medidor, request.GET.get("campo"), request.GET.get("periodo", "1h"))
        if dados is None:
            return JsonResponse({"erro": "campo ou período inválido"}, status=400)
        return JsonResponse(dados)


EXPORT_LIMITE_POR_MINUTO = 12
TRAVA_SEGUNDOS = 120


class _ConsultaPesadaView(TokenRequiredMixin, View):
    """Export/Alvo geram PDF/planilha (consulta pesada) e a API é pública
    pelo túnel, com só 3 workers síncronos do Gunicorn compartilhados com o
    painel interno. Dois freios por usuário, no Redis (compartilhado entre
    os workers): 12 chamadas por minuto e 1 consulta por vez (sem isso um
    usuário ocupa todos os workers). Subclasses implementam `consulta`."""

    def get(self, request):
        if contar_chamadas(f"export-api:{request.user.pk}", 60) > EXPORT_LIMITE_POR_MINUTO:
            return JsonResponse({"erro": "Muitas exportações seguidas. Aguarde um minuto e tente de novo."}, status=429)
        trava = f"export-api-ativa:{request.user.pk}"
        if not cache.add(trava, 1, timeout=TRAVA_SEGUNDOS):  # vence sozinha se o worker morrer
            return JsonResponse({"erro": "Você já tem uma exportação em andamento. Aguarde terminar."}, status=429)
        try:
            return self.consulta(request)
        except AlvoInvalido as erro:
            return JsonResponse({"erro": str(erro)}, status=400)
        finally:
            cache.delete(trava)


class ExportOpcoesAPIView(TokenRequiredMixin, View):
    """Listas e limites que as telas Export/Alvo do front público precisam
    (mesma fonte da tela interna: catálogo de campos, escalas, operadores)."""

    def get(self, request):
        return JsonResponse({
            "medidores": [_serializar_medidor(m) for m in Medidor.objects.filter(ativo=True).order_by("nome_local")],
            "campos": [
                {"campo": c, "label": info[0], "unidade": info[2], "grupo": info[1]}
                for c, info in CAMPOS_SERIE_TEMPORAL.items()
            ],
            "campos_padrao": list(export_service.EXPORT_CAMPOS_PADRAO),
            "escalas": [{"valor": m, "rotulo": r} for m, r in export_service.EXPORT_ESCALAS.items()],
            "operadores": list(OPERADORES),
            "max_dias_export": export_service.EXPORT_MAX_DIAS,
            "max_dias_alvo": export_service.ALVO_MAX_DIAS,
            "max_condicoes": MAX_CONDICOES,
            "max_linhas_tela": MAX_LINHAS_TELA,
        })


class ExportAPIView(_ConsultaPesadaView):
    """Aba "Exportar dados": devolve o arquivo (PDF, XLSX ou zip de CSV) ou
    400 {"erro": ...}. Mesmos parâmetros da tela interna."""

    def consulta(self, request):
        return export_service.resposta_http(export_service.export_dados(request.GET))


class AlvoAPIView(_ConsultaPesadaView):
    """Aba "Alvo": `acao=buscar` devolve o resultado em JSON; `acao=exportar`
    devolve o arquivo. Mesmos parâmetros da tela interna."""

    def consulta(self, request):
        saida = export_service.alvo(request.GET)
        if request.GET.get("acao", "buscar") == "buscar":
            return JsonResponse(saida)
        return export_service.resposta_http(saida)
