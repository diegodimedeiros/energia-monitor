#!/bin/bash
# Vigia da stack: roda no host (fora dos containers), então avisa mesmo se a
# stack inteira cair. Alerta no canal de infra depois de 2 falhas seguidas
# (troca de URL do túnel leva ~25 s e não deve gerar alarme) e avisa quando
# normaliza.
# Cron (host): */5 * * * *  .../deploy/ops/vigia.sh >> ~/logs/energia-vigia.log 2>&1
set -uo pipefail
. "$(dirname "$0")/comum.sh"
cd "$PROJETO"

FALHAS_PARA_ALERTAR=2

verificar() {  # verificar ID SEVERIDADE NOME -- comando que imprime o erro e sai != 0
    local id=$1 sev=$2 nome=$3; shift 3
    local erro cont arq="$ESTADO/cont-$id"
    if erro=$("$@" 2>&1); then
        rm -f "$arq"
        estado_ok "$id" "$nome: normalizado" "$nome voltou a funcionar."
    else
        cont=$(( $(cat "$arq" 2>/dev/null || echo 0) + 1 ))
        echo "$cont" > "$arq"
        log "falha $cont/$FALHAS_PARA_ALERTAR em $id: $erro"
        [ "$cont" -ge "$FALHAS_PARA_ALERTAR" ] && estado_falha "$id" "$sev" "$nome" "$erro"
    fi
}

verificar containers  High    "Containers do Monitor Energia" containers
verificar web         Disaster "Aplicação Monitor Energia"    web_direto
verificar publico     High    "Acesso público (túnel Cloudflare)" acesso_publico
verificar disco       High    "Disco do servidor quase cheio"   disco_livre
verificar backup-idade Average "Backup do banco atrasado"     backup_recente
verificar coleta      Average "Coleta dos medidores parada"  coleta_recente

# Autocorreção do túnel. A Cloudflare pode encerrar o túnel anônimo a qualquer
# momento ("Unauthorized: Tunnel not found", aconteceu em 13/10/2026 23:05) e o
# cloudflared fica tentando o túnel morto para sempre; o Docker não reinicia
# container "unhealthy". Reiniciar gera túnel e URL novos e o tunnel-publisher
# republica o site (~40 s). Só quando o Django responde (senão o problema é
# outro) e no máximo 1 vez a cada 15 min.
if [ "$(cat "$ESTADO/cont-publico" 2>/dev/null || echo 0)" -ge "$FALHAS_PARA_ALERTAR" ] \
        && [ ! -f "$ESTADO/cont-web" ] \
        && [ $(( $(date +%s) - $(cat "$ESTADO/tunel-reiniciado" 2>/dev/null || echo 0) )) -ge 900 ]; then
    date +%s > "$ESTADO/tunel-reiniciado"
    log "autocorreção: reiniciando o túnel (acesso público sem resposta)"
    docker compose restart tunnel >/dev/null 2>&1 || log "autocorreção: falha ao reiniciar o túnel"
fi
