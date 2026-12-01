// Script da página index.html (antes inline no HTML; movido para cá para a
// CSP poder proibir script inline -- ver frontend-publico/_headers).
var form = document.getElementById('form-login')
var erro = document.getElementById('erro-login')
var botao = document.getElementById('botao-entrar')

// já logado? não precisa passar pelo form de novo.
if (localStorage.getItem('monitor-energia-token')) {
  window.location.href = 'home.html'
}

// Turnstile: renderização explícita (chamada pelo script da Cloudflare ao
// carregar). O token é de uso único -- precisa resetar depois de cada
// tentativa que falhou.
var captchaId = null
window.iniciarCaptcha = function () {
  captchaId = turnstile.render('#captcha', { sitekey: TURNSTILE_SITE_KEY, language: 'pt-br' })
}

function mostrarErro(mensagem) {
  erro.textContent = mensagem
  erro.hidden = false
  botao.disabled = false
  botao.textContent = 'Entrar'
  if (captchaId !== null) turnstile.reset(captchaId)
}

// voltou para cá porque a sessão venceu (8 h no máximo ou 30 min parado)
try {
  if (sessionStorage.getItem('sessao-expirada')) {
    sessionStorage.removeItem('sessao-expirada')
    erro.textContent = 'Sua sessão expirou por segurança. Entre novamente.'
    erro.hidden = false
  }
} catch (e) {}

form.addEventListener('submit', function (evento) {
  evento.preventDefault()
  erro.hidden = true
  var tokenCaptcha = captchaId !== null ? turnstile.getResponse(captchaId) : ''
  if (!tokenCaptcha) {
    mostrarErro('Aguarde a verificação de segurança terminar e tente de novo.')
    return
  }
  botao.disabled = true
  botao.textContent = 'Entrando...'

  fetch(API_BASE + '/api/v1/login/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      username: document.getElementById('id_username').value,
      password: document.getElementById('id_password').value,
      turnstile: tokenCaptcha,
    }),
  })
    .then(function (resposta) {
      if (resposta.status === 429) throw new Error('Muitas tentativas. Aguarde alguns minutos.')
      return resposta.json().then(function (dados) { return { ok: resposta.ok, status: resposta.status, dados: dados } })
    })
    .then(function (resultado) {
      if (resultado.status === 401) throw new Error('Usuário ou senha inválidos.')
      if (!resultado.ok) throw new Error(resultado.dados.erro || 'Falha no login.')
      localStorage.setItem('monitor-energia-token', resultado.dados.token)
      window.location.href = 'home.html'
    })
    .catch(function (falha) {
      mostrarErro(falha.message || 'Falha no login.')
    })
})
