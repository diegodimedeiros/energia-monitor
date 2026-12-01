// Publica o frontend-publico no Cloudflare Pages sempre que a URL do Quick
// Tunnel muda (ela muda a cada reinício do container `tunnel`; sem domínio
// próprio não existe URL fixa -- decisão de 14/09/2026). Substitui o antigo
// scripts/tunnel-watchdog.sh + serviço systemd da VM.
//
// A URL vem do endpoint /quicktunnel das métricas do cloudflared (só
// alcançável na rede interna do compose), não de leitura de log.
import { execFileSync } from 'node:child_process'
import { cpSync, readFileSync, writeFileSync } from 'node:fs'

const METRICAS = 'http://tunnel:2000/quicktunnel'
const ORIGEM = '/site' // frontend-publico montado só-leitura
const DESTINO = '/tmp/site'
const INTERVALO_MS = 15_000
// a URL vai parar dentro de um .js publicado -- só aceita o formato exato de
// Quick Tunnel, nunca um valor arbitrário vindo da rede.
const URL_VALIDA = /^https:\/\/[a-z0-9-]+\.trycloudflare\.com$/

const log = (msg) => console.log(`${new Date().toISOString()} ${msg}`)

async function urlAtual() {
  const resposta = await fetch(METRICAS, { signal: AbortSignal.timeout(5_000) })
  const { hostname } = await resposta.json()
  return hostname ? `https://${hostname}` : ''
}

function publicar(url) {
  cpSync(ORIGEM, DESTINO, { recursive: true, force: true })
  const configJs = `${DESTINO}/config.js`
  const conteudo = readFileSync(configJs, 'utf8')
  writeFileSync(configJs, conteudo.replace(/const API_BASE = '.*'/, `const API_BASE = '${url}'`))
  execFileSync(
    'wrangler',
    ['pages', 'deploy', DESTINO, '--project-name=projeto-exemplo', '--branch=main', '--commit-dirty=true'],
    // cwd /tmp: o wrangler cria a pasta .wrangler/ no diretório atual, e o
    // resto do container é somente leitura.
    { stdio: 'inherit', cwd: '/tmp' },
  )
}

let publicada = ''
for (;;) {
  try {
    const url = await urlAtual()
    if (url && url !== publicada) {
      if (!URL_VALIDA.test(url)) throw new Error(`URL fora do formato esperado: ${url}`)
      log(`nova URL do túnel: ${url} -- publicando`)
      publicar(url)
      publicada = url
      log('publicado no Cloudflare Pages')
    }
  } catch (erro) {
    // túnel ainda subindo ou Pages fora do ar: tenta de novo no próximo ciclo
    log(`erro: ${erro.message}`)
  }
  await new Promise((resolve) => setTimeout(resolve, INTERVALO_MS))
}
