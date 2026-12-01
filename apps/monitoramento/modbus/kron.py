"""Utilidades compartilhadas pelos protocolos Modbus da KRON (iKron-03 e
Mult-K Série 2).

Ambos os dispositivos usam a mesma sequência de bytes "padrão KRON" para os
floats IEEE754 (holding register 42901 = F2,F1,F0,EXP) e o mesmo registro de
código de erro (input register 33901). O exemplo oficial dos dois manuais
prova que a leitura ingênua big-endian não funciona: os registros
(0x0000, 0x7042) para a frequência devem virar 60.0, e só o byte-order
invertido reproduz esse valor.
"""
import struct

ENDERECO_ACUMULATIVAS = 200
ENDERECO_CODIGO_ERRO = 3900

CAMPOS_ACUMULATIVAS: list[tuple[str, int, str]] = [
    ("energia_ativa_positiva", 0, "kWh"),
    ("energia_reativa_positiva", 2, "kVArh"),
    ("energia_ativa_negativa", 4, "kWh"),
    ("energia_reativa_negativa", 6, "kVArh"),
    ("demanda_ativa_maxima", 8, "kW"),
    ("demanda_ativa", 10, "kW"),
    ("demanda_aparente_maxima", 12, "kVA"),
    ("demanda_aparente", 14, "kVA"),
]


def decodificar_float_kron(regs: list[int], offset: int) -> float:
    hi, lo = regs[offset], regs[offset + 1]
    raw = struct.pack(">HH", hi, lo)
    return struct.unpack("<f", raw)[0]


def codificar_float_kron(valor: float) -> tuple[int, int]:
    """Inverso de decodificar_float_kron — usado só em testes."""
    raw = struct.pack("<f", valor)
    hi, lo = struct.unpack(">HH", raw)
    return hi, lo


def decodificar_campos(
    regs: list[int], campos: list[tuple[str, int, str | None]]
) -> dict[str, tuple[float, str | None]]:
    return {
        campo: (decodificar_float_kron(regs, offset), unidade)
        for campo, offset, unidade in campos
    }


def ler_acumulativas(client, slave_id: int) -> dict[str, tuple[float, str | None]]:
    resultado = client.read_input_registers(
        address=ENDERECO_ACUMULATIVAS, count=16, slave=slave_id
    )
    # pymodbus devolve um objeto de exceção (ex: ModbusIOException) em vez de
    # levantar, quando o slave responde com erro/timeout -- sem checar
    # isError() aqui, `.registers` explode com AttributeError em vez de dar
    # um erro claro pro `except Exception` de tasks.py tratar.
    if resultado.isError():
        raise resultado
    return decodificar_campos(resultado.registers, CAMPOS_ACUMULATIVAS)


def ler_codigo_erro(client, slave_id: int) -> int:
    resultado = client.read_input_registers(
        address=ENDERECO_CODIGO_ERRO, count=1, slave=slave_id
    )
    if resultado.isError():
        raise resultado
    return resultado.registers[0]
