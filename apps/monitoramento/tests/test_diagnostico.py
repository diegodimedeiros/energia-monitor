from django.test import SimpleTestCase, TestCase

from apps.medidores.models import LimiteDiagnostico, Medidor
from apps.monitoramento.diagnostico import ANOMALIAS, avaliar, carregar_limites, detalhar_alerta


def _leituras(**kv):
    return {c: (float(v), None) for c, v in kv.items()}


def _saudavel(**over):
    base = dict(
        tensao_l1_n=220, tensao_l2_n=220, tensao_l3_n=220,
        corrente_l1=79, corrente_l2=78, corrente_l3=80,
        frequencia=60.0, fator_potencia_trifasico=0.99,
        potencia_ativa_trifasica=50000,
    )
    base.update(over)
    return _leituras(**base)


class AvaliarTests(TestCase):
    def test_sistema_saudavel_sem_anomalia(self):
        diag, criticas, precarias = avaliar(_saudavel())
        self.assertEqual(criticas, [])
        self.assertEqual(precarias, [])
        self.assertEqual(diag["diag_severidade"][0], 0.0)

    def test_desbalanceamento_corrente_do_piloto_e_critico(self):
        diag, criticas, _ = avaliar(_saudavel(
            corrente_l1=79, corrente_l2=61, corrente_l3=95,
        ))
        self.assertIn("desbalanceamento_corrente", criticas)
        self.assertGreater(diag["diag_desbal_corrente_pct"][0], 15)
        self.assertEqual(diag["diag_desbalanceamento_corrente"][0], 2.0)
        self.assertEqual(diag["diag_severidade"][0], 2.0)
        self.assertEqual(diag["diag_desbal_corrente_fase"][0], "L2")
        self.assertEqual(diag["diag_desbal_corrente_valor"], (61.0, "A"))

    def test_tensao_202_a_231_e_adequada(self):
        _, criticas, precarias = avaliar(_saudavel(tensao_l1_n=222, tensao_l2_n=218, tensao_l3_n=220))
        self.assertEqual(criticas, [])
        self.assertEqual(precarias, [])

    def test_subtensao_195_e_precaria(self):
        diag, criticas, precarias = avaliar(_saudavel(tensao_l1_n=195, tensao_l2_n=220, tensao_l3_n=220))
        self.assertIn("subtensao", precarias)
        self.assertNotIn("subtensao", criticas)
        self.assertEqual(diag["diag_subtensao"][0], 1.0)

    def test_subtensao_185_e_critica(self):
        _, criticas, _ = avaliar(_saudavel(tensao_l1_n=185, tensao_l2_n=220, tensao_l3_n=220))
        self.assertIn("subtensao", criticas)

    def test_sobretensao_232_e_precaria_236_e_critica(self):
        _, c1, p1 = avaliar(_saudavel(tensao_l1_n=232, tensao_l2_n=220, tensao_l3_n=220))
        self.assertIn("sobretensao", p1)
        _, c2, p2 = avaliar(_saudavel(tensao_l1_n=236, tensao_l2_n=220, tensao_l3_n=220))
        self.assertIn("sobretensao", c2)

    def test_falta_de_1_fase_e_parcial_nao_falta_fase_total(self):
        # antes de separar os dois códigos, 1 fase caída já marcava
        # "falta_fase" (interrupção total) -- errado, item 2 do pedido do
        # cliente: só as 3 juntas é que são "interrupção total".
        _, criticas, _ = avaliar(_saudavel(tensao_l1_n=90))
        self.assertIn("falta_fase_parcial", criticas)
        self.assertNotIn("falta_fase", criticas)

    def test_frequencia_precaria_e_critica(self):
        _, _, p = avaliar(_saudavel(frequencia=59.7))
        self.assertIn("frequencia_fora_faixa", p)
        _, c, _ = avaliar(_saudavel(frequencia=57.0))
        self.assertIn("frequencia_fora_faixa", c)

    def test_fp_baixo_e_critico(self):
        _, criticas, _ = avaliar(_saudavel(fator_potencia_trifasico=0.85))
        self.assertIn("fp_baixo", criticas)

    def test_fluxo_reverso(self):
        _, criticas, _ = avaliar(_saudavel(potencia_ativa_trifasica=-1200))
        self.assertIn("fluxo_reverso", criticas)

    def test_desequilibrio_tensao_acima_de_3pct(self):
        diag, criticas, _ = avaliar(_saudavel(tensao_l1_n=200, tensao_l2_n=228, tensao_l3_n=228))
        self.assertIn("desbalanceamento_tensao", criticas)
        self.assertEqual(diag["diag_desbal_tensao_fase"][0], "L1")
        self.assertEqual(diag["diag_desbal_tensao_valor"], (200.0, "V"))

    def test_limite_sobrescrito_por_medidor(self):
        leituras = _saudavel(corrente_l1=79, corrente_l2=61, corrente_l3=95)
        _, criticas, _ = avaliar(leituras, {"desbal_corrente_max_pct": 30.0})
        self.assertNotIn("desbalanceamento_corrente", criticas)

    def test_sobrecorrente_so_avalia_se_nominal_definida(self):
        leituras = _saudavel(corrente_trifasica=120)
        _, sem, _ = avaliar(leituras)
        self.assertNotIn("sobrecorrente", sem)
        _, com, _ = avaliar(leituras, {"corrente_nominal_a": 100.0})
        self.assertIn("sobrecorrente", com)

    def test_sobrecorrente_informa_fases_afetadas(self):
        leituras = _saudavel(corrente_l1=150, corrente_l2=78, corrente_l3=80)
        diag, criticas, _ = avaliar(leituras, {"corrente_nominal_a": 100.0})
        self.assertIn("sobrecorrente", criticas)
        self.assertEqual(diag["diag_sobrecorrente_fases"][0], "L1")

    def test_falta_de_1_fase_e_falta_fase_parcial_nao_falta_fase_total(self):
        diag, criticas, _ = avaliar(_saudavel(tensao_l1_n=10, tensao_l2_n=220, tensao_l3_n=220))
        self.assertIn("falta_fase_parcial", criticas)
        self.assertNotIn("falta_fase", criticas)
        self.assertEqual(diag["diag_falta_fase_fases"][0], "L1")

    def test_falta_das_3_fases_e_falta_fase_total_nao_parcial(self):
        _, criticas, _ = avaliar(_saudavel(tensao_l1_n=5, tensao_l2_n=5, tensao_l3_n=5))
        self.assertIn("falta_fase", criticas)
        self.assertNotIn("falta_fase_parcial", criticas)

    def test_carregamento_transformador_so_avalia_se_kva_definido(self):
        leituras = _saudavel(potencia_aparente_trifasica=200000)
        _, sem, _ = avaliar(leituras)
        self.assertNotIn("carregamento_transformador", sem)

    def test_carregamento_transformador_50pct_e_precaria(self):
        leituras = _saudavel(potencia_aparente_trifasica=160000)  # 160kVA / 300kVA = 53%
        diag, _, precarias = avaliar(leituras, {"transformador_kva_nominal": 300.0})
        self.assertIn("carregamento_transformador", precarias)
        self.assertAlmostEqual(diag["diag_carregamento_transformador_pct"][0], 53.3, places=1)

    def test_carregamento_transformador_70pct_e_critica(self):
        leituras = _saudavel(potencia_aparente_trifasica=220000)  # 220kVA / 300kVA = 73%
        _, criticas, _ = avaliar(leituras, {"transformador_kva_nominal": 300.0})
        self.assertIn("carregamento_transformador", criticas)

    def test_carregamento_transformador_usa_pior_entre_total_e_fase(self):
        # total bem abaixo de 50%, mas 1 fase sozinha já passa de 70%
        leituras = _saudavel(
            potencia_aparente_trifasica=90000,
            potencia_aparente_l1=220000, potencia_aparente_l2=30000, potencia_aparente_l3=30000,
        )
        _, criticas, _ = avaliar(leituras, {"transformador_kva_nominal": 300.0})
        self.assertIn("carregamento_transformador", criticas)

    def test_grava_severidade_de_todas_as_flags(self):
        diag, _, _ = avaliar(_saudavel())
        for nome in ANOMALIAS:
            self.assertEqual(diag[f"diag_{nome}"][0], 0.0)
        self.assertEqual(len(ANOMALIAS), 11)


class CarregarLimitesTests(TestCase):
    def test_sem_override_retorna_none(self):
        self.assertIsNone(carregar_limites("nao-cadastrado"))

    def test_com_override_retorna_dict(self):
        medidor = Medidor.objects.create(
            medidor_id="qgbt-geral", tipo="ikron03", nome_local="QGBT",
            gateway_ip="127.0.0.1", gateway_porta=5020, slave_id=1,
        )
        LimiteDiagnostico.objects.create(medidor=medidor, desbal_corrente_max_pct=30.0)

        limites = carregar_limites("qgbt-geral")

        self.assertEqual(limites["desbal_corrente_max_pct"], 30.0)
        self.assertEqual(limites["tensao_nominal_fn"], 220.0)


class DetalharAlertaTests(SimpleTestCase):
    def _l(self, **campos):
        return {c: (v, None) for c, v in campos.items()}

    def test_subtensao_diz_fase_valor_e_limite(self):
        txt = detalhar_alerta("subtensao", self._l(tensao_l1_n=220.0, tensao_l2_n=189.4, tensao_l3_n=221.0))
        self.assertEqual(txt, "Fase L2 189,4 V (mínimo 202,4 V). Demais: L1 220,0 V | L3 221,0 V")

    def test_desbalanceamento_mostra_as_3_fases_media_e_desvio(self):
        txt = detalhar_alerta("desbalanceamento_corrente", self._l(corrente_l1=90.0, corrente_l2=90.0, corrente_l3=135.0))
        self.assertEqual(
            txt, "L1 90,0 A | L2 90,0 A | L3 135,0 A. Média 105,0 A. Maior desvio: L3 (28,6% da média; limite 15,0%)")

    def test_falta_fase_parcial_lista_fase(self):
        txt = detalhar_alerta("falta_fase_parcial", self._l(tensao_l1_n=220.0, tensao_l2_n=5.0, tensao_l3_n=220.0))
        self.assertTrue(txt.startswith("Sem tensão. Fase L2 5,0 V"))

    def test_codigo_sem_detalhe_devolve_vazio(self):
        self.assertEqual(detalhar_alerta("desconhecido", {}), "")
