"""Decodificador específico do KRON iKron-03 (grandezas instantâneas).

Offsets relativos ao registro 30003 (endereço pymodbus 2), conforme
"Protocolo MODBUS - Ikron 03", Revisão 1.2 (Dezembro/2020). Os offsets 16,
26, 28 e 30 são "reservado / uso futuro" nesse documento — diferente do
Mult-K Série 2, que usa esses mesmos offsets para corrente de neutro e
frequência das fases B/C (ver modbus/multk2.py).
"""
from apps.monitoramento.modbus.kron import decodificar_campos

ENDERECO_INSTANTANEAS = 2

CAMPOS_INSTANTANEAS: list[tuple[str, int, str | None]] = [
    ("tensao_trifasica", 0, "Vca"),
    ("tensao_l1_l2", 2, "Vca"),
    ("tensao_l2_l3", 4, "Vca"),
    ("tensao_l3_l1", 6, "Vca"),
    ("tensao_l1_n", 8, "Vca"),
    ("tensao_l2_n", 10, "Vca"),
    ("tensao_l3_n", 12, "Vca"),
    ("corrente_trifasica", 14, "Aca"),
    ("corrente_l1", 18, "Aca"),
    ("corrente_l2", 20, "Aca"),
    ("corrente_l3", 22, "Aca"),
    ("frequencia", 24, "Hz"),
    ("potencia_ativa_trifasica", 32, "W"),
    ("potencia_ativa_l1", 34, "W"),
    ("potencia_ativa_l2", 36, "W"),
    ("potencia_ativa_l3", 38, "W"),
    ("potencia_reativa_trifasica", 40, "VAr"),
    ("potencia_reativa_l1", 42, "VAr"),
    ("potencia_reativa_l2", 44, "VAr"),
    ("potencia_reativa_l3", 46, "VAr"),
    ("potencia_aparente_trifasica", 48, "VA"),
    ("potencia_aparente_l1", 50, "VA"),
    ("potencia_aparente_l2", 52, "VA"),
    ("potencia_aparente_l3", 54, "VA"),
    ("fator_potencia_trifasico", 56, None),
    ("fator_potencia_l1", 58, None),
    ("fator_potencia_l2", 60, None),
    ("fator_potencia_l3", 62, None),
]


def ler_instantaneas_ikron03(client, slave_id: int) -> dict[str, tuple[float, str | None]]:
    resultado = client.read_input_registers(
        address=ENDERECO_INSTANTANEAS, count=64, slave=slave_id
    )
    # ver comentário equivalente em modbus/kron.py -- pymodbus devolve um
    # objeto de exceção em vez de levantar quando o slave responde com erro.
    if resultado.isError():
        raise resultado
    return decodificar_campos(resultado.registers, CAMPOS_INSTANTANEAS)
