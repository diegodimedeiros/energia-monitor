# Monitor Energia

Coleta (Modbus TCP), diagnóstico (PRODIST/REN 414) e dashboard de
qualidade de energia de medidores elétricos. Django + Celery + Postgres,
com dashboard interno completo e um dashboard público read-only
(Cloudflare Pages) pra acesso remoto.

## Rodando localmente

```bash
docker compose up -d          # postgres, redis, web, worker, beat
docker compose logs -f web    # acompanhar
```

App em `http://localhost:8010`. Copie `.env.example` para `.env` e preencha os valores antes de subir.

## Testes

```bash
DJANGO_SETTINGS_MODULE=core.settings.testing .venv/bin/python manage.py test
```
