"""Decodificador específico do KRON Mult-K Série 2 (grandezas instantâneas).

Mesmo bloco de registros do iKron-03 (30003-30066), mas com corrente de
neutro e frequência das fases B/C preenchidas de verdade (offsets 16, 26 e
28) em vez de reservadas — ver "Protocolo MODBUS - Mult-K Serie 2",
Revisão 1.0 (Junho/2016).
"""
from apps.monitoramento.modbus.ikron03 import CAMPOS_INSTANTANEAS as _CAMPOS_BASE
from apps.monitoramento.modbus.kron import decodificar_campos

ENDERECO_INSTANTANEAS = 2

CAMPOS_INSTANTANEAS: list[tuple[str, int, str | None]] = sorted(
    _CAMPOS_BASE
    + [
        ("corrente_neutro", 16, "Aca"),
        ("frequencia_l2", 26, "Hz"),
        ("frequencia_l3", 28, "Hz"),
    ],
    key=lambda campo: campo[1],
)


def ler_instantaneas_multk2(client, slave_id: int) -> dict[str, tuple[float, str | None]]:
    resultado = client.read_input_registers(
        address=ENDERECO_INSTANTANEAS, count=64, slave=slave_id
    )
    # ver comentário equivalente em modbus/kron.py -- pymodbus devolve um
    # objeto de exceção em vez de levantar quando o slave responde com erro.
    if resultado.isError():
        raise resultado
    return decodificar_campos(resultado.registers, CAMPOS_INSTANTANEAS)
