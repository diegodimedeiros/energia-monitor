// Autenticação e helpers compartilhados entre home.html/dashboard.html --
// consome a API pública do backend (apps.api, token Bearer). Ver config.js
// pra URL do backend.
const CHAVE_TOKEN = 'monitor-energia-token'

function tokenSalvo() {
  return localStorage.getItem(CHAVE_TOKEN)
}

function sair() {
  localStorage.removeItem(CHAVE_TOKEN)
  window.location.href = 'index.html'
}

function exigirLogin() {
  if (!tokenSalvo()) window.location.href = 'index.html'
}

// fetch autenticado -- 401 (token ausente/expirado) desloga e manda pro
// login sozinho, sem precisar tratar isso em cada chamada da API.
async function apiFetch(caminho, opcoes) {
  const resposta = await fetch(API_BASE + caminho, {
    ...opcoes,
    headers: { ...(opcoes && opcoes.headers), Authorization: 'Bearer ' + tokenSalvo() },
  })
  if (resposta.status === 401) {
    try { sessionStorage.setItem('sessao-expirada', '1') } catch (e) {}
    sair()
    throw new Error('sessão expirada')
  }
  return resposta
}

// mesmo padrão visual/lógica de templates/painel/_tendencia.html -- up
// sempre verde, down sempre vermelho (não depende da grandeza).
function htmlTendencia(tendencia, tamanho) {
  if (!tendencia) return ''
  const classeTamanho = tamanho || ''
  if (tendencia.direcao === 'up') {
    return `<span class="text-green d-inline-flex align-items-center lh-1 ${classeTamanho}">${tendencia.delta_pct.toFixed(2)}%
      <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="icon ms-0 icon-sm"><path d="M12 5l0 14"></path><path d="M18 11l-6 -6"></path><path d="M6 11l6 -6"></path></svg></span>`
  }
  if (tendencia.direcao === 'down') {
    return `<span class="text-red d-inline-flex align-items-center lh-1 ${classeTamanho}">${tendencia.delta_pct.toFixed(2)}%
      <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="icon ms-0 icon-sm"><path d="M12 5l0 14"></path><path d="M18 13l-6 6"></path><path d="M6 13l6 6"></path></svg></span>`
  }
  return `<span class="text-secondary d-inline-flex align-items-center lh-1 ${classeTamanho}">0%</span>`
}

function escapeHtml(texto) {
  const div = document.createElement('div')
  div.textContent = texto == null ? '' : String(texto)
  // aspas também: seguro dentro de atributo (title="...", href="...")
  return div.innerHTML.replace(/"/g, '&quot;').replace(/'/g, '&#39;')
}

// usado por home.html (coluna "última leitura") e dashboard.html (badge
// de estado) -- ficava duplicado dentro de dashboard.html antes.
function tempoRelativo(iso) {
  var min = Math.floor((Date.now() - new Date(iso).getTime()) / 60000)
  if (min < 1) return 'agora mesmo'
  if (min < 60) return min + ' minuto' + (min === 1 ? '' : 's')
  var h = Math.floor(min / 60)
  if (h < 24) return h + ' hora' + (h === 1 ? '' : 's')
  var d = Math.floor(h / 24)
  return d + ' dia' + (d === 1 ? '' : 's')
}

// segunda barra do navbar interno (Home/Dashboards/Export) -- ver templates/
// base.html. `paginaAtiva` é "home", "dashboard" ou "export"; `medidorAtual` (só
// relevante em dashboard.html) marca o item ativo no dropdown.
function montarNavbarLinks(paginaAtiva, medidorAtual) {
  var nav = document.getElementById('navbar-links')
  if (!nav) return
  nav.innerHTML =
    '<div class="navbar-expand-md">' +
    '<div class="collapse navbar-collapse" id="navbar-menu">' +
    '<div class="navbar"><div class="container-xl">' +
    '<div class="row flex-column flex-md-row flex-fill align-items-center"><div class="col">' +
    '<nav aria-label="Primary"><ul class="navbar-nav">' +
    '<li class="nav-item ' + (paginaAtiva === 'home' ? 'active' : '') + '">' +
    '<a class="nav-link" href="home.html"><span class="nav-link-icon">' +
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="icon"><path stroke="none" d="M0 0h24v24H0z" fill="none"/><path d="M5 12l-2 0l9 -9l9 9l-2 0"/><path d="M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2 -2v-7"/><path d="M9 21v-6a2 2 0 0 1 2 -2h2a2 2 0 0 1 2 2v6"/></svg>' +
    '</span><span class="nav-link-title">Home</span></a></li>' +
    '<li class="nav-item dropdown ' + (paginaAtiva === 'dashboard' ? 'active' : '') + '">' +
    '<a class="nav-link dropdown-toggle" href="#" data-bs-toggle="dropdown" data-bs-auto-close="outside" role="button" aria-haspopup="true" aria-expanded="false"><span class="nav-link-icon">' +
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="icon"><path stroke="none" d="M0 0h24v24H0z" fill="none"/><path d="M5 4h4a1 1 0 0 1 1 1v6a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-6a1 1 0 0 1 1 -1"/><path d="M5 16h4a1 1 0 0 1 1 1v2a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-2a1 1 0 0 1 1 -1"/><path d="M15 12h4a1 1 0 0 1 1 1v6a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-6a1 1 0 0 1 1 -1"/><path d="M15 4h4a1 1 0 0 1 1 1v2a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-2a1 1 0 0 1 1 -1"/></svg>' +
    '</span><span class="nav-link-title">Dashboards</span></a>' +
    '<div class="dropdown-menu" id="dropdown-dashboards"><span class="dropdown-item disabled">Carregando...</span></div>' +
    '</li>' +
    '<li class="nav-item ' + (paginaAtiva === 'export' ? 'active' : '') + '">' +
    '<a class="nav-link" href="export.html"><span class="nav-link-icon">' +
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="icon"><path stroke="none" d="M0 0h24v24H0z" fill="none"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2 -2v-2"/><path d="M7 11l5 5l5 -5"/><path d="M12 4l0 12"/></svg>' +
    '</span><span class="nav-link-title">Export</span></a></li>' +
    '</ul></nav></div></div></div></div></div></div>'

  apiFetch('/api/v1/home/')
    .then(function (r) { return r.json() })
    .then(function (dados) {
      var dropdown = document.getElementById('dropdown-dashboards')
      if (dados.medidores.length === 0) {
        dropdown.innerHTML = '<span class="dropdown-item disabled">Nenhum medidor ativo</span>'
        return
      }
      // elementos criados um a um (textContent nunca interpreta HTML): dado
      // vindo da API não vira código, sem depender de escape manual.
      dropdown.replaceChildren.apply(dropdown, dados.medidores.map(function (m) {
        var link = document.createElement('a')
        link.className = 'dropdown-item' + (m.medidor_id === medidorAtual ? ' active' : '')
        link.href = 'dashboard.html?medidor=' + encodeURIComponent(m.medidor_id)
        link.textContent = m.nome_local
        return link
      }))
    })
    .catch(function () {
      document.getElementById('dropdown-dashboards').innerHTML = '<span class="dropdown-item disabled">Erro ao carregar</span>'
    })
}

// ApexCharts não injeta <style> inline (a CSP proíbe); o CSS dele vem de
// assets/css/apexcharts.css. Vale para todos os gráficos (opção global).
window.Apex = { chart: { injectStyleSheet: false } }

// baixa o arquivo gerado pela API (Export/Alvo): fetch autenticado -> blob ->
// link temporário. Erro da API (JSON {erro}) vira Error com a mensagem pronta.
async function baixarArquivo(caminho) {
  const resposta = await apiFetch(caminho)
  if (!resposta.ok) {
    let mensagem = 'Não foi possível gerar o arquivo.'
    try { mensagem = (await resposta.json()).erro || mensagem } catch (e) {}
    throw new Error(mensagem)
  }
  const cabecalho = resposta.headers.get('Content-Disposition') || ''
  const achado = /filename="([^"]+)"/.exec(cabecalho)
  const blob = await resposta.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = achado ? achado[1] : 'export'
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(function () { URL.revokeObjectURL(url) }, 10000)
}

// cria <tag> com props e filhos de texto/elemento (textContent: dado da API
// nunca vira HTML).
function criar(tag, props, filhos) {
  const elemento = document.createElement(tag)
  Object.assign(elemento, props || {})
  ;(filhos || []).forEach(function (f) {
    elemento.append(f)
  })
  return elemento
}

// aviso de erro/sucesso no topo da página de Export/Alvo.
function mostrarAviso(texto, tipo) {
  const aviso = document.getElementById('aviso')
  aviso.textContent = texto || ''
  aviso.className = texto ? 'alert alert-' + (tipo || 'danger') : 'alert d-none'
}
