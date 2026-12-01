from unittest import TestCase

from apps.monitoramento.modbus.kron import codificar_float_kron, decodificar_campos
from apps.monitoramento.modbus.multk2 import CAMPOS_INSTANTANEAS


# ponytail: mesma correção das Tasks 5-6 -- funções soltas viradas métodos
# de TestCase pra serem descobertas pelo runner do Django.
class DecodificadorMultk2Tests(TestCase):
    def test_multk2_tem_31_campos(self):
        self.assertEqual(len(CAMPOS_INSTANTANEAS), 31)

    def test_multk2_inclui_campos_que_ikron03_reserva(self):
        nomes = {campo for campo, _offset, _unidade in CAMPOS_INSTANTANEAS}
        self.assertIn("corrente_neutro", nomes)
        self.assertIn("frequencia_l2", nomes)
        self.assertIn("frequencia_l3", nomes)

    def test_multk2_decodifica_corrente_neutro(self):
        regs = [0] * 64
        hi, lo = codificar_float_kron(1.5)
        regs[16], regs[17] = hi, lo

        resultado = decodificar_campos(regs, CAMPOS_INSTANTANEAS)

        self.assertEqual(resultado["corrente_neutro"], (1.5, "Aca"))
