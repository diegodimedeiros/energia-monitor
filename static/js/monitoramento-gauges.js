// Mini-gráficos (sparkline em linha e histograma em barras) do dashboard
// (status.html): os 5 stat tiles principais (Tensão, Corrente, Frequência,
// FP, Potência ativa -- mesmos 5 do painel legado, ver GAUGES em views.py
// do projeto monitoramento_energia) e as 6 tiles do card "Tensão" (L1-N,
// L2-N, L3-N, L1-L2, L2-L3, L3-L1). Nenhum usa mais gauge radialBar. Cada
// `{id}-data` vem de StatusView (core/urls.py) via {{ ..._hist|json_script }}
// ou {{ ..._sparkline|json_script }} -- lista de {x,y} (timestamp local
// formatado + valor), mais antiga primeiro.
(function () {
  function tooltipCustom(unidade, casas) {
    // custom em vez do layout padrão (que poe a categoria/data-hora ACIMA
    // do valor) -- aqui o valor vem primeiro, data/hora embaixo. Usa as
    // CSS vars do Tabler pra acompanhar light/dark sozinho.
    return function (opts) {
      var ponto = opts.w.config.series[opts.seriesIndex].data[opts.dataPointIndex]
      return (
        '<div style="background:var(--tblr-bg-surface);color:var(--tblr-body-color);' +
        'border:1px solid var(--tblr-border-color);border-radius:4px;padding:6px 10px;font-size:12px;">' +
        '<div style="font-weight:600;">' + ponto.y.toFixed(casas) + (unidade ? ' ' + unidade : '') + '</div>' +
        '<div style="color:var(--tblr-secondary);">' + ponto.x + '</div>' +
        '</div>'
      )
    }
  }

  function montarMiniChart(tipo, elId, dataElId, unidade, casas) {
    var el = document.getElementById(elId)
    var dataEl = document.getElementById(dataElId)
    if (!el || !window.ApexCharts || !dataEl) return
    var pontos = JSON.parse(dataEl.textContent).filter(function (p) { return p.y !== null })
    if (pontos.length < 2) {
      el.className = 'text-secondary small'
      el.textContent = 'sem histórico suficiente ainda'
      return
    }
    // eixo Y por padrão começa em 0 -- numa grandeza que varia pouco perto
    // de uma base alta (ex: tensão oscilando entre 224-231V), isso achata
    // a variação real numa faixa mínima do gráfico. Zoom manual na faixa
    // dos dados (com uma folga de 15%) deixa a variação visível.
    var valores = pontos.map(function (p) { return p.y })
    var minVal = Math.min.apply(null, valores)
    var maxVal = Math.max.apply(null, valores)
    var folga = (maxVal - minVal) * 0.15 || Math.abs(maxVal) * 0.02 || 1

    var opcoes = {
      chart: { type: tipo, height: 40, sparkline: { enabled: true } },
      series: [{ data: pontos }],
      colors: ['var(--tblr-primary)'],
      tooltip: { custom: tooltipCustom(unidade, casas) },
      yaxis: { min: minVal - folga, max: maxVal + folga },
    }
    // stroke:undefined explicito confunde o merge de opções do ApexCharts
    // (barra ficava sem desenhar nada) -- só entra a chave quando é linha.
    if (tipo === 'line') {
      opcoes.stroke = { curve: 'smooth', width: 2 }
    }
    new ApexCharts(el, opcoes).render()
  }

  montarMiniChart('line', 'sparkline-tensao', 'tensao-sparkline-data', 'V', 2)
  montarMiniChart('line', 'sparkline-corrente', 'corrente-sparkline-data', 'A', 2)
  montarMiniChart('line', 'sparkline-frequencia', 'frequencia-sparkline-data', 'Hz', 2)
  montarMiniChart('line', 'sparkline-fp', 'fp-sparkline-data', '', 3)
  montarMiniChart('line', 'sparkline-potencia', 'potencia-sparkline-data', 'kW', 2)
  // "Consumo agregado" da Home (painel/home.html) -- mesmo elemento só
  // existe quando a frota tem exatamente 1 medidor com leitura (ver
  // HomeView), por isso o guard de montarMiniChart vira no-op nos demais
  // casos (dataEl não existe na página).
  montarMiniChart('line', 'sparkline-consumo-agregado', 'consumo-agregado-sparkline-data', 'kW', 2)

  montarMiniChart('bar', 'hist-tensao-l1-n', 'tensao-l1-n-hist-data', 'V', 1)
  montarMiniChart('bar', 'hist-tensao-l2-n', 'tensao-l2-n-hist-data', 'V', 1)
  montarMiniChart('bar', 'hist-tensao-l3-n', 'tensao-l3-n-hist-data', 'V', 1)
  montarMiniChart('bar', 'hist-tensao-l1-l2', 'tensao-l1-l2-hist-data', 'V', 0)
  montarMiniChart('bar', 'hist-tensao-l2-l3', 'tensao-l2-l3-hist-data', 'V', 0)
  montarMiniChart('bar', 'hist-tensao-l3-l1', 'tensao-l3-l1-hist-data', 'V', 0)

  montarMiniChart('bar', 'hist-corrente-trifasica', 'corrente-sparkline-data', 'A', 1)
  montarMiniChart('bar', 'hist-corrente-l1', 'corrente-l1-hist-data', 'A', 1)
  montarMiniChart('bar', 'hist-corrente-l2', 'corrente-l2-hist-data', 'A', 1)
  montarMiniChart('bar', 'hist-corrente-l3', 'corrente-l3-hist-data', 'A', 1)

  montarMiniChart('bar', 'hist-potencia-ativa', 'potencia-sparkline-data', 'kW', 1)
  montarMiniChart('bar', 'hist-potencia-reativa', 'potencia-reativa-hist-data', 'VAr', 1)
  montarMiniChart('bar', 'hist-potencia-aparente', 'potencia-aparente-hist-data', 'VA', 1)
  montarMiniChart('bar', 'hist-potencia-fp', 'fp-sparkline-data', '', 3)
  montarMiniChart('bar', 'hist-potencia-aparente-l1', 'potencia-aparente-l1-hist-data', 'kVA', 2)
  montarMiniChart('bar', 'hist-potencia-aparente-l2', 'potencia-aparente-l2-hist-data', 'kVA', 2)
  montarMiniChart('bar', 'hist-potencia-aparente-l3', 'potencia-aparente-l3-hist-data', 'kVA', 2)

  montarMiniChart('bar', 'hist-energia-ativa', 'energia-ativa-hist-data', 'kWh', 0)
  montarMiniChart('bar', 'hist-energia-reativa', 'energia-reativa-hist-data', 'kVArh', 0)
  montarMiniChart('bar', 'hist-demanda-ativa', 'demanda-ativa-hist-data', 'kW', 1)
  montarMiniChart('bar', 'hist-demanda-aparente', 'demanda-aparente-hist-data', 'kVA', 1)

  // barras de "Desequilíbrio de tensão/corrente" -- largura vem de
  // data-progress-width (não style="width:...%" inline, proibido no
  // projeto) e é aplicada aqui em runtime via JS.
  document.querySelectorAll('.progress-bar-dinamica').forEach(function (el) {
    el.style.width = el.dataset.progressWidth + '%'
  })
})()
