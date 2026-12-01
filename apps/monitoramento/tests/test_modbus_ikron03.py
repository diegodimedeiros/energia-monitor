from unittest import TestCase

from apps.monitoramento.modbus.ikron03 import CAMPOS_INSTANTANEAS
from apps.monitoramento.modbus.kron import codificar_float_kron, decodificar_campos


# ponytail: mesma correção da Task 5 -- funções soltas do plano viradas
# métodos de TestCase pra serem descobertas pelo runner do Django.
class DecodificadorIkron03Tests(TestCase):
    def test_ikron03_tem_28_campos(self):
        self.assertEqual(len(CAMPOS_INSTANTANEAS), 28)

    def test_ikron03_pula_offsets_reservados(self):
        offsets = {offset for _campo, offset, _unidade in CAMPOS_INSTANTANEAS}
        self.assertNotIn(16, offsets)  # corrente de neutro (reservado no iKron-03)
        self.assertNotIn(26, offsets)  # frequência L2 (reservado no iKron-03)
        self.assertNotIn(28, offsets)  # frequência L3 (reservado no iKron-03)
        self.assertNotIn(30, offsets)  # reservado nos dois protocolos

    def test_ikron03_decodifica_frequencia_correta(self):
        regs = [0] * 64
        hi, lo = codificar_float_kron(60.0)
        regs[24], regs[25] = hi, lo

        resultado = decodificar_campos(regs, CAMPOS_INSTANTANEAS)

        self.assertEqual(resultado["frequencia"], (60.0, "Hz"))
