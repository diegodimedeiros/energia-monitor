from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403

DEBUG = False

# login exposto pelo túnel público: sem a chave o captcha ficaria desligado em
# silêncio -- melhor não subir.
if not TURNSTILE_SECRET_KEY:  # noqa: F405
    raise ImproperlyConfigured("TURNSTILE_SECRET_KEY ausente no .env (captcha do login público)")
# ALLOWED_HOSTS vem de env var (ALLOWED_HOSTS=host1,host2 no .env) -- nunca "*".

# Acesso interno só por HTTPS (nginx redireciona a porta 80) e público pelo
# túnel Cloudflare (HTTPS): cookies de sessão/CSRF nunca trafegam em claro.
# SECURE_SSL_REDIRECT/HSTS ficam no nginx -- aqui quebrariam o healthcheck,
# que chama o gunicorn em HTTP dentro do container.
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
