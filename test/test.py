# SPDX-FileCopyrightText: © 2026 VeriLoop
# SPDX-License-Identifier: Apache-2.0
"""Functional test for tt_um_proteus (runs on RTL and the gate-level netlist).

Loads a firmware program through the byte-serial host interface, asserts GO, and
checks the pin waveform decodes to the expected byte via the conformance rules
(UART 8N1, SPI mode 0, I2C START/ACK/STOP).
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

# --- firmware encoders (ARCHITECTURE.md §9.2) ---
def _set(dst, imm8):
    return (0x08 << 26) | ((dst & 7) << 19) | (imm8 & 0xFF)

def _nop(delay=0):
    return (0x10 << 26) | ((delay & 0x1F) << 8)

def uart_tx(byte, delay=8):
    prog = [_set(0, 0x01), _nop(delay)]                # idle
    prog += [_set(0, 0x00), _nop(delay)]               # start bit
    for b in range(8):
        prog += [_set(0, (byte >> b) & 1), _nop(delay)]  # data, LSB-first
    prog += [_set(0, 0x01), _nop(delay)]               # stop bit
    return prog

def spi_tx(byte, delay=4):
    prog = [_set(0, 0x00), _nop(delay)]                # idle: SCK=0, MOSI=0
    for b in range(7, -1, -1):                         # MSB first
        mosi = ((byte >> b) & 1) << 1
        prog += [_set(0, mosi)]                        # set MOSI (SCK low)
        prog += [_set(0, mosi | 1)]                    # SCK high (sample)
        prog += [_set(0, mosi)]                        # SCK low
    return prog

def i2c_tx(byte, delay=4):
    prog = [_set(0, 0x03), _nop(delay)]                # idle: SCL=1, SDA=1
    prog += [_set(0, 0x01), _nop(delay)]               # START: SCL=1, SDA=0
    for b in range(7, -1, -1):                         # MSB first
        sda = ((byte >> b) & 1) << 1
        prog += [_set(0, sda)]                         # SCL=0, SDA=bit
        prog += [_set(0, sda | 1)]                     # SCL=1, SDA=bit
    prog += [_set(0, 0x00), _nop(delay)]               # ACK: SCL=0, SDA=0
    prog += [_set(0, 0x01)]                            # SCL=1, SDA=0 (ACK)
    prog += [_set(0, 0x00), _nop(delay)]               # STOP prelude
    prog += [_set(0, 0x01)]                            # SCL=1, SDA=0
    prog += [_set(0, 0x03)]                            # SDA rises while SCL high -> STOP
    return prog

# --- host interface (ARCHITECTURE.md §5.1) ---
async def _sync(dut, n=3):
    for _ in range(n):
        await RisingEdge(dut.clk)

async def host_byte(dut, byte):
    dut.ui_in.value = byte
    await _sync(dut)
    dut.uio_in.value = 0x01   # HI_CLK=1 (uio[0]), HI_CS_n=0 (uio[1])
    await _sync(dut)
    dut.uio_in.value = 0x00   # HI_CLK=0
    await _sync(dut)

async def host_frame(dut, cmd, payload):
    dut.uio_in.value = 0x00   # HI_CS_n low (activate)
    await _sync(dut)
    for byte in [0xA5, cmd, len(payload), *payload, 0x00]:
        await host_byte(dut, byte)
    dut.uio_in.value = 0x02   # HI_CS_n high (deactivate)
    await _sync(dut)

def _load_word(sm, pc, word):
    return [sm, pc, word & 0xFF, (word >> 8) & 0xFF, (word >> 16) & 0xFF, (word >> 24) & 0xFF]

async def _setup(dut):
    clock = Clock(dut.clk, 10, unit="ns")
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

# --- conformance checkers (subset of loop_core/conformance.py) ---
def _uart_check(trace):
    start = next((i for i in range(1, len(trace)) if (trace[i-1] & 1) == 1 and (trace[i] & 1) == 0), None)
    assert start is not None, "no start bit"
    bp = 0
    while start + bp < len(trace) and (trace[start+bp] & 1) == 0:
        bp += 1
    assert bp >= 1, "invalid bit period"
    def bit(i):
        return (trace[start + i*bp + bp//2] >> 0) & 1
    assert bit(0) == 0, "start bit not low"
    byte = 0
    for b in range(8):
        byte |= bit(1 + b) << b                     # LSB first
    assert bit(9) == 1, "stop bit not high"
    return byte

def _spi_check(trace):
    sck = [(v >> 0) & 1 for v in trace]
    mosi = [(v >> 1) & 1 for v in trace]
    assert sck[0] == 0, "SCK idle not low (mode 0)"
    edges = [i for i in range(1, len(sck)) if sck[i-1] != sck[i]]
    assert len(edges) >= 16, f"not enough clock edges ({len(edges)})"
    byte = 0
    for b in range(8):
        byte = (byte << 1) | mosi[edges[2*b]]       # sample leading edge (CPHA=0), MSB first
    return byte

def _i2c_check(trace):
    scl = [(v >> 0) & 1 for v in trace]
    sda = [(v >> 1) & 1 for v in trace]
    n = len(scl)
    start = next((i for i in range(1, n) if scl[i] == 1 and sda[i-1] == 1 and sda[i] == 0), None)
    assert start is not None, "no START condition"
    byte = 0
    pos = start
    for b in range(8):
        rise = next((i for i in range(pos+1, n) if scl[i] == 1 and scl[i-1] == 0), None)
        assert rise is not None, f"missing SCL rise for bit {b}"
        fall = next((i for i in range(rise+1, n) if scl[i] == 0 and scl[i-1] == 1), None)
        assert fall is not None, f"missing SCL fall for bit {b}"
        byte = (byte << 1) | sda[(rise+fall)//2]    # MSB first
        pos = fall
    # ACK (9th clock): SDA low while SCL high
    rise = next((i for i in range(pos+1, n) if scl[i] == 1 and scl[i-1] == 0), None)
    fall = next((i for i in range(rise+1, n) if scl[i] == 0 and scl[i-1] == 1), None)
    assert sda[(rise+fall)//2] == 0, "ACK bit not low"
    # STOP: SDA rises while SCL high
    stop = next((i for i in range(fall, n-1) if scl[i] == 1 and sda[i] == 0 and sda[i+1] == 1), None)
    assert stop is not None, "no STOP condition"
    return byte

@cocotb.test()
async def test_uart(dut):
    await _setup(dut)
    await _load(dut, uart_tx(0x55, delay=30))
    byte = _uart_check(await _capture(dut))
    assert byte == 0x55, f"UART decoded {byte:#x}, expected 0x55"
    dut._log.info(f"UART 0x{byte:02X} OK")

@cocotb.test()
async def test_spi(dut):
    await _setup(dut)
    await _load(dut, spi_tx(0xA5, delay=4))
    byte = _spi_check(await _capture(dut))
    assert byte == 0xA5, f"SPI decoded {byte:#x}, expected 0xA5"
    dut._log.info(f"SPI 0x{byte:02X} OK")

@cocotb.test()
async def test_i2c(dut):
    await _setup(dut)
    await _load(dut, i2c_tx(0xA5, delay=4))
    byte = _i2c_check(await _capture(dut))
    assert byte == 0xA5, f"I2C decoded {byte:#x}, expected 0xA5"
    dut._log.info(f"I2C 0x{byte:02X} OK")

