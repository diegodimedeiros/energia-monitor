// Script da página export.html (aba "Exportar dados") -- as opções vêm de
// GET /api/v1/export/opcoes/ e o arquivo de GET /api/v1/export/.
exigirLogin()
document.getElementById('botao-sair').addEventListener('click', sair)
montarNavbarLinks('export')

const form = document.getElementById('form-export')
const botao = document.getElementById('botao-exportar')

apiFetch('/api/v1/export/opcoes/')
  .then(function (r) { return r.json() })
  .then(function (opcoes) {
    document.getElementById('id_medidor').replaceChildren(
      ...opcoes.medidores.map(function (m) { return criar('option', { value: m.medidor_id, textContent: m.nome_local }) })
    )
    document.getElementById('id_escala').replaceChildren(
      ...opcoes.escalas.map(function (e) { return criar('option', { value: String(e.valor), textContent: e.rotulo }) })
    )
    opcoes.campos.forEach(function (c) {
      const caixa = criar('input', { className: 'form-check-input', type: 'checkbox', name: 'campos', value: c.campo })
      caixa.checked = opcoes.campos_padrao.indexOf(c.campo) !== -1
      const rotulo = criar('label', { className: 'form-check' }, [caixa, criar('span', { className: 'form-check-label', textContent: c.label })])
      document.getElementById(c.grupo === 'leitura' ? 'campos-leitura' : 'campos-energia').append(rotulo)
    })
    document.getElementById('dica-periodo').textContent =
      'Período máximo de ' + opcoes.max_dias_export + ' dias por exportação. Horários em Brasília.'
  })
  .catch(function () { mostrarAviso('Não foi possível carregar as opções. Recarregue a página.') })

form.addEventListener('submit', async function (evento) {
  evento.preventDefault()
  mostrarAviso('')
  const dados = new FormData(form)
  const params = new URLSearchParams()
  dados.forEach(function (valor, chave) { params.append(chave, valor) })
  botao.disabled = true
  botao.textContent = 'Gerando...'
  try {
    await baixarArquivo('/api/v1/export/?' + params.toString())
  } catch (erro) {
    if (erro.message !== 'sessão expirada') mostrarAviso(erro.message)
  } finally {
    botao.disabled = false
    botao.textContent = 'Exportar'
  }
})
