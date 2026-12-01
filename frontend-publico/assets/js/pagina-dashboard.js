// Script da página dashboard.html (antes inline no HTML; movido para cá para a
// CSP poder proibir script inline -- ver frontend-publico/_headers).
exigirLogin()
document.getElementById('botao-sair').addEventListener('click', sair)

var medidorId = new URLSearchParams(window.location.search).get('medidor')
if (!medidorId) window.location.href = 'home.html'
montarNavbarLinks('dashboard', medidorId)

var BADGE_ESTADO = {
  ok: ['bg-success-lt', 'OK'],
  atencao: ['bg-warning-lt', 'Atenção'],
  problema: ['bg-danger-lt', 'Problema'],
  sem_dados: ['bg-secondary-lt', 'Sem dados'],
}

function iconeInfo(texto) {
  return '<span tabindex="0" class="text-secondary ms-1 info-tooltip-icon" title="' + escapeHtml(texto) + '">' +
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="icon icon-sm">' +
    '<path stroke="none" d="M0 0h24v24H0z" fill="none"/><path d="M3 12a9 9 0 1 0 18 0a9 9 0 1 0 -18 0" /><path d="M12 9h.01" /><path d="M11 12h1v4h1" /></svg></span>'
}

// mesmo padrão de static/js/monitoramento-gauges.js -- tooltip com
// valor primeiro/data embaixo, eixo Y com zoom na faixa real dos dados.
function tooltipCustom(unidade, casas) {
  return function (opts) {
    var ponto = opts.w.config.series[opts.seriesIndex].data[opts.dataPointIndex]
    return '<div class="tooltip-serie">' +
      '<div class="tooltip-serie-valor">' + ponto.y.toFixed(casas) + (unidade ? ' ' + escapeHtml(unidade) : '') + '</div>' +
      '<div class="tooltip-serie-data">' + escapeHtml(ponto.x) + '</div></div>'
  }
}

function montarMiniChart(tipo, elId, pontosBrutos, unidade, casas) {
  var el = document.getElementById(elId)
  if (!el) return
  var pontos = (pontosBrutos || []).filter(function (p) { return p.y !== null })
  if (pontos.length < 2) {
    el.className = 'text-secondary small'
    el.textContent = 'sem histórico suficiente ainda'
    return
  }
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
  if (tipo === 'line') opcoes.stroke = { curve: 'smooth', width: 2 }
  new ApexCharts(el, opcoes).render()
}

function valorFormatado(valor, casas) {
  return valor != null ? valor.toFixed(casas) : '—'
}

// 1 sub-tile de card de domínio -- mesma estrutura de status.html
// (stat-tile rounded p-2 / subheader+info / fs-2 fw-bold+tendência /
// mini-histograma).
function subTileHtml(id, titulo, tooltip, valorTexto, unidade, tendencia, colClass) {
  return '<div class="' + (colClass || 'col-6') + '"><div class="stat-tile rounded p-2">' +
    '<div class="text-secondary small text-uppercase">' + titulo + iconeInfo(tooltip) + '</div>' +
    '<div class="fs-2 fw-bold">' + valorTexto + (unidade ? ' <small class="fs-6 fw-normal text-secondary">' + unidade + '</small>' : '') + ' ' + (tendencia !== undefined ? htmlTendencia(tendencia, 'fs-5') : '') + '</div>' +
    '<div id="hist-' + id + '" class="chart-sm"></div>' +
    '</div></div>'
}

// card de domínio inteiro (Tensão/Corrente/Potência/Energia&Demanda) --
// `progresso` e `alerta` opcionais (Potência/Energia&Demanda não têm
// barra de desequilíbrio; só Tensão/Corrente/Potência têm rodapé de
// alerta, ver painel/_alerta_dominio.html).
function cardDominio(corBarra, titulo, tiles, progresso, alerta) {
  var tilesHtml = tiles.map(function (t) {
    return subTileHtml(t.id, t.titulo, t.tooltip, t.valorTexto, t.unidade, t.tendencia, t.colClass)
  }).join('')

  // `progresso` pode ser 1 objeto (compat) ou lista -- Potência ganhou
  // uma 2ª barra (carregamento do transformador) além do desequilíbrio
  // que Tensão/Corrente já tinham.
  var progressos = progresso ? (Array.isArray(progresso) ? progresso : [progresso]) : []
  var progressoHtml = progressos.map(function (p) {
    return '<div class="mt-auto pt-3"><div class="d-flex justify-content-between text-secondary mb-1">' +
      '<span>' + p.label + '</span><span>' + p.pctTexto + '</span></div>' +
      '<div class="progress progress-sm"><div class="progress-bar bg-success" id="progress-' + p.id + '" role="progressbar"></div></div></div>'
  }).join('')

  var alertaHtml = alerta
    ? '<div class="card-footer d-flex align-items-center ' +
      (alerta.nivel === 'critica' ? 'text-danger' : alerta.nivel === 'precaria' ? 'text-warning' : 'text-secondary') + '">' +
      '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="icon icon-sm me-1"><path d="M10 5a2 2 0 1 1 4 0a7 7 0 0 1 4 6v3a4 4 0 0 0 2 3h-16a4 4 0 0 0 2 -3v-3a7 7 0 0 1 4 -6"></path><path d="M9 17v1a3 3 0 0 0 6 0v-1"></path></svg>' +
      escapeHtml(alerta.texto) + '</div>'
    : ''

  return '<div class="col-12 col-md-6"><div class="card">' +
    '<div class="card-status-top ' + corBarra + '"></div>' +
    '<div class="card-header"><h3 class="card-title">' + titulo + '</h3></div>' +
    '<div class="card-body' + (progressos.length ? ' d-flex flex-column' : '') + '">' +
    '<div class="row g-3">' + tilesHtml + '</div>' + progressoHtml +
    '</div>' + alertaHtml + '</div></div>'
}

function valorAninhado(obj, caminho) {
  return caminho.split('.').reduce(function (v, k) { return v && v[k] != null ? v[k] : null }, obj)
}

apiFetch('/api/v1/medidores/' + encodeURIComponent(medidorId) + '/status/')
  .then(function (r) { return r.json() })
  .then(function (dados) {
    document.title = dados.medidor.nome_local + ' — Monitor Energia'
    document.getElementById('titulo-medidor').textContent = 'Dashboard — ' + dados.medidor.nome_local

    // -- Estado geral --
    var estado = BADGE_ESTADO[dados.estado_medidor ? dados.estado_medidor.estado : null] || BADGE_ESTADO.sem_dados
    var badge = document.getElementById('badge-estado')
    badge.className = 'badge badge-status-lg ' + estado[0]
    badge.textContent = estado[1]
    document.getElementById('nome-medidor-estado').textContent = dados.medidor.nome_local + ' (' + dados.medidor.tipo + ')'
    document.getElementById('ultima-leitura-texto').textContent = dados.estado_medidor
      ? 'última leitura há ' + tempoRelativo(dados.estado_medidor.atualizado_em)
      : 'sem leitura ainda'

    // -- Notificações --
    var tabelaEventos = document.getElementById('tabela-eventos')
    if (dados.eventos.length === 0) {
      tabelaEventos.innerHTML = '<tr><td class="text-secondary card-body-min-gauge">Nenhuma notificação no momento. Quando uma anomalia (subtensão, sobrecorrente, desequilíbrio, etc.) for detectada ou resolvida, aparece aqui.</td></tr>'
    }
    dados.eventos.forEach(function (e) {
      var cor = e.severidade === 'critica' ? 'bg-red' : e.severidade === 'precaria' ? 'bg-yellow' : e.severidade === 'informacao' ? 'bg-green' : 'bg-blue'
      var tr = document.createElement('tr')
      tr.innerHTML =
        '<td class="w-1"><span class="status-dot ' + cor + ' d-inline-block"></span></td>' +
        '<td class="text-secondary">#' + Number(e.id) + '</td>' +
        '<td>' + escapeHtml(e.mensagem) + '</td>' +
        '<td class="text-secondary text-nowrap">' + new Date(e.timestamp_inicio).toLocaleString('pt-BR') + '</td>'
      tabelaEventos.appendChild(tr)
    })

    // -- 5 stat tiles do topo --
    var STAT_TOPO = [
      ['tensao_sparkline', 'tensao_tendencia', 'Tensão Trifásica', 'leitura.tensao_trifasica', 'V', 2,
        'Calculada pelo medidor como a média das 3 tensões fase-neutro: (V1-N + V2-N + V3-N) / 3.'],
      ['corrente_sparkline', 'corrente_tendencia', 'Corrente trifásica', 'leitura.corrente_trifasica', 'A', 2,
        'Calculada pelo medidor a partir da potência aparente total: I = S / (V × √3) — não é a média simples de L1, L2 e L3.'],
      ['freq_sparkline', 'freq_tendencia', 'Frequência', 'leitura.frequencia', 'Hz', 2,
        'Medida pelo medidor só na Fase A (L1) — as demais fases seguem a mesma frequência num sistema síncrono.'],
      ['fp_sparkline', 'fp_tendencia', 'Fator de potência', 'leitura.fator_potencia_trifasico', '', 3,
        'FP = Potência Ativa / Potência Aparente, calculado sobre os totais trifásicos (FP = P / S).'],
      ['potencia_sparkline', 'potencia_tendencia', 'Potência ativa', 'potencia_kw', 'kW', 2,
        'Soma da potência ativa das 3 fases medida pelo equipamento: P = P1 + P2 + P3.'],
    ]
    var containerTopo = document.getElementById('stat-tiles-topo')
    STAT_TOPO.forEach(function (t, i) {
      var sparklineChave = t[0], tendenciaChave = t[1], titulo = t[2], caminho = t[3], unidade = t[4], casas = t[5], tooltip = t[6]
      var valor = valorAninhado(dados, caminho)
      var col = document.createElement('div')
      col.className = 'col-6 col-md'
      col.innerHTML =
        '<div class="card"><div class="card-body">' +
        '<div class="subheader">' + titulo + iconeInfo(tooltip) + '</div>' +
        '<div class="d-flex align-items-baseline"><div class="h1 mb-3 me-2">' + valorFormatado(valor, casas) +
        (unidade ? '<small class="fs-6 fw-normal text-secondary"> ' + unidade + '</small>' : '') + '</div>' +
        htmlTendencia(dados[tendenciaChave]) + '</div>' +
        '<div id="topo-' + i + '" class="chart-sm"></div></div></div>'
      containerTopo.appendChild(col)
      montarMiniChart('line', 'topo-' + i, dados[sparklineChave], unidade, casas)
    })

    // -- 4 cards de domínio --
    var containerDominio = document.getElementById('cards-dominio')

    containerDominio.innerHTML += cardDominio('bg-blue', 'Tensão', [
      { id: 'tensao-l1-n', titulo: 'L1-N', tooltip: 'Tensão RMS medida diretamente pelo medidor nessa fase, em relação ao neutro.', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.tensao_l1_n'), 1), unidade: 'V', tendencia: dados.tensao_l1_n_tendencia },
      { id: 'tensao-l1-l2', titulo: 'L1-L2', tooltip: 'Tensão de linha, medida entre as fases L1 e L2, sem passar pelo neutro.', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.tensao_l1_l2'), 0), unidade: 'V', tendencia: dados.tensao_l1_l2_tendencia },
      { id: 'tensao-l2-n', titulo: 'L2-N', tooltip: 'Tensão RMS medida diretamente pelo medidor nessa fase, em relação ao neutro.', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.tensao_l2_n'), 1), unidade: 'V', tendencia: dados.tensao_l2_n_tendencia },
      { id: 'tensao-l2-l3', titulo: 'L2-L3', tooltip: 'Tensão de linha, medida entre as fases L2 e L3, sem passar pelo neutro.', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.tensao_l2_l3'), 0), unidade: 'V', tendencia: dados.tensao_l2_l3_tendencia },
      { id: 'tensao-l3-n', titulo: 'L3-N', tooltip: 'Tensão RMS medida diretamente pelo medidor nessa fase, em relação ao neutro.', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.tensao_l3_n'), 1), unidade: 'V', tendencia: dados.tensao_l3_n_tendencia },
      { id: 'tensao-l3-l1', titulo: 'L3-L1', tooltip: 'Tensão de linha, medida entre as fases L3 e L1, sem passar pelo neutro.', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.tensao_l3_l1'), 0), unidade: 'V', tendencia: dados.tensao_l3_l1_tendencia },
    ], { id: 'tensao', label: 'Desequilíbrio de tensão', pctTexto: valorFormatado(dados.diag.diag_desbal_tensao_pct, 1) + '% (limite 3,0%)' }, dados.tensao_alerta)

    containerDominio.innerHTML += cardDominio('bg-yellow', 'Corrente', [
      { id: 'corrente-trifasica', titulo: 'Trifásica', tooltip: 'Calculada pelo medidor a partir da potência aparente total: I = S / (V × √3) — não é a média simples de L1, L2 e L3.', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.corrente_trifasica'), 1), unidade: 'A', tendencia: dados.corrente_tendencia },
      { id: 'corrente-l1', titulo: 'L1', tooltip: 'Corrente RMS medida diretamente pelo medidor nessa fase.', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.corrente_l1'), 1), unidade: 'A', tendencia: dados.corrente_l1_tendencia },
      { id: 'corrente-l2', titulo: 'L2', tooltip: 'Corrente RMS medida diretamente pelo medidor nessa fase.', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.corrente_l2'), 1), unidade: 'A', tendencia: dados.corrente_l2_tendencia },
      { id: 'corrente-l3', titulo: 'L3', tooltip: 'Corrente RMS medida diretamente pelo medidor nessa fase.', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.corrente_l3'), 1), unidade: 'A', tendencia: dados.corrente_l3_tendencia },
    ], { id: 'corrente', label: 'Desequilíbrio de corrente', pctTexto: valorFormatado(dados.diag.diag_desbal_corrente_pct, 1) + '% (limite 15,0%)' }, dados.corrente_alerta)

    var kva = function (valorBase) { return valorBase != null ? valorBase / 1000 : null }

    containerDominio.innerHTML += cardDominio('bg-green', 'Potência', [
      { id: 'potencia-ativa', titulo: 'Ativa (trifásica)', tooltip: 'Soma da potência ativa das 3 fases medida pelo equipamento: P = P1 + P2 + P3.', valorTexto: valorFormatado(dados.potencia_kw, 1), unidade: 'kW', tendencia: dados.potencia_tendencia },
      { id: 'potencia-reativa', titulo: 'Reativa (trifásica)', tooltip: 'Soma da potência reativa das 3 fases medida pelo equipamento: Q = Q1 + Q2 + Q3.', valorTexto: valorFormatado(kva(valorAninhado(dados, 'leitura.potencia_reativa_trifasica')), 2), unidade: 'kVAr', tendencia: dados.potencia_reativa_trifasica_tendencia },
      { id: 'potencia-aparente', titulo: 'Aparente (trifásica)', tooltip: 'Calculada pelo medidor a partir da potência ativa e reativa: S = √(P² + Q²).', valorTexto: valorFormatado(kva(valorAninhado(dados, 'leitura.potencia_aparente_trifasica')), 2), unidade: 'kVA', tendencia: dados.potencia_aparente_trifasica_tendencia },
      { id: 'potencia-fp', titulo: 'Fator de potência', tooltip: 'FP = Potência Ativa / Potência Aparente, calculado sobre os totais trifásicos (FP = P / S).', valorTexto: valorFormatado(valorAninhado(dados, 'leitura.fator_potencia_trifasico'), 3), unidade: '', tendencia: dados.fp_tendencia },
      { id: 'potencia-aparente-l1', titulo: 'Aparente L1', tooltip: 'Potência aparente medida diretamente pelo medidor nessa fase.', valorTexto: valorFormatado(kva(valorAninhado(dados, 'leitura.potencia_aparente_l1')), 2), unidade: 'kVA', tendencia: dados.potencia_aparente_l1_tendencia },
      { id: 'potencia-aparente-l2', titulo: 'Aparente L2', tooltip: 'Potência aparente medida diretamente pelo medidor nessa fase.', valorTexto: valorFormatado(kva(valorAninhado(dados, 'leitura.potencia_aparente_l2')), 2), unidade: 'kVA', tendencia: dados.potencia_aparente_l2_tendencia },
      { id: 'potencia-aparente-l3', titulo: 'Aparente L3', tooltip: 'Potência aparente medida diretamente pelo medidor nessa fase.', valorTexto: valorFormatado(kva(valorAninhado(dados, 'leitura.potencia_aparente_l3')), 2), unidade: 'kVA', tendencia: dados.potencia_aparente_l3_tendencia },
    ], { id: 'carregamento-transformador', label: 'Carregamento do transformador', pctTexto: valorFormatado(dados.diag.diag_carregamento_transformador_pct, 1) + '%' }, dados.potencia_alerta)

    var demandaAtivaTexto = valorFormatado(valorAninhado(dados, 'energia.demanda_ativa'), 1) + ' / ' + valorFormatado(valorAninhado(dados, 'energia.demanda_ativa_maxima'), 1)
    var demandaAparenteTexto = valorFormatado(valorAninhado(dados, 'energia.demanda_aparente'), 1) + ' / ' + valorFormatado(valorAninhado(dados, 'energia.demanda_aparente_maxima'), 1)
    containerDominio.innerHTML += cardDominio('bg-cyan', 'Energia &amp; Demanda', [
      { id: 'energia-ativa', titulo: 'Energia ativa +', tooltip: 'Registrador de energia ativa acumulada do medidor, lido a cada 5 minutos.', valorTexto: valorFormatado(valorAninhado(dados, 'energia.energia_ativa_positiva'), 0), unidade: 'kWh', tendencia: dados.energia_ativa_positiva_tendencia },
      { id: 'energia-reativa', titulo: 'Energia reativa +', tooltip: 'Registrador de energia reativa acumulada do medidor, lido a cada 5 minutos.', valorTexto: valorFormatado(valorAninhado(dados, 'energia.energia_reativa_positiva'), 0), unidade: 'kVArh', tendencia: dados.energia_reativa_positiva_tendencia },
      { id: 'demanda-ativa', titulo: 'Demanda ativa (atual / máx.)', tooltip: 'Média de potência ativa calculada pelo medidor num intervalo de integração configurável (janela deslizante) -- não é um valor instantâneo.', valorTexto: demandaAtivaTexto, unidade: 'kW', tendencia: dados.demanda_ativa_tendencia },
      { id: 'demanda-aparente', titulo: 'Demanda aparente (atual / máx.)', tooltip: 'Média de potência aparente calculada pelo medidor num intervalo de integração configurável (janela deslizante) -- não é um valor instantâneo.', valorTexto: demandaAparenteTexto, unidade: 'kVA', tendencia: dados.demanda_aparente_tendencia },
    ], null, null)

    // histogramas + barras de progresso -- só depois de tudo já estar
    // no DOM (innerHTML += acima recria os nós, ids novos precisam
    // existir antes do ApexCharts/querySelector encontrar).
    montarMiniChart('bar', 'hist-tensao-l1-n', dados.tensao_l1_n_hist, 'V', 1)
    montarMiniChart('bar', 'hist-tensao-l1-l2', dados.tensao_l1_l2_hist, 'V', 0)
    montarMiniChart('bar', 'hist-tensao-l2-n', dados.tensao_l2_n_hist, 'V', 1)
    montarMiniChart('bar', 'hist-tensao-l2-l3', dados.tensao_l2_l3_hist, 'V', 0)
    montarMiniChart('bar', 'hist-tensao-l3-n', dados.tensao_l3_n_hist, 'V', 1)
    montarMiniChart('bar', 'hist-tensao-l3-l1', dados.tensao_l3_l1_hist, 'V', 0)
    montarMiniChart('bar', 'hist-corrente-trifasica', dados.corrente_sparkline, 'A', 1)
    montarMiniChart('bar', 'hist-corrente-l1', dados.corrente_l1_hist, 'A', 1)
    montarMiniChart('bar', 'hist-corrente-l2', dados.corrente_l2_hist, 'A', 1)
    montarMiniChart('bar', 'hist-corrente-l3', dados.corrente_l3_hist, 'A', 1)
    montarMiniChart('bar', 'hist-potencia-ativa', dados.potencia_sparkline, 'kW', 1)
    montarMiniChart('bar', 'hist-potencia-reativa', dados.potencia_reativa_trifasica_hist, 'VAr', 1)
    montarMiniChart('bar', 'hist-potencia-aparente', dados.potencia_aparente_trifasica_hist, 'VA', 1)
    montarMiniChart('bar', 'hist-potencia-aparente-l1', dados.potencia_aparente_l1_hist, 'kVA', 2)
    montarMiniChart('bar', 'hist-potencia-aparente-l2', dados.potencia_aparente_l2_hist, 'kVA', 2)
    montarMiniChart('bar', 'hist-potencia-aparente-l3', dados.potencia_aparente_l3_hist, 'kVA', 2)
    montarMiniChart('bar', 'hist-potencia-fp', dados.fp_sparkline, '', 3)
    montarMiniChart('bar', 'hist-energia-ativa', dados.energia_ativa_positiva_hist, 'kWh', 0)
    montarMiniChart('bar', 'hist-energia-reativa', dados.energia_reativa_positiva_hist, 'kVArh', 0)
    montarMiniChart('bar', 'hist-demanda-ativa', dados.demanda_ativa_hist, 'kW', 1)
    montarMiniChart('bar', 'hist-demanda-aparente', dados.demanda_aparente_hist, 'kVA', 1)

    var pctTensao = dados.diag.diag_desbal_tensao_pct || 0
    var pctCorrente = dados.diag.diag_desbal_corrente_pct || 0
    var pctCarregamento = dados.diag.diag_carregamento_transformador_pct || 0
    document.getElementById('progress-tensao').style.width = pctTensao.toFixed(0) + '%'
    document.getElementById('progress-corrente').style.width = pctCorrente.toFixed(0) + '%'
    document.getElementById('progress-carregamento-transformador').style.width = pctCarregamento.toFixed(0) + '%'

    // -- Série temporal --
    var selectCampo = document.getElementById('serie-campo')
    dados.campos_serie_temporal.forEach(function (par) {
      var opt = document.createElement('option')
      opt.value = par[0]
      opt.textContent = par[1]
      selectCampo.appendChild(opt)
    })

    document.getElementById('carregando').hidden = true
    document.getElementById('conteudo').hidden = false
    iniciarSerieTemporal()
  })
  .catch(function (erro) {
    document.getElementById('carregando').textContent = 'Erro ao carregar: ' + erro.message
  })

// mesma lógica de static/js/serie-temporal.js (dashboard interno) --
// só carrega/renderiza quando o usuário escolhe uma grandeza.
function iniciarSerieTemporal() {
  var container = document.getElementById('chart-serie-temporal')
  var selectCampo = document.getElementById('serie-campo')
  var botoesPeriodo = document.querySelectorAll('#serie-periodos [data-periodo]')
  var periodoAtual = '1h'
  var chart = null

  function temaAtual() {
    return document.documentElement.getAttribute('data-bs-theme') === 'dark' ? 'dark' : 'light'
  }

  // cancela a requisição anterior ao trocar período/grandeza (senão a
  // mais lenta, ex: 30d, chegava por último e ficava na tela).
  var controle = null
  var aviso = document.createElement('div')
  aviso.className = 'text-danger small mb-2'
  aviso.setAttribute('role', 'alert')
  aviso.hidden = true
  container.before(aviso)

  function desenhar(dados) {
    var animar = dados.pontos.length <= 1000
    var series = [{ name: dados.label, data: dados.pontos }]
    var yaxis = { title: { text: dados.unidade }, labels: { formatter: function (v) { return v.toFixed(2) } } }
    var tooltip = {
      x: { format: 'dd/MM/yy HH:mm' },
      y: { formatter: function (v) { return v.toFixed(2) + (dados.unidade ? ' ' + dados.unidade : '') } },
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
      // x em epoch ms -- eixo "category" travava o navegador em 30d.
      xaxis: { type: 'datetime', labels: { datetimeUTC: false } },
      yaxis: yaxis,
      tooltip: tooltip,
      colors: ['var(--tblr-primary)'],
      noData: { text: 'Sem dados nesse período' },
    })
    chart.render()
  }

  function carregar() {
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
    apiFetch('/api/v1/medidores/' + encodeURIComponent(medidorId) + '/serie/?campo=' + encodeURIComponent(selectCampo.value) + '&periodo=' + periodoAtual, { signal: controle.signal })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status)
        return r.json()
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

  new MutationObserver(function () {
    if (chart) chart.updateOptions({ theme: { mode: temaAtual() } })
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-bs-theme'] })
}
