# SPDX-FileCopyrightText: © 2026 VeriLoop
# SPDX-License-Identifier: Apache-2.0
"""ISA coverage tests: exercise the opcodes the protocol smoke test never touches.

The UART/SPI/I2C tests only use SET + NOP.  These tests drive register moves, the
ALU, conditional jumps, and the call/return stack, and check the observable result
through `MOV PINS, <reg>`.
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

# --- register codes ---
PINS, X, Y, NULL, STATUS, ISR, OSR, XSM = 0, 1, 2, 3, 4, 5, 6, 7


def _set(dst, imm8):
    return (0x08 << 26) | ((dst & 7) << 19) | (imm8 & 0xFF)


def _mov(dst, src):
    return (0x06 << 26) | ((dst & 7) << 19) | ((src & 7) << 16)


def _add(dst, src):
    return (0x09 << 26) | ((dst & 7) << 19) | ((src & 7) << 16)


def _sub(dst, src):
    return (0x0A << 26) | ((dst & 7) << 19) | ((src & 7) << 16)


def _jmp(cond, target):
    return (0x00 << 26) | ((cond & 0xF) << 8) | (target & 0x1F)


def _call(target):
    return (0x11 << 26) | (target & 0x1F)


def _ret():
    return (0x12 << 26)


def _nop(delay=0):
    return (0x10 << 26) | ((delay & 0x1F) << 8)


# --- host interface (ARCHITECTURE.md §5.1) ---
async def _sync(dut, n=3):
    for _ in range(n):
        await RisingEdge(dut.clk)


async def host_byte(dut, byte):
    dut.ui_in.value = byte
    await _sync(dut)
    dut.uio_in.value = 0x01
    await _sync(dut)
    dut.uio_in.value = 0x00
    await _sync(dut)


async def host_frame(dut, cmd, payload):
    dut.uio_in.value = 0x00
    await _sync(dut)
    for byte in [0xA5, cmd, len(payload), *payload, 0x00]:
        await host_byte(dut, byte)
    dut.uio_in.value = 0x02
    await _sync(dut)


def _load_word(sm, pc, word):
    return [sm, pc, word & 0xFF, (word >> 8) & 0xFF, (word >> 16) & 0xFF, (word >> 24) & 0xFF]


async def _setup(dut):
    clock = Clock(dut.clk, 16.666, unit="ns")
    cocotb.start_soon(clock.start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 6)


async def _load(dut, prog):
    for pin in range(8, 16):
        await host_frame(dut, 0x03, [pin, 0x01])   # pin_owner[pin]=1 (SM0 owns out_pins)
    for pc, instr in enumerate(prog):
        await host_frame(dut, 0x01, _load_word(0, pc, instr))
    await host_frame(dut, 0x06, [0x01])            # GO


async def _capture(dut, n=2000):
    trace = []
    for _ in range(n):
        await RisingEdge(dut.clk)
        val = 0
        for b in range(8):
            val |= (1 if str(dut.uo_out.value[b]) == "1" else 0) << b
        trace.append(val)
    return trace


def _appears(trace, value):
    return any((v & 0xFF) == value for v in trace)


@cocotb.test()
async def test_mov_register(dut):
    """SET X,0xAB -> MOV PINS,X should drive 0xAB on the output pins."""
    await _setup(dut)
    await _load(dut, [_set(X, 0xAB), _mov(PINS, X), _nop(4)])
    trace = await _capture(dut)
    assert _appears(trace, 0xAB), f"expected 0xAB on pins, trace tail={trace[-8:]}"


@cocotb.test()
async def test_set_y(dut):
    """SET Y,0x03; MOV PINS,Y -> pins should be 0x03 (verify SET Y writes Y)."""
    await _setup(dut)
    await _load(dut, [_set(Y, 0x03), _mov(PINS, Y), _jmp(0, 2)])
    final = (await _capture(dut))[-1] & 0xFF
    dut._log.info(f"SET Y final: {final:#x} (want 0x03)")
    assert final == 0x03, f"expected 0x03, got {final:#x}"


@cocotb.test()
async def test_alu_add(dut):
    """SET X,0x05; SET Y,0x03; ADD X,Y; MOV PINS,X; JMP self-loop -> pins settle to 0x08."""
    await _setup(dut)
    await _load(dut, [_set(X, 0x05), _set(Y, 0x03), _add(X, Y), _mov(PINS, X), _jmp(0, 4)])
    trace = await _capture(dut)
    final = trace[-1] & 0xFF
    dut._log.info(f"ADD final pin value: {final:#x} (want 0x08)")
    assert final == 0x08, f"expected 0x08, got {final:#x}"


@cocotb.test()
async def test_alu_sub(dut):
    """SET X,0x05; SET Y,0x03; SUB X,Y; MOV PINS,X -> should be 0x02 if SUB works, 0x08 if swapped."""
    await _setup(dut)
    await _load(dut, [_set(X, 0x05), _set(Y, 0x03), _sub(X, Y), _mov(PINS, X), _jmp(0, 4)])
    trace = await _capture(dut)
    final = trace[-1] & 0xFF
    dut._log.info(f"SUB final pin value: {final:#x} (want 0x02)")
    assert final == 0x02, f"expected 0x02, got {final:#x}"


@cocotb.test()
async def test_jmp_skips(dut):
    """JMP always,2 should skip the SET at PC1 (0x55) and execute PC2 (0xAA)."""
    await _setup(dut)
    await _load(dut, [_jmp(0, 2), _set(PINS, 0x55), _set(PINS, 0xAA), _nop(4)])
    trace = await _capture(dut)
    assert _appears(trace, 0xAA), f"expected 0xAA on pins, trace tail={trace[-8:]}"
    assert not _appears(trace, 0x55), f"0x55 should have been skipped, but appeared"


@cocotb.test()
async def test_call_ret(dut):
    """CALL 3 -> (PC3) SET 0xAA, RET -> back to PC1 SET 0x11."""
    await _setup(dut)
    await _load(dut, [_call(3), _set(PINS, 0x11), _nop(0), _set(PINS, 0xAA), _ret(), _nop(4)])
    trace = await _capture(dut)
    assert _appears(trace, 0xAA), f"expected 0xAA (subroutine) on pins, trace tail={trace[-8:]}"
    assert _appears(trace, 0x11), f"expected 0x11 (after return) on pins, trace tail={trace[-8:]}"
