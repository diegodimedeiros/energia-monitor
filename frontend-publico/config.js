// URL do backend (Cloudflare Quick Tunnel). NÃO editar à mão: o valor real é
// injetado na cópia publicada pelo serviço tunnel-publisher do
// docker-compose.yml (deploy/tunnel-publisher/publicar.mjs) toda vez que a
// URL do túnel muda. O valor abaixo é só o que roda localmente.
const API_BASE = 'http://localhost:8010'

// chave PÚBLICA do widget Turnstile (captcha do login) -- não é segredo, vai
// pro navegador de qualquer jeito. A secreta fica só no .env do servidor.
const TURNSTILE_SITE_KEY = '0x4AAAAAAAAAAAAAAAAAAAAA'
