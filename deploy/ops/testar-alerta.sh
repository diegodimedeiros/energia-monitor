#!/bin/bash
# Envia um card de teste ao canal de alertas (confere WEBHOOK_URL_INFRA).
set -euo pipefail
. "$(dirname "$0")/comum.sh"
url="$(env_valor WEBHOOK_URL_INFRA)"
[ -n "$url" ] || { echo "WEBHOOK_URL_INFRA vazio no .env"; exit 1; }
alertar PROBLEM Warning "Teste do canal de alertas de operação" \
    "Card de teste: alertas de backup, túnel e atualização do Monitor Energia chegam neste grupo." energia-teste
