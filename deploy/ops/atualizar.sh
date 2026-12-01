#!/bin/bash
# Atualização automática com rollback automático.
# Cron (host): 0 4 * * 0  .../deploy/ops/atualizar.sh >> ~/logs/energia-atualizar.log 2>&1
#
# O que atualiza (só o que não muda comportamento de propósito):
#   - bibliotecas Python: só versão de correção (Django 6.1.1 -> 6.1.x), onde
#     saem os patches de segurança. Versão nova de recurso (6.2) é manual;
#   - imagens base na mesma versão principal: python:3.12-slim, node:24-slim,
#     postgres:16-alpine, redis:7-alpine (patches de segurança do SO/serviço);
#   - cloudflared: última versão publicada.
#
# Sequência: checagens prévias -> backup -> salva imagens e arquivos atuais
# -> resolve versões -> build -> testes (130+) na imagem nova -> deploy ->
# checagens (containers, Django, acesso público pelo túnel, coleta rodando)
# -> sucesso: commit + aviso | falha: volta imagens e arquivos + aviso.
set -uo pipefail
. "$(dirname "$0")/comum.sh"
cd "$PROJETO"

ARQUIVOS="requirements.txt docker-compose.yml"
SALVO="$ESTADO/rollback"
CONSTRUIDAS="energia_src-web energia_src-worker energia_src-beat energia_src-tunnel-publisher"
ESPERA_MAX=300

exec 9>"$ESTADO/atualizar.lock"
flock -n 9 || { log "atualização já em execução"; exit 1; }

abortar() {  # antes de mexer em qualquer coisa
    log "atualização não executada: $1"
    alertar PROBLEM Warning "Atualização automática não executada" "$1" energia-atualizar
    exit 1
}

imagens_do_compose() {
    echo $CONSTRUIDAS
    grep -E '^\s+image:' docker-compose.yml | awk '{print $2}'
}

pronto() {  # tudo de pé desde o deploy em $1?
    containers >/dev/null && web_direto >/dev/null && acesso_publico >/dev/null \
        && coleta_rodou_desde "$1" >/dev/null
}

esperar_pronto() {
    local ate=$(( $(date +%s) + ESPERA_MAX ))
    while [ "$(date +%s)" -lt "$ate" ]; do
        pronto "$1" && return 0
        sleep 15
    done
    return 1
}

subir() {
    docker compose up -d --remove-orphans >/dev/null 2>&1 || return 1
    # web ganha IP novo ao ser recriado; nginx guarda o IP antigo em cache.
    docker exec nginx nginx -t >/dev/null 2>&1 && docker exec nginx nginx -s reload >/dev/null 2>&1
}

# Imagem guardada por TAG NOMEADA (ex.: redis:rollback-salvo): no image store do
# containerd, mover a tag de uma imagem pode apagar a antiga, e restaurar por ID
# falhou em 18/10 e 25/10 sem ninguém perceber. Tag com nome não é coletada.
TAG_SALVO="rollback-salvo"
salvo_de() { echo "${1%%:*}:$TAG_SALVO"; }

# serviço -> imagem que ele deve estar rodando (para conferir o rollback)
imagem_do_servico() {
    case "$1" in
        web|worker|beat|tunnel-publisher) echo "energia_src-$1" ;;
        postgres) grep -E '^\s+image: postgres' docker-compose.yml | awk '{print $2}' ;;
        redis) grep -E '^\s+image: redis' docker-compose.yml | awk '{print $2}' ;;
        tunnel) grep -E '^\s+image: cloudflare' docker-compose.yml | awk '{print $2}' ;;
    esac
}

# Cada container deve rodar o mesmo ID de imagem salvo antes da atualização.
conferir_rollback() {
    local svc ref esperado atual divergentes=""
    for svc in web worker beat tunnel-publisher postgres redis tunnel; do
        ref=$(imagem_do_servico "$svc")
        esperado=$(awk -v r="$ref" '$1==r {print $2}' "$SALVO/imagens")
        atual=$(docker inspect -f '{{.Image}}' "energia_src-$svc-1" 2>/dev/null)
        [ -n "$esperado" ] && [ "$atual" = "$esperado" ] || divergentes="$divergentes $svc"
    done
    echo "${divergentes# }"
}

reverter() {  # reverter MOTIVO
    log "REVERTENDO: $1"
    for f in $ARQUIVOS; do cp "$SALVO/$f" "$f"; done
    local ref id falhou=""
    while read -r ref id; do
        docker tag "$(salvo_de "$ref")" "$ref" >/dev/null 2>&1 \
            && [ "$(docker image inspect -f '{{.Id}}' "$ref" 2>/dev/null)" = "$id" ] \
            || falhou="$falhou $ref"
    done < "$SALVO/imagens"
    local t0; t0=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    if ! subir || ! esperar_pronto "$t0"; then
        alertar PROBLEM Disaster "Atualização revertida, mas o sistema não voltou" \
            "$1 -- rollback executado, checagens ainda falhando: $(containers; web_direto; acesso_publico) Ver ~/logs/energia-atualizar.log" energia-atualizar
        exit 1
    fi
    local divergentes; divergentes=$(conferir_rollback)
    if [ -n "$falhou" ] || [ -n "$divergentes" ]; then
        log "ROLLBACK INCOMPLETO: imagens não restauradas:${falhou:- nenhuma} | containers em imagem diferente da anterior: ${divergentes:-nenhum}"
        alertar PROBLEM Disaster "Atualização revertida, mas o rollback ficou incompleto" \
            "$1 -- arquivos restaurados, porém containers rodando imagem diferente da anterior: ${divergentes:-nenhum}; imagens sem restauro:${falhou:- nenhuma}. O sistema responde, mas está na versão rebuild/nova: revisar à mão. Mudanças tentadas: $MUDANCAS" energia-atualizar
        exit 1
    fi
    alertar PROBLEM High "Atualização automática revertida" \
        "$1 -- versões anteriores restauradas e conferidas (cada container voltou à imagem anterior). Mudanças tentadas: $MUDANCAS" energia-atualizar
    exit 1
}

# --- 1. pré-condições: não atualiza sistema já doente nem pisa em edição manual
log "início"
git diff --quiet -- $ARQUIVOS || abortar "requirements.txt/docker-compose.yml com alterações não commitadas"
erro=$(containers && web_direto && acesso_publico) || abortar "sistema já com problema antes de atualizar: $erro"
"$(dirname "$0")/backup.sh" || abortar "backup prévio falhou"

# --- 2. estado atual, para o rollback
rm -rf "$SALVO"; mkdir -p "$SALVO"
for f in $ARQUIVOS; do cp "$f" "$SALVO/$f"; done
for ref in $(imagens_do_compose); do
    id=$(docker image inspect -f '{{.Id}}' "$ref" 2>/dev/null)
    [ -n "$id" ] || abortar "imagem $ref não existe localmente (nada para guardar no rollback)"
    docker tag "$ref" "$(salvo_de "$ref")" >/dev/null 2>&1 \
        && [ "$(docker image inspect -f '{{.Id}}' "$(salvo_de "$ref")" 2>/dev/null)" = "$id" ] \
        || abortar "não consegui guardar a imagem $ref para rollback"
    echo "$ref $id" >> "$SALVO/imagens"
done

# --- 3. versões novas
novos=$(docker run --rm -v "$PROJETO/requirements.txt:/r.txt:ro" python:3.12-slim sh -c \
    "sed -E 's/==/~=/' /r.txt > /tmp/r && pip install -q --disable-pip-version-check --root-user-action=ignore --dry-run --ignore-installed --report - -r /tmp/r" \
    | jq -r '.install[] | select(.requested) | "\(.metadata.name) \(.metadata.version)"') \
    || abortar "não consegui resolver versões no PyPI"
python3 - "$novos" <<'EOF' || abortar "falha ao reescrever requirements.txt"
import re, sys
novos = {re.sub(r"[-_.]+", "-", n).lower(): v for n, v in (l.split() for l in sys.argv[1].splitlines())}
linhas = []
for l in open("requirements.txt"):
    m = re.match(r"^([A-Za-z0-9_.-]+)(\[[^\]]*\])?==(\S+)", l)
    if m and (v := novos.get(re.sub(r"[-_.]+", "-", m[1]).lower())):
        l = f"{m[1]}{m[2] or ''}=={v}\n"
    linhas.append(l)
open("requirements.txt", "w").writelines(linhas)
EOF
atual_cf=$(grep -oE 'cloudflare/cloudflared:[0-9.]+' docker-compose.yml | cut -d: -f2)
ultimo_cf=$(curl -fsS -m 20 'https://hub.docker.com/v2/repositories/cloudflare/cloudflared/tags?page_size=100' \
    | jq -r '.results[].name' | grep -E '^[0-9]{4}\.[0-9]+\.[0-9]+$' | sort -V | tail -1)
if [ -n "$ultimo_cf" ] && [ "$(printf '%s\n%s\n' "$atual_cf" "$ultimo_cf" | sort -V | tail -1)" != "$atual_cf" ]; then
    sed -i "s#cloudflare/cloudflared:$atual_cf#cloudflare/cloudflared:$ultimo_cf#" docker-compose.yml
fi
MUDANCAS=$(git diff -U0 -- $ARQUIVOS | grep -E '^[-+][^-+]' | sed 's/^\s*//' | tr '\n' ' ')
MUDANCAS=${MUDANCAS:-nenhuma versão fixada mudou (só imagens base)}

# --- 4. build/pull (containers no ar continuam nas imagens antigas)
docker compose build -q --pull >/dev/null 2>&1 || reverter "build das imagens falhou"
docker compose pull -q postgres redis tunnel >/dev/null 2>&1 || reverter "download das imagens falhou"

mudou=0
while read -r ref id; do
    [ "$(docker image inspect -f '{{.Id}}' "$ref" 2>/dev/null)" = "$id" ] || mudou=1
done < "$SALVO/imagens"
git diff --quiet -- $ARQUIVOS || mudou=1
if [ "$mudou" = 0 ]; then
    log "nada a atualizar"
    exit 0
fi
log "mudanças: $MUDANCAS"

# --- 5. testes na imagem nova, antes de trocar o que está no ar
if ! docker compose run --rm --no-deps -e DJANGO_SETTINGS_MODULE=core.settings.testing \
        web python manage.py test --noinput > "$ESTADO/testes.log" 2>&1; then
    tail -20 "$ESTADO/testes.log"
    reverter "testes falharam na versão nova ($(grep -E '^FAILED|Error' "$ESTADO/testes.log" | tail -1))"
fi
log "testes OK: $(grep -E '^Ran ' "$ESTADO/testes.log")"

# --- 6. deploy e checagens
t0=$(date -u +%Y-%m-%dT%H:%M:%SZ)
subir || reverter "docker compose up falhou"
esperar_pronto "$t0" || reverter "não ficou saudável em ${ESPERA_MAX}s: $(containers; web_direto; acesso_publico; coleta_rodou_desde "$t0")"

# --- 7. sucesso
if ! git diff --quiet -- $ARQUIVOS; then
    git commit -q -m "chore(deps): atualização automática de segurança" -m "$MUDANCAS" -- $ARQUIVOS \
        || log "aviso: commit das versões novas falhou"
    git push -q origin HEAD 2>&1 || log "aviso: push para o GitHub falhou (commit ficou só local)"
fi
# sucesso: as tags de rollback já não servem (docker rmi só tira o nome)
while read -r ref _; do docker rmi "$(salvo_de "$ref")" >/dev/null 2>&1; done < "$SALVO/imagens"
docker image prune -f --filter label=com.docker.compose.project=energia_src >/dev/null 2>&1
log "OK: $MUDANCAS"
alertar RESOLVED Information "Atualização automática aplicada" \
    "Testes e checagens OK. Mudanças: $MUDANCAS" energia-atualizar
