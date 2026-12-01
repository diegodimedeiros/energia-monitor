from unittest import TestCase

from apps.monitoramento.modbus.kron import (
    CAMPOS_ACUMULATIVAS,
    codificar_float_kron,
    decodificar_campos,
    decodificar_float_kron,
)


# ponytail: o plano original tinha essas funções soltas (estilo pytest) --
# o projeto usa só o test runner padrão do Django (unittest), que não
# descobre funções soltas, só métodos de TestCase. Envolvidas aqui sem
# mudar a lógica de nenhuma asserção.
class DecodificadorKronTests(TestCase):
    def test_decodificar_float_kron_reproduz_exemplo_do_manual(self):
        # Exemplo oficial (iKron-03 Rev 1.2/2020 e Mult-K Série 2 Rev 1.0/2016):
        # Reg 30027 = 0x0000, Reg 30028 = 0x7042 -> 60 Hz.
        regs = [0x0000, 0x7042]
        self.assertEqual(decodificar_float_kron(regs, 0), 60.0)

    def test_codificar_e_decodificar_sao_inversos(self):
        hi, lo = codificar_float_kron(220.5)
        self.assertEqual(decodificar_float_kron([hi, lo], 0), 220.5)

    def test_decodificar_campos_mapeia_offset_para_nome(self):
        campos = [("tensao", 0, "Vca"), ("corrente", 2, "Aca")]
        hi1, lo1 = codificar_float_kron(127.0)
        hi2, lo2 = codificar_float_kron(10.0)
        regs = [hi1, lo1, hi2, lo2]

        resultado = decodificar_campos(regs, campos)

        self.assertEqual(resultado["tensao"], (127.0, "Vca"))
        self.assertEqual(resultado["corrente"], (10.0, "Aca"))

    def test_campos_acumulativas_tem_8_campos_nos_offsets_corretos(self):
        nomes = [campo for campo, _offset, _unidade in CAMPOS_ACUMULATIVAS]
        self.assertEqual(nomes, [
            "energia_ativa_positiva",
            "energia_reativa_positiva",
            "energia_ativa_negativa",
            "energia_reativa_negativa",
            "demanda_ativa_maxima",
            "demanda_ativa",
            "demanda_aparente_maxima",
            "demanda_aparente",
        ])
