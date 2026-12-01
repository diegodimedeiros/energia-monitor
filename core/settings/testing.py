from .base import *  # noqa: F401,F403

DEBUG = False
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']

CELERY_TASK_ALWAYS_EAGER = True

# suíte não deve depender de Redis rodando pra passar -- só a lógica de
# contagem do rate limit importa aqui, LocMemCache resolve sem infra externa.
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}

# captcha desligado por padrão (o .env real tem a chave); os testes do
# Turnstile ligam com override_settings e simulam a Cloudflare.
TURNSTILE_SECRET_KEY = ''
