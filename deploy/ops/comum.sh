# Funções comuns dos scripts de operação (backup, vigia, atualização).
# Uso: . "$(dirname "$0")/comum.sh"
# Rodam no host (cron do usuário administrador), não em container: nenhum
# container da stack precisa de acesso ao Docker para isso.

PROJETO="$(cd "$(dirname "$0")/../.." && pwd)"
ESTADO="$HOME/.local/state/energia_src"
mkdir -p "$ESTADO"
HOST_NOME="$(hostname)"

# Lê uma chave do .env sem dar `source` (valores com & ? % quebrariam o shell).
env_valor() {
    grep -E "^$1=" "$PROJETO/.env" | tail -1 | cut -d= -f2-
}

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

# alertar STATUS SEVERIDADE NOME MENSAGEM ID
#   STATUS: PROBLEM | RESOLVED
#   SEVERIDADE: Disaster | High | Average | Warning | Information
# Envia no formato do fluxo do Power Automate dos eventos de medidor
# (apps/monitoramento/webhook.montar_payload): mesmo card, mesmo grupo.
# Sem WEBHOOK_URL_INFRA, só registra no log.
alertar() {
    log "ALERTA $1/$2: $3 -- $4"
    url="$(env_valor WEBHOOK_URL_INFRA)"
    [ -n "$url" ] || return 0
    local tipo=abertura sev=precaria agora
    [ "$1" = RESOLVED ] && tipo=fechamento
    case "$2" in Disaster|High) sev=critica ;; esac
    agora="$(date '+%d/%m/%Y %H:%M:%S')"
    corpo="$(jq -n --arg tipo "$tipo" --arg sev "$sev" --arg nome "$3" --arg msg "$4" \
        --arg id "$5" --arg agora "$agora" --arg sistema "Sistema (servidor $HOST_NOME)" \
        '{evento_id:$id, tipo:$tipo, medidor_id:"", medidor_nome:$sistema, codigo:$id,
          nome_amigavel:$nome, severidade:$sev, mensagem:$msg,
          timestamp_inicio_local:$agora, timestamp_fim_local:$agora}')"
    curl -fsS -m 20 -H 'Content-Type: application/json' -d "$corpo" "$url" >/dev/null \
        || log "falha ao enviar alerta ao webhook"
}

# Alerta só na mudança de estado (evita repetir a cada execução do cron).
# estado_falha ID SEVERIDADE NOME MENSAGEM  /  estado_ok ID NOME MENSAGEM
estado_falha() {
    local arq="$ESTADO/falha-$1" agora ultimo
    agora=$(date +%s)
    ultimo=$(cat "$arq" 2>/dev/null)
    # avisa na mudança de estado e repete a cada 24 h enquanto a falha continuar
    # (aviso único passou 4 dias sem ninguém agir: backup parado, 28/11 a 01/12/2026).
    if [ -z "$ultimo" ] || [ $(( agora - ultimo )) -ge 86400 ]; then
        echo "$agora" > "$arq"
        alertar PROBLEM "$2" "$3" "$4" "energia-$1"
    fi
}
estado_ok() {
    if [ -f "$ESTADO/falha-$1" ]; then
        rm -f "$ESTADO/falha-$1"
        alertar RESOLVED Information "$2" "$3" "energia-$1"
    fi
}

# --- checagens (vigia.sh e atualizar.sh): imprimem o erro e saem != 0 ---

containers() {
    (cd "$PROJETO" && _containers)
}

_containers() {
    local ruins
    ruins=$(docker compose ps -a --format '{{.Service}} {{.State}} {{.Health}}' \
        | awk '$2!="running" || ($3!="" && $3!="healthy") {print $1" ("$2" "$3")"}')
    local esperados=7 rodando
    rodando=$(docker compose ps --format '{{.Service}}' | wc -l)
    [ -z "$ruins" ] && [ "$rodando" -ge "$esperados" ] && return 0
    echo "containers com problema: ${ruins:-só $rodando de $esperados no ar}"
    return 1
}

web_direto() {
    local codigo
    codigo=$(curl -s -o /dev/null -m 15 -w '%{http_code}' http://127.0.0.1:8010/login/)
    [ "$codigo" = 200 ] || { echo "Django respondeu $codigo em 127.0.0.1:8010/login/"; return 1; }
}

# Fim a fim, como um visitante: pega a URL do túnel no config.js publicado
# no Pages e chama a API (sem token deve dar 401). Pega túnel caído, URL
# desatualizada no Pages (publicador parado) e web fora do ar.
acesso_publico() {
    local api codigo
    api=$(curl -fsS -m 15 https://projeto-exemplo.pages.dev/config.js \
        | sed -n "s/.*API_BASE = '\(https:[^']*\)'.*/\1/p")
    [ -n "$api" ] || { echo "config.js do Pages sem URL do túnel"; return 1; }
    codigo=$(curl -s -o /dev/null -m 20 -w '%{http_code}' "$api/api/v1/home/")
    [ "$codigo" = 401 ] || { echo "API pelo túnel respondeu $codigo (esperado 401): $api"; return 1; }
}

# Disco do servidor (o MinIO, o Postgres e o Docker dividem o mesmo): o MinIO
# recusa gravação quando o espaço livre cai abaixo do mínimo dele e o backup
# falha com "Insufficient permissions".
DISCO_USO_MAX=85
disco_livre() {
    local uso
    uso=$(df --output=pcent / | tail -1 | tr -dc '0-9')
    [ "${uso:-100}" -lt "$DISCO_USO_MAX" ] || { echo "disco / com ${uso}% de uso (limite ${DISCO_USO_MAX}%)"; return 1; }
}

backup_recente() {
    local ultimo idade
    ultimo=$(cat "$ESTADO/ultimo-backup-ok" 2>/dev/null || echo 0)
    idade=$(( ($(date +%s) - ultimo) / 3600 ))
    [ "$idade" -lt 26 ] || { echo "último backup bom há ${idade}h"; return 1; }
}

# Leitura mais recente há menos de 7 min: a coleta roda a cada 10 s, mas só
# grava 1 linha a cada 5 min por medidor (services.gravar_leitura).
coleta_recente() {
    local atraso
    atraso=$(docker exec energia_src-postgres-1 sh -c 'psql -tAU "$POSTGRES_USER" -d energia -c "select coalesce(extract(epoch from now()-max(timestamp_leitura))::int, 999999) from leituras"')
    [ "${atraso:-999999}" -lt 420 ] || { echo "última leitura gravada há ${atraso}s"; return 1; }
}

# Depois de um deploy: alguma leitura de medidor executou desde $1 (formato
# aceito por `docker compose logs --since`)? Prova beat -> redis -> worker.
coleta_rodou_desde() {
    local n
    n=$(cd "$PROJETO" && docker compose logs --since "$1" worker 2>/dev/null \
        | grep -c 'ler_medidor_instantaneas.*succeeded')
    [ "${n:-0}" -gt 0 ] || { echo "nenhuma leitura de medidor executada desde $1"; return 1; }
}
