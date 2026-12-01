// Botão "Testar conexão" do formulário de webhook -- manda um payload de
// exemplo pra URL digitada no campo e mostra o resultado, sem sair da
// página nem precisar salvar o cadastro antes.
(function () {
  var botao = document.getElementById('btn-testar-webhook')
  if (!botao) return

  var campoUrl = document.getElementById('id_webhook_url')
  var resultado = document.getElementById('resultado-teste-webhook')

  function csrfToken() {
    var el = document.querySelector('input[name=csrfmiddlewaretoken]')
    return el ? el.value : ''
  }

  function mostrar(texto, classe) {
    resultado.textContent = texto
    resultado.className = 'form-hint mt-2 ' + classe
  }

  botao.addEventListener('click', function () {
    var url = campoUrl.value.trim()
    if (!url) {
      mostrar('Informe uma URL antes de testar.', 'text-danger')
      return
    }

    botao.disabled = true
    mostrar('Testando...', 'text-secondary')

    fetch(botao.dataset.testarUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
        'X-CSRFToken': csrfToken(),
      },
      body: 'webhook_url=' + encodeURIComponent(url),
    })
      .then(function (r) { return r.json() })
      .then(function (data) {
        if (data.ok) {
          mostrar('✅ Respondeu (HTTP ' + data.status_code + ')', 'text-success')
        } else {
          mostrar('❌ ' + (data.erro || 'Falha ao enviar'), 'text-danger')
        }
      })
      .catch(function () {
        mostrar('❌ Erro ao testar -- verifique a conexão.', 'text-danger')
      })
      .finally(function () {
        botao.disabled = false
      })
  })
})()
