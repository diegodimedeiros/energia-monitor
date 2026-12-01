// Script da página alvo.html (aba "Alvo") -- opções de /api/v1/export/opcoes/,
// busca/arquivo em /api/v1/alvo/. Dado da API entra só por textContent.
exigirLogin()
document.getElementById('botao-sair').addEventListener('click', sair)
montarNavbarLinks('export')

const form = document.getElementById('form-alvo')
let acaoClicada = 'buscar'
form.querySelectorAll('button[type=submit]').forEach(function (b) {
  b.addEventListener('click', function () { acaoClicada = b.dataset.acao })
})

apiFetch('/api/v1/export/opcoes/')
  .then(function (r) { return r.json() })
  .then(function (opcoes) {
    document.getElementById('id_medidor').replaceChildren(
      ...opcoes.medidores.map(function (m) { return criar('option', { value: m.medidor_id, textContent: m.nome_local }) })
    )
    const contentor = document.getElementById('condicoes')
    for (let n = 0; n < opcoes.max_condicoes; n++) {
      const campo = criar('select', { className: 'form-select', name: 'campo' + n }, [
        criar('option', { value: '', textContent: n === 0 ? 'Escolha o campo' : '— sem condição —' }),
        ...opcoes.campos.map(function (c) { return criar('option', { value: c.campo, textContent: c.label }) }),
      ])
      campo.setAttribute('aria-label', 'Campo da condição ' + (n + 1))
      if (n === 0) campo.value = 'tensao_trifasica'
      const operador = criar('select', { className: 'form-select', name: 'op' + n },
        opcoes.operadores.map(function (o) { return criar('option', { value: o, textContent: o }) }))
      operador.value = '>='
      operador.setAttribute('aria-label', 'Operador da condição ' + (n + 1))
      const valor = criar('input', { className: 'form-control', type: 'text', name: 'valor' + n, placeholder: 'Valor, ex.: 401' })
      valor.setAttribute('inputmode', 'decimal')
      valor.setAttribute('aria-label', 'Valor da condição ' + (n + 1))
      contentor.append(criar('div', { className: 'row g-2 mb-2' }, [
        criar('div', { className: 'col-12 col-md-5' }, [campo]),
        criar('div', { className: 'col-5 col-md-3' }, [operador]),
        criar('div', { className: 'col-7 col-md-4' }, [valor]),
      ]))
    }
  })
  .catch(function () { mostrarAviso('Não foi possível carregar as opções. Recarregue a página.') })

function desenharResultado(r) {
  document.getElementById('res-regra').textContent = r.resumo.regra
  document.getElementById('res-resumo').textContent =
    r.resumo.dias + ' dia(s) e ' + r.resumo.leituras + ' leitura(s) bateram a regra, de ' + r.resumo.total_periodo + ' leituras no período.'
  document.getElementById('res-cabecalho').replaceChildren(...r.cabecalho.map(function (t) { return criar('th', { textContent: t }) }))
  document.getElementById('res-linhas').replaceChildren(
    ...r.linhas.map(function (linha) {
      return criar('tr', {}, linha.map(function (v) { return criar('td', { textContent: v === null ? '' : String(v) }) }))
    })
  )
  const rodape = document.getElementById('res-rodape')
  rodape.hidden = !r.cortado
  rodape.textContent = r.cortado ? 'Mostrando as primeiras ' + r.linhas.length + ' linhas. Use Exportar para ter todas.' : ''
  document.getElementById('resultado').hidden = false
}

form.addEventListener('submit', async function (evento) {
  evento.preventDefault()
  mostrarAviso('')
  const params = new URLSearchParams()
  new FormData(form).forEach(function (valor, chave) { params.append(chave, valor) })
  params.set('acao', acaoClicada)
  const botoes = form.querySelectorAll('button[type=submit]')
  botoes.forEach(function (b) { b.disabled = true })
  try {
    if (acaoClicada === 'exportar') {
      await baixarArquivo('/api/v1/alvo/?' + params.toString())
    } else {
      const resposta = await apiFetch('/api/v1/alvo/?' + params.toString())
      const corpo = await resposta.json()
      if (!resposta.ok) throw new Error(corpo.erro || 'Não foi possível buscar.')
      desenharResultado(corpo)
    }
  } catch (erro) {
    document.getElementById('resultado').hidden = true
    if (erro.message !== 'sessão expirada') mostrarAviso(erro.message)
  } finally {
    botoes.forEach(function (b) { b.disabled = false })
  }
})
