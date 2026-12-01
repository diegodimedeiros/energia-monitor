import ipaddress
import logging

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponse, HttpResponseNotFound, JsonResponse
from django.utils import timezone

from .limite import contar_chamadas

logger = logging.getLogger(__name__)


class BloquearRotasInternasMiddleware:
    """Admin, cadastro de medidor e webhook são pra uso interno (rede local/
    nginx compartilhado) -- nunca deveriam ser alcançáveis pelo Cloudflare
    Tunnel, que hoje aponta direto pro container (sem passar pela allowlist
    de IP do nginx compartilhado). 404 em vez de 403 -- não entrega nem a
    existência da rota pra bot fazendo scan.

    ACHADO DE SEGURANÇA #1 (revisão automática, corrigido antes de subir):
    a 1ª versão decidia pelo header Host (`.trycloudflare.com`) -- só que
    o próprio cliente escolhe o que manda nesse header, inclusive passando
    PELO túnel público (`curl .../admin/ -H "Host: monitoramento.exemplo"`
    bastava pra contornar).

    ACHADO #2 (testado ao vivo depois do fix #1, também corrigido antes de
    subir): trocar pra "REMOTE_ADDR é loopback (127.0.0.1) = bloqueia"
    partiu de uma suposição errada -- Docker faz NAT no tráfego que entra
    pela porta publicada (127.0.0.1:8010 no host), e o container VÊ esse
    tráfego chegando com o IP do *gateway* da rede default dele (ex:
    10.0.0.1), não 127.0.0.1. Testado e confirmado: bloqueio não pegava
    nada, /admin/ continuava 302 vindo do túnel.

    Fix de verdade: allowlist (nega por padrão, libera só o que reconheço)
    em vez de blocklist. nginx compartilhado conecta pela rede Docker
    dedicada energia-proxy (REDE_NGINX_CONFIAVEL, 10.0.200.0/28) -- a única
    rede onde container nosso e o nginx coexistem. REMOTE_ADDR dentro
    dessa faixa = nginx = libera; qualquer outro IP (o túnel via porta
    publicada, ou qualquer coisa que eu não previ) = bloqueia por padrão."""

    ROTAS_INTERNAS = ("/admin/", "/medidores/", "/webhook/")

    def __init__(self, get_response):
        self.get_response = get_response
        self.rede_confiavel = ipaddress.ip_network(settings.REDE_NGINX_CONFIAVEL)

    def __call__(self, request):
        if request.path.startswith(self.ROTAS_INTERNAS) and not self._veio_da_rede_confiavel(request):
            return HttpResponseNotFound()
        return self.get_response(request)

    def _veio_da_rede_confiavel(self, request):
        try:
            ip = ipaddress.ip_address(request.META.get("REMOTE_ADDR", ""))
        except ValueError:
            return False
        return ip in self.rede_confiavel


def _ip_cliente(request):
    """IP real do cliente, conforme o proxy por onde a requisição chegou --
    REMOTE_ADDR sozinho é o IP do proxy (todo mundo cairia no mesmo balde do
    limite de login). Só confia no cabeçalho que AQUELE proxy sobrescreve:

    - via nginx compartilhado (REDE_NGINX_CONFIAVEL): X-Real-IP, que o
      nginx.conf define com $remote_addr.
    - via túnel Cloudflare: Cf-Connecting-Ip, que a Cloudflare sobrescreve.

    Bug real corrigido (2026-10-13): antes Cf-Connecting-Ip valia de qualquer
    origem -- pela rede interna dava pra forjar um IP novo a cada tentativa e
    o limite nunca disparava (testado: 8 tentativas sem 429). X-Forwarded-For
    não é usado: o primeiro valor vem do cliente."""
    remoto = request.META.get("REMOTE_ADDR", "")
    try:
        via_nginx = ipaddress.ip_address(remoto) in ipaddress.ip_network(settings.REDE_NGINX_CONFIAVEL)
    except ValueError:
        via_nginx = False
    cabecalho = "HTTP_X_REAL_IP" if via_nginx else "HTTP_CF_CONNECTING_IP"
    return request.META.get(cabecalho) or remoto or "desconhecido"


class LimitarTentativasLoginMiddleware:
    """5 tentativas de POST de login por IP a cada 15 min -- sem isso, um
    bot pode tentar senha infinitamente contra /login/ ou /api/v1/login/,
    ambos alcançáveis pelo túnel público. Cache Redis (settings.CACHES)
    pra contar de forma compartilhada entre os 3 workers do Gunicorn --
    cache em memória local contaria cada worker separado, na prática sem
    limite nenhum."""

    ROTAS_LOGIN = ("/login/", "/api/v1/login/", "/admin/login/")
    LIMITE = 5
    JANELA_SEGUNDOS = 15 * 60

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "POST" and request.path in self.ROTAS_LOGIN:
            chave = f"tentativas-login:{_ip_cliente(request)}"
            tentativas = contar_chamadas(chave, self.JANELA_SEGUNDOS)
            if tentativas > self.LIMITE:
                logger.warning("login bloqueado (excesso de tentativas): ip=%s rota=%s",
                               _ip_cliente(request), request.path)
                return HttpResponse(
                    "Muitas tentativas de login. Tente novamente em alguns minutos.",
                    status=429, content_type="text/plain; charset=utf-8",
                )
        return self.get_response(request)


class CorsApiMiddleware:
    """CORS só pra /api/ -- o resto do site (dashboard local, admin) nunca
    é chamado cross-origin, não precisa disso. Origem única (o frontend
    publicado no Cloudflare Pages) via settings.API_CORS_ORIGEM; sem
    Access-Control-Allow-Credentials porque a API usa Bearer token (ver
    apps.api.auth), não cookie -- não tem cookie cruzando origem pra
    autorizar, então o caso "credentials" do CORS nem se aplica aqui."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith("/api/"):
            return self.get_response(request)

        # preflight: navegador manda OPTIONS antes do GET/POST de verdade
        # quando a chamada é cross-origin com header custom (Authorization)
        # -- responde direto, sem passar pela view (não tem corpo/auth
        # relevante num preflight).
        response = HttpResponse() if request.method == "OPTIONS" else self.get_response(request)

        response["Access-Control-Allow-Origin"] = settings.API_CORS_ORIGEM
        response["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        # o front lê o nome do arquivo baixado (export) por este cabeçalho
        response["Access-Control-Expose-Headers"] = "Content-Disposition"
        return response


def _veio_do_nginx(request):
    try:
        return ipaddress.ip_address(request.META.get("REMOTE_ADDR", "")) in ipaddress.ip_network(settings.REDE_NGINX_CONFIAVEL)
    except ValueError:
        return False


class BloquearPaisMiddleware:
    """Acesso pelo túnel público só a partir de PAISES_PERMITIDOS (hoje: BR).
    O país vem da própria Cloudflare em Cf-Ipcountry, que ela sobrescreve --
    o cliente não consegue forjar (testado ao vivo). Tor (T1) e origem
    desconhecida (XX) ficam fora por não estarem na lista.
    Não se aplica à rede interna (nginx) nem a chamadas locais sem o cabeçalho
    (healthcheck, vigia) -- a porta do container só escuta em 127.0.0.1."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        pais = request.META.get("HTTP_CF_IPCOUNTRY")
        permitidos = settings.PAISES_PERMITIDOS
        if pais and permitidos and pais.upper() not in permitidos and not _veio_do_nginx(request):
            logger.warning("acesso bloqueado por país: pais=%s ip=%s rota=%s", pais, _ip_cliente(request), request.path)
            return JsonResponse({"erro": "acesso não permitido a partir desta localização"}, status=403)
        return self.get_response(request)


class ExpirarSessaoMiddleware:
    """Painel interno: desloga SESSAO_MAX_HORAS depois do login, mesmo em uso.
    (O tempo parado é a própria expiração do Django: SESSION_COOKIE_AGE
    renovada a cada requisição por SESSION_SAVE_EVERY_REQUEST.) Sessão sem
    a hora do login (anterior a esta regra) também sai."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            login_em = request.session.get("login_em")
            limite = (timezone.now() - timezone.timedelta(hours=settings.SESSAO_MAX_HORAS)).timestamp()
            if login_em is None or login_em < limite:
                logout(request)
                return redirect_to_login(request.get_full_path())
        return self.get_response(request)


class SomenteApiPeloTunelMiddleware:
    """Pelo túnel público só existe a API (/api/v1/): tela de login interna
    (sem captcha), páginas do painel, estáticos e o resto respondem 404.
    "Veio do túnel" = REMOTE_ADDR na rede `edge` do compose (faixa fixa em
    REDE_TUNEL), que só o container do túnel e o web compartilham -- não
    depende de cabeçalho. Healthcheck, vigia (porta local) e nginx não passam
    por ela. Antes do Whitenoise para cobrir /static/ também."""

    PREFIXO_PERMITIDO = "/api/v1/"

    def __init__(self, get_response):
        self.get_response = get_response
        self.rede_tunel = ipaddress.ip_network(settings.REDE_TUNEL)

    def __call__(self, request):
        if not request.path.startswith(self.PREFIXO_PERMITIDO):
            try:
                pelo_tunel = ipaddress.ip_address(request.META.get("REMOTE_ADDR", "")) in self.rede_tunel
            except ValueError:
                pelo_tunel = False
            if pelo_tunel:
                return HttpResponseNotFound()
        return self.get_response(request)
