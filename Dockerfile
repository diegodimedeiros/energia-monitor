# syntax=docker/dockerfile:1

# build stage -- só instala dependências, fica de fora da imagem final
# (nenhuma delas precisa compilar nada: psycopg[binary] já traz libpq
# embutido, o resto é Python puro/wheel pronta -- por isso um único
# `pip install` chega, sem gcc/libpq-dev).
FROM python:3.12-slim AS builder
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# runtime -- só o necessário pra rodar, usuário não-root (padrão do projeto). migrate/collectstatic rodam no
# `command:` do docker-compose (precisam de SECRET_KEY/DATABASE_URL reais,
# que só existem em runtime via env_file, não em build time).
FROM python:3.12-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/install/lib/python3.12/site-packages \
    PATH=/install/bin:$PATH

# procps só pelo `ps` -- python:3.12-slim não traz (é Debian minimalista);
# necessário pro healthcheck do worker/beat no docker-compose.yml (checa
# se o processo celery está de pé, mesmo padrão do projeto legado).
RUN apt-get update && apt-get install -y --no-install-recommends procps \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /install /install
COPY . .

RUN addgroup --system app \
    && adduser --system --ingroup app --home /app app \
    && mkdir -p /app/staticfiles /app/media \
    && chown -R app:app /app

USER app
EXPOSE 8000

# o docker-compose.yml sobrescreve este CMD (migrate + collectstatic + gunicorn)
CMD ["gunicorn", "core.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
