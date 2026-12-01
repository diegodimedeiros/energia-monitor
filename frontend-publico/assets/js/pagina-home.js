// Script da página home.html (antes inline no HTML; movido para cá para a
// CSP poder proibir script inline -- ver frontend-publico/_headers).
exigirLogin()
document.getElementById('botao-sair').addEventListener('click', sair)
montarNavbarLinks('home')

var BADGE_ESTADO = {
  ok: ['bg-success-lt', 'OK'],
  atencao: ['bg-warning-lt', 'Atenção'],
  problema: ['bg-danger-lt', 'Problema'],
  sem_dados: ['bg-secondary-lt', 'Sem dados'],
}

apiFetch('/api/v1/home/')
  .then(function (r) { return r.json() })
  .then(function (dados) {
    document.getElementById('total-medidores').textContent = dados.total_medidores
    document.getElementById('total-alertas').textContent = dados.eventos_ativos.length
    if (dados.criticos_ativos > 0) {
      document.getElementById('total-alertas').className = 'h1 mb-0 text-danger'
      document.getElementById('total-criticos').textContent = dados.criticos_ativos + ' crítico' + (dados.criticos_ativos > 1 ? 's' : '')
    } else if (dados.eventos_ativos.length > 0) {
      document.getElementById('total-alertas').className = 'h1 mb-0 text-warning'
    } else {
      document.getElementById('total-alertas').className = 'h1 mb-0 text-success'
    }

    var estado = BADGE_ESTADO[dados.estado_frota] || BADGE_ESTADO.sem_dados
    var badge = document.getElementById('badge-estado-frota')
    badge.className = 'badge badge-status-lg ' + estado[0]
    badge.textContent = estado[1]

    var tabela = document.getElementById('tabela-medidores')
    dados.medidores.forEach(function (m) {
      var est = BADGE_ESTADO[m.estado] || BADGE_ESTADO.sem_dados
      var alertasHtml = m.alertas_ativos
        ? '<span class="badge bg-danger-lt">' + Number(m.alertas_ativos) + ' ativo' + (m.alertas_ativos > 1 ? 's' : '') + '</span>'
        : '<span class="text-secondary small">nenhum</span>'
      var tr = document.createElement('tr')
      tr.innerHTML =
        '<td><span class="badge ' + est[0] + '">' + est[1] + '</span></td>' +
        '<td><div class="fw-medium">' + escapeHtml(m.nome_local) + '</div><div class="text-secondary small">' + escapeHtml(m.tipo) + ' — ' + escapeHtml(m.medidor_id) + '</div></td>' +
        '<td class="text-secondary">' + (m.potencia_w != null ? (m.potencia_w / 1000).toFixed(2) + ' kW' : '—') + '</td>' +
        '<td>' + alertasHtml + '</td>' +
        '<td class="text-secondary text-nowrap">' + (m.atualizado_em ? 'há ' + tempoRelativo(m.atualizado_em) : 'sem leitura ainda') + '</td>' +
        '<td class="w-1 text-nowrap"><a href="dashboard.html?medidor=' + escapeHtml(encodeURIComponent(m.medidor_id)) + '" class="btn btn-sm">Abrir dashboard</a></td>'
      tabela.appendChild(tr)
    })

    document.getElementById('consumo-total').textContent =
      dados.potencia_total_kw != null ? dados.potencia_total_kw.toFixed(2) + ' kW' : '--'
    if (dados.consumo_sparkline && dados.consumo_sparkline.length > 1) {
      new ApexCharts(document.getElementById('sparkline-consumo'), {
        chart: { type: 'line', height: 40, sparkline: { enabled: true } },
        series: [{ data: dados.consumo_sparkline }],
        colors: ['var(--tblr-primary)'],
        stroke: { curve: 'smooth', width: 2 },
        tooltip: { y: { formatter: function (v) { return v.toFixed(2) + ' kW' } } },
      }).render()
    }

    var tabelaAlertas = document.getElementById('tabela-alertas')
    if (dados.eventos_ativos.length === 0) {
      tabelaAlertas.innerHTML = '<tr><td class="text-secondary">Nenhum alerta ativo no momento.</td></tr>'
    }
    dados.eventos_ativos.forEach(function (e) {
      var cor = e.severidade === 'critica' ? 'bg-red' : e.severidade === 'precaria' ? 'bg-yellow' : 'bg-blue'
      var tr = document.createElement('tr')
      tr.innerHTML =
        '<td class="w-1"><span class="status-dot ' + cor + ' d-inline-block"></span></td>' +
        '<td class="text-secondary">' + escapeHtml(e.medidor_nome) + '</td>' +
        '<td>' + escapeHtml(e.mensagem) + '</td>' +
        '<td class="text-secondary text-nowrap">' + new Date(e.timestamp_inicio).toLocaleString('pt-BR') + '</td>'
      tabelaAlertas.appendChild(tr)
    })

    document.getElementById('carregando').hidden = true
    document.getElementById('conteudo').hidden = false
  })
  .catch(function (erro) {
    document.getElementById('carregando').textContent = 'Erro ao carregar: ' + erro.message
  })
