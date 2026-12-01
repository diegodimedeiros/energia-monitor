// Card "Série temporal" (status.html) -- 1 campo por vez, de propósito
// (misturar grandezas de unidades diferentes no mesmo eixo Y só atrapalha
// a leitura, decisão combinada com o usuário). Busca os pontos via fetch
// (GET, sem CSRF) no SerieTemporalDataView (core/urls.py) toda vez que o
// campo selecionado ou o período mudam.
(function () {
  var container = document.getElementById('chart-serie-temporal')
  var selectCampo = document.getElementById('serie-campo')
  var botoesPeriodo = document.querySelectorAll('[data-periodo]')
  if (!container || !selectCampo || !window.ApexCharts) return

  var url = container.dataset.url
  var periodoAtual = '1h'
  var chart = null

  // ApexCharts tem paleta própria (eixo/grade/tooltip), separada do CSS
  // do site -- sem isso o gráfico fica sempre no modo claro dele, difícil
  // de ler em cima do fundo escuro do dashboard.
  function temaAtual() {
    return document.documentElement.getAttribute('data-bs-theme') === 'dark' ? 'dark' : 'light'
  }

  // requisição em andamento -- trocar de período/grandeza antes dela voltar
  // cancela a anterior (senão a resposta mais lenta, ex: 30d, chegava por
  // último e ficava na tela com o botão de outro período marcado).
  var controle = null
  var aviso = document.createElement('div')
  aviso.className = 'text-danger small mb-2'
  aviso.setAttribute('role', 'alert')
  aviso.hidden = true
  container.before(aviso)

  function desenhar(dados) {
    // animação de entrada e curva suavizada pesam com milhares de pontos;
    // reta também é mais fiel pra grandeza elétrica.
    var animar = dados.pontos.length <= 1000
    var series = [{ name: dados.label, data: dados.pontos }]
    // 2 casas decimais em tudo (eixo Y e tooltip) -- unidade muda por
    // campo, por isso o formatter é reconstruído a cada carregar().
    var yaxis = {
      title: { text: dados.unidade },
      labels: { formatter: function (val) { return val.toFixed(2) } },
    }
    var tooltip = {
      x: { format: 'dd/MM/yy HH:mm' },
      y: { formatter: function (val) { return val.toFixed(2) + (dados.unidade ? ' ' + dados.unidade : '') } },
    }
    if (chart) {
      chart.updateOptions({ chart: { animations: { enabled: animar } }, series: series, yaxis: yaxis, tooltip: tooltip })
      container.classList.remove('carregando')
      return
    }
    container.className = 'chart-serie-temporal'
    container.textContent = ''
    chart = new ApexCharts(container, {
      chart: { type: 'line', height: 300, toolbar: { show: false }, background: 'transparent', animations: { enabled: animar } },
      theme: { mode: temaAtual() },
      series: series,
      stroke: { curve: 'straight', width: 2 },
      // eixo de datas (x em epoch ms, ver selectors.dados_serie_temporal) --
      // "category" com 1 rótulo por ponto travava o navegador em 30d.
      xaxis: { type: 'datetime', labels: { datetimeUTC: false } },
      yaxis: yaxis,
      tooltip: tooltip,
      colors: ['var(--tblr-primary)'],
      noData: { text: 'Sem dados nesse período' },
    })
    chart.render()
  }

  function carregar() {
    // otimização de carga: nada é buscado até o usuário escolher uma
    // grandeza de verdade (dropdown começa no placeholder "" desabilitado).
    if (!selectCampo.value) return
    if (controle) controle.abort()
    controle = new AbortController()
    aviso.hidden = true
    if (chart) {
      container.classList.add('carregando')
    } else {
      var skeleton = document.createElement('span')
      skeleton.className = 'placeholder col-12 skeleton-grafico'
      container.className = 'chart-serie-temporal placeholder-glow'
      container.replaceChildren(skeleton)
    }
    var params = new URLSearchParams({ campo: selectCampo.value, periodo: periodoAtual })
    fetch(url + '?' + params.toString(), { signal: controle.signal })
      .then(function (resposta) {
        if (!resposta.ok) throw new Error('HTTP ' + resposta.status)
        return resposta.json()
      })
      .then(desenhar)
      .catch(function (erro) {
        if (erro.name === 'AbortError') return
        if (chart) {
          container.classList.remove('carregando')
        } else {
          container.className = 'chart-serie-temporal'
          container.textContent = ''
        }
        aviso.textContent = 'Não foi possível carregar a série (' + erro.message + '). Tente de novo.'
        aviso.hidden = false
      })
  }

  selectCampo.addEventListener('change', carregar)
  botoesPeriodo.forEach(function (botao) {
    botao.addEventListener('click', function () {
      botoesPeriodo.forEach(function (b) { b.classList.remove('active') })
      botao.classList.add('active')
      periodoAtual = botao.dataset.periodo
      carregar()
    })
  })

  // sem carregar nada no início -- só quando o dropdown for usado (evita
  // essa query/gráfico no carregamento da página, sem necessidade se o
  // usuário nem for olhar essa série).
  container.className = 'chart-serie-temporal text-secondary small'
  container.textContent = 'Selecione uma grandeza acima para carregar o gráfico.'

  // troca de tema (?theme=dark/light) atualiza o atributo sem recarregar
  // a página -- observa a mudança e reaplica o tema no gráfico já criado.
  new MutationObserver(function () {
    if (chart) chart.updateOptions({ theme: { mode: temaAtual() } })
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-bs-theme'] })
})()
