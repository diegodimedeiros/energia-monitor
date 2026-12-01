#!/bin/bash
# Backup diário do Postgres -> MinIO (bucket monitoramento-energia/backups/),
# no mesmo modelo dos outros sistemas da VM (sigo_src/backup-cron.sh), mais:
#   - pipefail: dump que falha no meio não vira "backup" vazio dado como OK;
#   - restauração de teste em banco temporário a cada backup (prova que ele
#     serve, não só que o arquivo existe);
#   - alerta no canal de infra na falha e quando volta a funcionar.
# Cron (host): 0 3 * * *  .../deploy/ops/backup.sh >> ~/logs/energia-backup.log 2>&1
set -euo pipefail
. "$(dirname "$0")/comum.sh"

PG=energia_src-postgres-1
MINIO=minio
DESTINO="local/monitoramento-energia/backups"
RETENCAO=7d
CHAVE="backup-$(date +%Y%m%d-%H%M%S).sql.gz"
TESTE=energia_restauro_teste

exec 9>"$ESTADO/backup.lock"
flock -n 9 || { log "backup já em execução"; exit 1; }

falhar() {
    estado_falha backup High "Backup do banco falhou" "$1"
    exit 1
}
trap 'falhar "erro inesperado na linha $LINENO (ver ~/logs/energia-backup.log)"' ERR

log "dump -> $DESTINO/$CHAVE"
docker exec "$PG" sh -c 'pg_dump -U "$POSTGRES_USER" -d energia --no-owner' \
    | gzip | docker exec -i "$MINIO" mc pipe --quiet "$DESTINO/$CHAVE" >/dev/null

# confere o que ficou gravado no MinIO: gzip íntegro e dump completo
# (o pg_dump escreve esta linha só no fim).
docker exec "$MINIO" mc cat "$DESTINO/$CHAVE" | gunzip | tail -5 \
    | grep -q "PostgreSQL database dump complete" || falhar "dump incompleto: $CHAVE"

# restauração de teste: carrega num banco temporário e compara as tabelas.
trap - ERR
docker exec "$PG" sh -c "dropdb -U \"\$POSTGRES_USER\" --if-exists $TESTE && createdb -U \"\$POSTGRES_USER\" $TESTE"
docker exec "$MINIO" mc cat "$DESTINO/$CHAVE" | gunzip \
    | docker exec -i "$PG" sh -c "psql -q -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d $TESTE" >/dev/null \
    || { docker exec "$PG" sh -c "dropdb -U \"\$POSTGRES_USER\" --if-exists $TESTE"; falhar "restauração de teste falhou: $CHAVE"; }
contar='select count(*) from information_schema.tables where table_schema='"'"'public'"'"''
origem=$(docker exec "$PG" sh -c "psql -tAU \"\$POSTGRES_USER\" -d energia -c \"$contar\"")
copia=$(docker exec "$PG" sh -c "psql -tAU \"\$POSTGRES_USER\" -d $TESTE -c \"$contar\"")
docker exec "$PG" sh -c "dropdb -U \"\$POSTGRES_USER\" $TESTE"
[ "$origem" = "$copia" ] || falhar "restauração de teste: $copia tabelas, esperado $origem"
trap 'falhar "erro inesperado na linha $LINENO (ver ~/logs/energia-backup.log)"' ERR

docker exec "$MINIO" mc rm --recursive --force --older-than "$RETENCAO" "$DESTINO/" >/dev/null || true
tamanho=$(docker exec "$MINIO" mc stat --json "$DESTINO/$CHAVE" | jq -r .size)
log "OK: $CHAVE ($tamanho bytes, $copia tabelas restauradas no teste)"
date +%s > "$ESTADO/ultimo-backup-ok"
estado_ok backup "Backup do banco normalizado" "Backup $CHAVE gravado e restaurado com sucesso."
