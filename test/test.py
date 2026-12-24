# SPDX-FileCopyrightText: © 2026 VeriLoop
# SPDX-License-Identifier: Apache-2.0
"""Functional test for tt_um_proteus (runs on RTL and the gate-level netlist).

Loads a firmware program through the byte-serial host interface, asserts GO, and
checks the pin waveform decodes to the expected byte via the conformance rules
(UART 8N1, SPI mode 0, I2C START/ACK/STOP).
"""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

# Gate-level netlist simulation (the Makefile sets GATE_LEVEL=1 in GATES=yes mode).
# All tests run at gate level: the looped USB CRC-16 / PS/2 / Manchester / two-SM echo
# programs required the DEFAULT_SIZING.abc strategy (the DELAY-4 ABC pass was 2-valued-
# unsound). See WRITEUP §3.
GATE_LEVEL = os.environ.get("GATE_LEVEL", "") == "1"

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

def spi_tx(byte, mode=0, delay=4):
    cpol = (mode >> 1) & 1
    cpha = mode & 1
    idle = cpol
    prog = [_set(0, idle), _nop(delay)]                 # idle: SCK=idle, MOSI=0
    prev = 0
    for b in range(7, -1, -1):                          # MSB first
        mosi = ((byte >> b) & 1) << 1
        if cpha == 0:
            prog += [_set(0, mosi | idle)]              # set MOSI (SCK idle)
            prog += [_set(0, mosi | (1 - idle))]        # SCK toggle (leading, sample)
            prog += [_set(0, mosi | idle)]              # SCK back (trailing)
        else:
            prog += [_set(0, prev | (1 - idle))]        # SCK toggle (leading)
            prog += [_set(0, mosi | (1 - idle))]        # set MOSI (SCK held)
            prog += [_set(0, mosi | idle)]              # SCK back (trailing, sample)
        prev = mosi
    return prog

def i2c_tx(byte, delay=4):
    prog = [_set(0, 0x03), _nop(delay)]                 # idle: SCL=1, SDA=1
    prog += [_set(0, 0x01), _nop(delay)]                # START: SCL=1, SDA=0
    for b in range(7, -1, -1):                          # MSB first
        sda = ((byte >> b) & 1) << 1
        prog += [_set(0, sda)]                          # SCL=0, SDA=bit
        prog += [_set(0, sda | 1)]                      # SCL=1, SDA=bit
    prog += [_set(0, 0x00), _nop(delay)]                # ACK: SCL=0, SDA=0
    prog += [_set(0, 0x01)]                             # SCL=1, SDA=0 (ACK)
    prog += [_set(0, 0x00), _nop(delay)]                # STOP prelude
    prog += [_set(0, 0x01)]                             # SCL=1, SDA=0
    prog += [_set(0, 0x03)]                             # SDA rises while SCL high -> STOP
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
    clock = Clock(dut.clk, 16.666, unit="ns")
    cocotb.start_soon(clock.start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    await _reset(dut)


async def _reset(dut):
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

def _spi_check(trace, mode=0):
    sck = [(v >> 0) & 1 for v in trace]
    mosi = [(v >> 1) & 1 for v in trace]
    cpol = (mode >> 1) & 1
    cpha = mode & 1
    assert sck[0] == cpol, f"SCK idle {sck[0]} != CPOL {cpol} (mode {mode})"
    edges = [i for i in range(1, len(sck)) if sck[i-1] != sck[i]]
    assert len(edges) >= 16, f"not enough clock edges ({len(edges)})"
    byte = 0
    for b in range(8):
        byte = (byte << 1) | mosi[edges[2*b + cpha]]   # MSB first; sample at CPHA edge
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
    for mode in range(4):
        await _reset(dut)
        await _load(dut, spi_tx(0xA5, mode, delay=4))
        byte = _spi_check(await _capture(dut), mode)
        assert byte == 0xA5, f"SPI mode {mode} decoded {byte:#x}, expected 0xA5"
        dut._log.info(f"SPI mode {mode} 0x{byte:02X} OK")

def usb_crc(byte):
    """USB CRC-16 (poly 0x8005 reflected -> 0xA001) of one byte; outputs 0xAA, hi, lo. 28 instr."""
    PINS, X, Y, STATUS, ISR, OSR = 0, 1, 2, 4, 5, 6
    def _op(o, d, s=0): return (o << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)
    p = []
    p += [_set(STATUS, 1), _shr(STATUS, 8)]                       # STATUS = 1
    p += [_set(X, 0xFF), _set(Y, 0xFF), _shr(Y, 8), _op(0x0D, X, Y)]  # X = 0xFFFF
    p += [_set(OSR, 0xA0), _set(Y, 1), _shr(Y, 8), _op(0x0D, OSR, Y)] # OSR = 0xA001
    p += [_set(Y, byte), _shr(Y, 8)]                              # Y = byte
    p += [_op(0x0B, X, Y)]                                        # crc ^= byte
    p += [_set(ISR, 0x80), _shr(ISR, 8)]                          # ISR = 0x80 (8 iters)
    loop = len(p)
    p += [_op(0x06, Y, X), _op(0x0C, Y, STATUS), _shr(X, 1)]      # Y = LSB; X >>= 1
    p += [_jmp(3, 0)]                                             # patched: skip XOR if Y==0
    p += [_op(0x0B, X, OSR)]                                      # X ^= poly
    p[len(p) - 2] = _jmp(3, len(p))
    p += [_shr(ISR, 1), _op(0x06, Y, ISR), _jmp(4, loop)]         # counter; loop
    p += [_set(PINS, 0xAA), _op(0x06, PINS, X), _shl(X, 8), _op(0x06, PINS, X)]
    p += [_jmp(0, len(p))]                                        # halt
    return p


def _usb_crc_check(trace, byte):
    def crc16(b):
        crc = 0xFFFF
        crc ^= b
        for _ in range(8):
            crc = ((crc >> 1) ^ 0xA001) if (crc & 1) else (crc >> 1)
        return crc & 0xFFFF
    idx = next((i for i in range(len(trace)) if trace[i] == 0xAA), None)
    assert idx is not None, "no 0xAA marker"
    vals = []
    cur = 0xAA
    for v in trace[idx + 1:]:
        if v != cur:
            vals.append(v)
            cur = v
        if len(vals) == 2:
            break
    assert len(vals) == 2, "CRC bytes missing"
    got = (vals[0] << 8) | vals[1]  # firmware outputs hi then lo
    return got == crc16(byte), got


@cocotb.test()
async def test_usb_crc(dut):
    await _setup(dut)
    for byte in (0xA5, 0x3F, 0x7E):
        await _reset(dut)
        await _load(dut, usb_crc(byte))
        ok, got = _usb_crc_check(await _capture(dut), byte)
        assert ok, f"USB CRC 0x{byte:02X}: got {got:#06x}"
        dut._log.info(f"USB CRC 0x{byte:02X} = {got:#06x} OK")


@cocotb.test()
async def test_i2c(dut):
    await _setup(dut)
    await _load(dut, i2c_tx(0xA5, delay=4))
    byte = _i2c_check(await _capture(dut))
    assert byte == 0xA5, f"I2C decoded {byte:#x}, expected 0xA5"
    dut._log.info(f"I2C 0x{byte:02X} OK")


# --- USB NRZI + bit-stuffing (previously "resume-later", now landed) ---
def usb_nrzi(byte):
    """USB-LS NRZI + bit-stuffing, LSB-first, level on out_pins[0]. 32 instructions.

    Registers: OSR=data+sentinel(bit 8), X=scratch, Y=level(bit 8), ISR=run-length
    (shifted-1; 64 == 6 ones), STATUS=0x0100 (level-toggle XOR constant).
    """
    PINS, X, Y, STATUS, ISR, OSR = 0, 1, 2, 4, 5, 6
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _out(d, n): return (0x03 << 26) | ((d & 7) << 16) | ((n & 0x1F) << 8)
    def _or(d, s):  return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _xor(d, s): return (0x0B << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)

    p, L = [], {}
    def emit(*ws):
        for w in ws:
            p.append(w)
    def label(n):
        L[n] = len(p)
    def patch(n, w):
        p[L[n]] = w

    emit(_set(Y, 1))                                    # Y = 0x0100: level = 1
    emit(_set(STATUS, 1))                               # STATUS = 0x0100 (toggle)
    emit(_set(ISR, 1), _shr(ISR, 8))                    # ISR = 1 (run length base)
    emit(_set(OSR, 1))                                  # OSR = 0x0100 (sentinel in bit 8)
    emit(_set(X, byte), _shr(X, 8))                     # X = byte
    emit(_or(OSR, X))                                   # OSR = 0x0100 | byte
    emit(_mov(PINS, Y))                                 # output idle/start level (1)

    label("loop")
    emit(_mov(X, OSR), _shr(X, 1))                      # X = OSR >> 1
    label("pchk"); emit(_jmp(1, 0))                     # if X == 0 (only sentinel) -> done
    emit(_out(X, 1))                                    # X = LSB, OSR >>= 1
    label("pone"); emit(_jmp(2, 0))                     # if bit == 1 -> one
    emit(_xor(Y, STATUS))                               # bit == 0: toggle level
    emit(_set(ISR, 1), _shr(ISR, 8))                    # reset run length
    label("pout"); emit(_jmp(0, 0))                     # -> out

    label("one")
    emit(_shl(ISR, 1), _mov(X, ISR), _shr(X, 6))        # run <<= 1; X = 1 if run == 64
    label("pstf"); emit(_jmp(2, 0))                     # if run == 64 (6 ones) -> stuff
    label("pout1"); emit(_jmp(0, 0))                    # else -> out

    label("stuff")
    emit(_mov(PINS, Y))                                 # output the 6th 1 (no transition)
    emit(_xor(Y, STATUS))                               # toggle level
    emit(_set(ISR, 1), _shr(ISR, 8))                    # reset run length
    emit(_mov(PINS, Y))                                 # output stuffed 0 (transition)
    label("ploop2"); emit(_jmp(0, 0))                   # -> loop

    label("out"); emit(_mov(PINS, Y))                   # output level
    label("ploop"); emit(_jmp(0, 0))                    # -> loop
    label("done"); emit(_jmp(0, 0))                     # halt

    patch("pchk", _jmp(1, L["done"]))
    patch("pone", _jmp(2, L["one"]))
    patch("pout", _jmp(0, L["out"]))
    patch("pstf", _jmp(2, L["stuff"]))
    patch("pout1", _jmp(0, L["out"]))
    patch("ploop2", _jmp(0, L["loop"]))
    patch("ploop", _jmp(0, L["loop"]))
    patch("done", _jmp(0, L["done"]))
    return p


def _nrzi_ref(bits, start=1):
    """Reference NRZI + bit-stuffing encoder (mirrors conformance._make_usb_nrzi_checker)."""
    level, ones, wave = start, 0, [start]
    for b in bits:
        if b == 0:
            level, ones = 1 - level, 0
        else:
            ones += 1
        wave.append(level)
        if ones == 6:
            level, ones = 1 - level, 0
            wave.append(level)
    return wave


def _nrzi_distinct(seq):
    """Collapse consecutive equal levels (keeps the level at every transition)."""
    out = []
    for v in seq:
        if not out or out[-1] != v:
            out.append(v)
    return out


def _emulate_nrzi(prog, max_steps=400):
    """Functional SM emulator (mirrors protocol_emu.v semantics). Returns the wave
    (the level emitted on each MOV PINS, Y). Not cycle-accurate to the fetch
    pipeline; used only to cross-check the firmware's *logical* output sequence."""
    PINS, X, Y, NULL, STATUS, ISR, OSR, XSM = 0, 1, 2, 3, 4, 5, 6, 7
    regs = {X: 0, Y: 0, STATUS: 0, ISR: 0, OSR: 0}
    pins = 0
    wave = []
    pc = 0
    steps = 0
    while 0 <= pc < len(prog) and steps < max_steps:
        steps += 1
        w = prog[pc]
        op = w >> 26
        dst = (w >> 19) & 7
        src = (w >> 16) & 7
        imm8 = w & 0xFF
        n = (w >> 8) & 0x1F
        cond = (w >> 8) & 0xF
        tgt = w & 0x3F

        def gs(c):
            return {X: regs[X], Y: regs[Y], NULL: 0, STATUS: regs[STATUS],
                    ISR: regs[ISR], OSR: regs[OSR], XSM: 0, PINS: pins & 0xFF}.get(c, 0)

        def wd(c, v):
            nonlocal pins
            v &= 0xFFFF
            if c == X: regs[X] = v
            elif c == Y: regs[Y] = v
            elif c == STATUS: regs[STATUS] = v
            elif c == ISR: regs[ISR] = v
            elif c == OSR: regs[OSR] = v
            elif c == PINS:
                pins = (v >> 8) & 0xFF
                wave.append(pins & 1)

        pc += 1
        if op == 0x00:
            take = (cond == 0) or (cond == 1 and regs[X] == 0) or (cond == 2 and regs[X] != 0) or \
                   (cond == 3 and regs[Y] == 0) or (cond == 4 and regs[Y] != 0) or \
                   (cond == 5 and regs[X] != regs[Y])
            if take:
                pc = tgt
        elif op == 0x08:
            wd(dst, imm8 << 8)
        elif op == 0x06:
            wd(dst, gs(src))
        elif op == 0x03:
            nn = 16 if n == 0 else n
            wd(src, gs(OSR) & ((0xFFFF if nn >= 16 else (1 << nn) - 1)))
            regs[OSR] = (regs[OSR] >> nn) & 0xFFFF
        elif op in (0x09, 0x0A, 0x0B, 0x0C, 0x0D):
            a, b = gs(dst), gs(src)
            wd(dst, {0x09: a + b, 0x0A: a - b, 0x0B: a ^ b, 0x0C: a & b, 0x0D: a | b}[op])
        elif op == 0x0E:
            nn = 16 if n == 0 else n
            if (w >> 22) & 1 == 0:
                wd(dst, (gs(dst) << nn) & 0xFFFF)
            else:
                wd(dst, gs(dst) >> nn)
    return wave


def i2c_target(addr, ack_pin=1):
    """I2C target: read SCL/SDA (in_pins[0..1]) and drive ACK (out_pins[ack_pin]) on match.

    SCL = in_pins[0], SDA = in_pins[1]. Waits for START (SDA fall while SCL high), clocks
    in 8 address bits MSB-first, and drives the ACK pin high when the byte == addr.
    """
    PINS, X, Y, STATUS, ISR = 0, 1, 2, 4, 5
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s):  return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x3F)
    def _wait(pol, idx): return (0x01 << 26) | ((pol & 1) << 8) | (idx & 0xFF)
    def _nop(d=0): return (0x10 << 26) | ((d & 0x1F) << 8)

    p, L = [], {}
    def emit(*ws):
        for w in ws:
            p.append(w)
    def label(n):
        L[n] = len(p)
    def patch(n, w):
        p[L[n]] = w

    # PC 0: skip the SDA==1 handler (which lives at PC 1 == pin 1, the SDA pin)
    emit(_jmp(0, 0))
    # PC 1..3: setbit handler (reached via JMP 6,1 = "SDA (pin 1) is high")
    emit(_shl(X, 1), _or(X, STATUS))
    label("pthandler"); emit(_jmp(0, 0))

    label("main")
    emit(_set(PINS, 0))
    emit(_set(STATUS, 1), _shr(STATUS, 8))
    emit(_set(ISR, 0x80), _shr(ISR, 8))
    emit(_wait(1, 0))
    emit(_wait(0, 1))

    label("loop")
    emit(_wait(0, 0))
    emit(_wait(1, 0))
    emit(_jmp(6, 1))
    emit(_shl(X, 1))
    label("next")
    emit(_shr(ISR, 1), _mov(Y, ISR))
    label("ploop"); emit(_jmp(4, 0))

    emit(_set(Y, addr), _shr(Y, 8))
    label("pnoack"); emit(_jmp(5, 0))
    emit(_set(PINS, 1 << ack_pin))
    label("noack")
    emit(_wait(1, 0))
    emit(_wait(1, 1))
    label("prestart"); emit(_jmp(0, 0))

    patch("pthandler", _jmp(0, L["next"]))
    patch("ploop", _jmp(4, L["loop"]))
    patch("pnoack", _jmp(5, L["noack"]))
    patch("prestart", _jmp(0, L["loop"]))
    p[0] = _jmp(0, L["main"])
    return p


@cocotb.test()
async def test_io_bidir(dut):
    """The io pins (uio) are bidirectional: the SM can drive them (io_out/io_oe) and
    read them (io_in). val[7:0] -> io pins, val[15:8] -> out_pins."""
    PINS, X = 0, 1
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _wait(pol, idx): return (0x01 << 26) | ((pol & 1) << 8) | (idx & 0xFF)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x3F)

    # drive io[2]=1; wait io_in[2] high; then drive out_pins[0]=1; halt
    prog = [
        _set(X, 1), _shr(X, 6), _mov(PINS, X),   # X=0x0004 -> io[2]=1
        _wait(1, 18),                            # wait io_in[2] high (pin 18 = io[2])
        _set(PINS, 0x01),                        # out_pins[0]=1
        _jmp(0, 5),                              # halt (self-loop at PC 5)
    ]
    await _setup(dut)
    await _reset(dut)
    for pin in list(range(8, 16)) + [18, 19]:    # SM0 owns out_pins[8..15] + io[2..3]
        await host_frame(dut, 0x03, [pin, 0x01])
    for pc, instr in enumerate(prog):
        await host_frame(dut, 0x01, _load_word(0, pc, instr))
    await host_frame(dut, 0x06, [0x01])          # GO

    await ClockCycles(dut.clk, 150)
    assert str(dut.uio_oe.value[2]) == "1" and str(dut.uio_out.value[2]) == "1", \
        "io[2] not driven high (oe/out = %s/%s)" % (dut.uio_oe.value[2], dut.uio_out.value[2])

    dut.uio_in.value = 0x06                      # io_in[2]=1 (HI_CS_n=1 keeps host idle)
    await ClockCycles(dut.clk, 150)
    assert str(dut.uo_out.value[0]) == "1", "out_pins[0] not high after reading io_in[2]"
    dut._log.info("io bidirectional (drive + read) OK")


@cocotb.test()
async def test_i2c_target(dut):
    await _setup(dut)
    for addr in (0x42, 0x55):
        await _reset(dut)
        await _load(dut, i2c_target(0x42))
        async def drive(ui, n=40):
            dut.ui_in.value = ui
            await ClockCycles(dut.clk, n)
        await drive(0x03)            # idle: SCL=1, SDA=1
        await drive(0x01)            # START: SCL=1, SDA=0
        for b in range(7, -1, -1):   # address, MSB first
            bit = (addr >> b) & 1
            await drive(bit << 1)          # SCL=0, SDA=bit
            await drive((bit << 1) | 1)    # SCL=1, SDA=bit
        await drive(0x00)            # ACK clock: SCL=0
        await drive(0x01)            # SCL=1
        await drive(0x00)            # SCL=0
        ack = 1 if str(dut.uo_out.value[1]) == "1" else 0
        expect = 1 if addr == 0x42 else 0
        assert ack == expect, f"I2C target addr {addr:#04x}: ACK {ack}, expected {expect}"
        dut._log.info(f"I2C target addr {addr:#04x} ACK={ack} OK")


@cocotb.test()
async def test_usb_nrzi(dut):
    await _setup(dut)
    for byte in (0x00, 0x55, 0xA5, 0xFF, 0x3F, 0x7E, 0x7F):
        bits = [(byte >> i) & 1 for i in range(8)]
        want = _nrzi_ref(bits)

        # (1) firmware logic: the ISA program emits exactly the reference wave
        prog = usb_nrzi(byte)
        wave = _emulate_nrzi(prog)
        assert wave == want, f"NRZI firmware wave mismatch 0x{byte:02X}: {wave} != {want}"

        # (2) RTL: the transitions (level changes) on out_pins[0] match the reference
        await _reset(dut)
        await _load(dut, prog)
        trace = await _capture(dut)
        levels = [v & 1 for v in trace]
        got = _nrzi_distinct(levels)
        # strip the reset preamble (leading 0s) and compare the transition sequence
        while got and got[0] == 0:
            got = got[1:]
        want_distinct = _nrzi_distinct(want)
        assert got == want_distinct, f"NRZI 0x{byte:02X}: transitions {got} != {want_distinct}"
        dut._log.info(f"NRZI 0x{byte:02X} OK")


# --- PS/2 (host / receive) ---
def ps2_host():
    """PS/2 host (receive): CLK=in_pins[0], DATA=in_pins[1]; outputs the bit-reversed
    scan code on out_pins[7:0]. 19 instructions."""
    PINS, X, Y, STATUS, ISR = 0, 1, 2, 4, 5
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s):  return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)
    def _wait(pol, idx): return (0x01 << 26) | ((pol & 1) << 8) | (idx & 0xFF)

    p, L = [], {}
    def emit(*ws):
        for w in ws:
            p.append(w)
    def label(n):
        L[n] = len(p)
    def patch(n, w):
        p[L[n]] = w

    emit(_jmp(0, 0))
    emit(_shl(X, 1), _or(X, STATUS))
    label("pthandler"); emit(_jmp(0, 0))

    label("main")
    emit(_set(STATUS, 1), _shr(STATUS, 8))
    emit(_set(ISR, 0x80), _shr(ISR, 8))
    emit(_wait(1, 0))
    emit(_wait(0, 0))

    label("loop")
    emit(_wait(1, 0))
    emit(_wait(0, 0))
    emit(_jmp(6, 1))
    emit(_shl(X, 1))
    label("next")
    emit(_shr(ISR, 1), _mov(Y, ISR))
    label("ploop"); emit(_jmp(4, 0))

    emit(_shl(X, 8))
    emit(_mov(PINS, X))
    label("halt"); emit(_jmp(0, 0))

    patch("pthandler", _jmp(0, L["next"]))
    patch("ploop", _jmp(4, L["loop"]))
    patch("halt", _jmp(0, L["halt"]))
    p[0] = _jmp(0, L["main"])
    return p


def _bitrev8(b):
    return int(f"{b & 0xFF:08b}"[::-1], 2)


@cocotb.test()
async def test_ps2(dut):
    await _setup(dut)

    async def drive(ui, n=60):
        dut.ui_in.value = ui
        await ClockCycles(dut.clk, n)

    for code in (0x1C, 0x32, 0x55):
        await _reset(dut)
        await _load(dut, ps2_host())
        # idle: CLK=1 (ui_in[0]), DATA=1 (ui_in[1])
        await drive(0b11)
        # start: DATA=0, then CLK=0 (falling edge)
        await drive(0b10)
        await drive(0b00)
        # 8 data bits, LSB first
        for b in range(8):
            bit = (code >> b) & 1
            await drive((bit << 1) | 0b01)
            await drive((bit << 1) | 0b00)
        # odd parity
        parity = 1 - (bin(code).count("1") % 2)
        await drive((parity << 1) | 0b01)
        await drive((parity << 1) | 0b00)
        # stop + back to idle
        await drive(0b11)
        await drive(0b01)
        await drive(0b11)
        # read back: firmware emits the bit-reversed scan code
        got = 0
        for b in range(8):
            got |= (1 if str(dut.uo_out.value[b]) == "1" else 0) << b
        want = _bitrev8(code)
        assert got == want, f"PS/2 {code:#04x}: got {got:#04x} want {want:#04x}"
        dut._log.info(f"PS/2 {code:#04x} OK")


# --- Manchester (IEEE 802.3) TX ---
def manchester(byte):
    """Manchester (IEEE 802.3) TX, LSB-first. bit 1=[0,1] (low->high), bit 0=[1,0]
    (high->low). NRZI-style OSR-sentinel loop. 20 instructions."""
    PINS, X, Y, OSR = 0, 1, 2, 6
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s):  return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _out(d, n): return (0x03 << 26) | ((d & 7) << 16) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)

    p, L = [], {}
    def emit(*ws):
        for w in ws:
            p.append(w)
    def label(n):
        L[n] = len(p)
    def patch(n, w):
        p[L[n]] = w

    emit(_set(OSR, 1))
    emit(_set(X, byte), _shr(X, 8))
    emit(_or(OSR, X))

    label("loop")
    emit(_mov(X, OSR), _shr(X, 1))
    label("pchk"); emit(_jmp(1, 0))
    emit(_out(X, 1))
    label("pone"); emit(_jmp(2, 0))
    emit(_set(Y, 1), _mov(PINS, Y))
    emit(_set(Y, 0), _mov(PINS, Y))
    label("ploop0"); emit(_jmp(0, 0))
    label("one")
    emit(_set(Y, 0), _mov(PINS, Y))
    emit(_set(Y, 1), _mov(PINS, Y))
    label("ploop1"); emit(_jmp(0, 0))
    label("done"); emit(_jmp(0, 0))

    patch("pchk", _jmp(1, L["done"]))
    patch("pone", _jmp(2, L["one"]))
    patch("ploop0", _jmp(0, L["loop"]))
    patch("ploop1", _jmp(0, L["loop"]))
    patch("done", _jmp(0, L["done"]))
    return p


def _manchester_ref(bits):
    wave = []
    for b in bits:
        wave += [0, 1] if b == 1 else [1, 0]
    return wave


@cocotb.test()
async def test_manchester(dut):
    await _setup(dut)
    for byte in (0xA5, 0x55, 0x00, 0xFF):
        bits = [(byte >> i) & 1 for i in range(8)]
        want = _manchester_ref(bits)
        prog = manchester(byte)
        wave = _emulate_nrzi(prog)
        assert wave == want, f"manchester firmware wave mismatch 0x{byte:02X}: {wave} != {want}"
        await _reset(dut)
        await _load(dut, prog)
        trace = await _capture(dut)
        levels = [v & 1 for v in trace]
        got = _nrzi_distinct(levels)
        want_distinct = _nrzi_distinct(want)
        # the reference transition sequence is a contiguous sublist of the RTL's
        # (the RTL also has a reset/setup preamble + halt tail, all collapsed 0s)
        n = len(want_distinct)
        assert any(got[i:i + n] == want_distinct for i in range(len(got) - n + 1)), \
            f"manchester 0x{byte:02X}: {want_distinct} not in {got}"
        dut._log.info(f"manchester 0x{byte:02X} OK")


def lin_pid(id6):
    """LIN PID: 6-bit ID + P0/P1 parity (P0 = ID0^ID1^ID2^ID4, P1 = ~(ID1^ID3^ID4^ID5))."""
    i = id6 & 0x3F
    p0 = ((i >> 0) ^ (i >> 1) ^ (i >> 2) ^ (i >> 4)) & 1
    p1 = 1 - (((i >> 1) ^ (i >> 3) ^ (i >> 4) ^ (i >> 5)) & 1)
    return i | (p0 << 6) | (p1 << 7)


def lin_header(id6, delay=4):
    """LIN master header on out_pins[0]: break (13+ dominant bit-times) + delimiter
    (1 recessive) + sync (0x55) + PID, each byte sent as UART 8N1 (LSB-first).

    The two bytes are framed into the OSR as 10-bit values ((1<<9)|(byte<<1), i.e.
    start 0 + 8 data + stop 1) and shifted out LSB-first by a uniform bit loop, so a
    fixed-bit-period decoder recovers them. 30 instructions.
    """
    PINS, X, Y, STATUS, ISR, OSR = 0, 1, 2, 4, 5, 6
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _nop(d=0): return (0x10 << 26) | ((d & 0x1F) << 8)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s): return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _out(d, n): return (0x03 << 26) | ((d & 7) << 16) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)
    pid = lin_pid(id6)
    fs = (1 << 9) | (0x55 << 1)           # framed sync (0 + 0x55 data + 1)
    fp = (1 << 9) | ((pid & 0xFF) << 1)   # framed PID
    def load16(v):
        return [_set(OSR, v & 0xFF), _shr(OSR, 8), _set(STATUS, (v >> 8) & 0xFF), _or(OSR, STATUS)]
    p = []
    p += [_set(PINS, 0)]                              # break (13+ dominant bit-times)
    p += [_set(X, 0x08)]                              # X = 0x0800 (break counter)
    break_loop = len(p)
    p += [_nop(31), _shr(X, 1), _jmp(2, break_loop)]
    p += [_set(PINS, 1), _nop(delay)]                 # delimiter
    p += load16(fs)
    p += [_set(X, 2), _shr(X, 8)]        # byte counter X = 2
    byte_loop = len(p)
    p += [_set(ISR, 0x02)]               # bit counter ISR = 0x0200 (10 bits)
    bit_loop = len(p)
    p += [_out(Y, 1), _shl(Y, 8), _mov(PINS, Y), _nop(delay)]
    p += [_shr(ISR, 1), _mov(Y, ISR), _jmp(4, bit_loop)]
    p += [_shr(X, 1)]
    pdone = len(p)
    p += [_jmp(1, 0)]                    # patched -> done
    p += load16(fp)
    p += [_jmp(0, byte_loop)]
    done = len(p)
    p += [_jmp(0, done)]
    p[pdone] = _jmp(1, done)
    return p


def _lin_check(trace, id6):
    """Decode the LIN header (sync + PID) + report the bit period + break length.

    Each byte is decoded from its *own* start bit (a 1->0 edge), so the non-data
    gap between the sync and PID frames (the byte-loop overhead) doesn't matter.
    """
    line = [v & 1 for v in trace]
    n = len(line)
    s0 = next((i for i in range(1, n) if line[i - 1] == 1 and line[i] == 0), None)
    assert s0 is not None, "no sync start bit (no 1->0 transition)"
    bp = 0
    while s0 + bp < n and line[s0 + bp] == 0:
        bp += 1
    assert bp >= 1, "invalid bit period"
    def decode(start):
        def bit(i):
            return line[start + i * bp + bp // 2]
        assert bit(0) == 0, "start bit not low"
        byte = 0
        for b in range(8):
            byte |= bit(1 + b) << b
        assert bit(9) == 1, "stop bit not high"
        return byte
    sync = decode(s0)
    s1 = next((i for i in range(s0 + 9 * bp, n) if line[i - 1] == 1 and line[i] == 0), None)
    assert s1 is not None, "no pid start bit"
    pid = decode(s1)
    # break length = leading 0s before the delimiter (the 1s just before s0)
    d = s0 - 1
    while d >= 0 and line[d] == 1:
        d -= 1
    break_len = d + 1
    return sync, pid, bp, break_len


@cocotb.test()
async def test_lin(dut):
    await _setup(dut)
    for id6 in (0x0C, 0x2A):
        pid_want = lin_pid(id6)
        await _reset(dut)
        await _load(dut, lin_header(id6, delay=4))
        sync, pid, bp, brk = _lin_check(await _capture(dut), id6)
        assert sync == 0x55, f"LIN sync {sync:#04x} != 0x55"
        assert pid == pid_want, f"LIN pid {pid:#04x} != {pid_want:#04x}"
        assert brk >= 13 * bp, f"LIN break {brk} cycles < 13*{bp}"
        dut._log.info(f"LIN id={id6:#04x} pid={pid:#04x} OK (bp={bp}, break={brk})")


def one_wire(byte, delay=4):
    """1-Wire master TX on out_pins[0] (open-drain single wire, scaled timing):
    reset (long low) + write SKIP ROM (0xCC) + write byte, LSB-first. 26 instructions."""
    PINS, X, Y, ISR, OSR = 0, 1, 2, 5, 6
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _nop(d=0): return (0x10 << 26) | ((d & 0x1F) << 8)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s): return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _out(d, n): return (0x03 << 26) | ((d & 7) << 16) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)
    p, L = [], {}
    def emit(*ws):
        for w in ws:
            p.append(w)
    def label(n):
        L[n] = len(p)
    def patch(n, w):
        p[L[n]] = w
    emit(_set(PINS, 0))                              # reset: pull low
    emit(_set(X, 0x08))                              # X = 0x0800 (reset counter)
    label("rloop"); emit(_nop(31), _shr(X, 1))
    label("prj"); emit(_jmp(2, 0))                   # -> rloop
    emit(_set(PINS, 1), _nop(delay))                 # release + presence window
    emit(_set(OSR, 0xCC), _shr(OSR, 8))              # OSR = 0x00CC
    emit(_set(X, byte), _or(OSR, X))                 # OSR = (byte << 8) | 0xCC
    emit(_set(ISR, 0x80))                            # bit counter = 0x8000 (16 bits)
    label("wloop")
    emit(_out(X, 1))                                 # X = bit, OSR >>= 1
    label("pw1"); emit(_jmp(2, 0))                   # -> write1
    emit(_set(PINS, 0), _nop(31), _nop(25), _set(PINS, 1))  # write-0 (long low)
    label("pnx"); emit(_jmp(0, 0))                   # -> next
    label("write1")
    emit(_set(PINS, 0), _nop(4), _set(PINS, 1))      # write-1 (short low)
    label("next")
    emit(_shr(ISR, 1), _mov(Y, ISR))
    label("pwl"); emit(_jmp(4, 0))                   # -> wloop
    label("done"); emit(_jmp(0, 0))                  # halt
    patch("prj", _jmp(2, L["rloop"]))
    patch("pw1", _jmp(2, L["write1"]))
    patch("pnx", _jmp(0, L["next"]))
    patch("pwl", _jmp(4, L["wloop"]))
    patch("done", _jmp(0, L["done"]))
    return p


def _onewire_check(trace, byte):
    """Decode the 1-Wire frame: reset (long low) + 16 write slots (short=1, long=0)."""
    line = [v & 1 for v in trace]
    n = len(line)
    lows = []
    i = 0
    while i < n:
        if line[i] == 0:
            j = i
            while j < n and line[j] == 0:
                j += 1
            lows.append(j - i)
            i = j
        else:
            i += 1
    assert len(lows) >= 17, f"too few low runs ({len(lows)} < 17)"
    reset = lows[0]
    assert reset >= 300, f"reset too short ({reset} < 300)"
    slots = lows[1:17]
    bits = [1 if d < 30 else 0 for d in slots]
    cc = sum(bits[k] << k for k in range(8))
    got = sum(bits[8 + k] << k for k in range(8))
    return cc, got, reset


@cocotb.test()
async def test_1wire(dut):
    await _setup(dut)
    for byte in (0x5A, 0x33):
        await _reset(dut)
        await _load(dut, one_wire(byte, delay=4))
        cc, got, reset = _onewire_check(await _capture(dut), byte)
        assert cc == 0xCC, f"1-Wire SKIP ROM {cc:#04x} != 0xCC"
        assert got == byte, f"1-Wire byte {got:#04x} != {byte:#04x}"
        dut._log.info(f"1-Wire 0x{got:02X} OK (reset={reset})")


# --- cross-SM (XSM + IRQ) composition demo ---
def _irq(op, idx):
    # op: 0=set, 1=clear, 2=wait, 3=status; idx: IRQ flag 0..3
    return (0x07 << 26) | ((op & 3) << 19) | ((idx & 3) << 10)

def _xsm_send(src):
    return (0x13 << 26) | ((src & 7) << 16)

def _xsm_recv(dst):
    return (0x14 << 26) | ((dst & 7) << 19)

def xsm_producer(byte):
    """SM0 (controller): hold the byte, broadcast it on the XSM bus, raise IRQ 0."""
    PINS, X = 0, 1
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)
    p = [_set(X, byte), _shr(X, 8), _xsm_send(X), _irq(0, 0), _jmp(0, 4)]
    return p

def xsm_emitter(delay=8):
    """SM1 (transmitter): wait for IRQ 0, latch the XSM byte, emit it as UART 8N1 on out_pins[0]."""
    PINS, X, Y, ISR, OSR = 0, 1, 2, 5, 6
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _nop(d=0): return (0x10 << 26) | ((d & 0x1F) << 8)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s): return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _out(d, n): return (0x03 << 26) | ((d & 7) << 16) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)
    p = []
    p += [_irq(2, 0)]                          # wait for IRQ 0
    p += [_xsm_recv(X)]                        # X = the byte (low byte)
    p += [_set(PINS, 1), _nop(delay)]          # idle (high)
    p += [_shl(X, 1)]                          # X = byte << 1
    p += [_set(Y, 0x02), _or(X, Y)]            # X = (byte<<1)|0x200 (framed)
    p += [_mov(OSR, X)]                        # OSR = framed
    p += [_set(ISR, 0x02)]                     # bit counter (10 bits)
    bit_loop = len(p)
    p += [_out(Y, 1), _shl(Y, 8), _mov(PINS, Y), _nop(delay)]
    p += [_shr(ISR, 1), _mov(Y, ISR), _jmp(4, bit_loop)]
    p += [_jmp(0, len(p))]                     # halt
    return p


async def _load2(dut, prog0, prog1):
    """Load two SMs + start them: SM1 owns out_pins[0], GO starts SM0 + SM1."""
    await host_frame(dut, 0x03, [8, 0x02])     # pin_owner[8] = 2 (SM1 owns out_pins[0])
    for pc, instr in enumerate(prog0):
        await host_frame(dut, 0x01, _load_word(0, pc, instr))
    for pc, instr in enumerate(prog1):
        await host_frame(dut, 0x01, _load_word(1, pc, instr))
    await host_frame(dut, 0x06, [0x03])        # GO: SM0 + SM1


@cocotb.test()
async def test_xsm(dut):
    await _setup(dut)
    for byte in (0x55, 0x33):  # LSB=1 bytes, so the start-bit run length == one bit period
        await _reset(dut)
        await _load2(dut, xsm_producer(byte), xsm_emitter())
        got = _uart_check(await _capture(dut))
        assert got == byte, f"XSM byte {got:#04x} != {byte:#04x}"
        dut._log.info(f"XSM 0x{got:02X} OK")


# --- two-SM full-duplex UART echo (ADR-0016): SM0 RX timing, SM1 TX waveform ---
def xsm_echo_rx(bit_delay=8):
    """SM0 (receiver): sample in_pins[1] at bit-time, accumulate 8 bits (LSB-first),
    then broadcast the byte over XSM + raise IRQ 0. Uses the i2c_target/ps2 JMP-6 pin-
    sampling trick (setbit handler at PC 1 == pin 1)."""
    X, Y, STATUS, ISR = 1, 2, 4, 5
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _nop(d=0): return (0x10 << 26) | ((d & 0x1F) << 8)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s): return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)
    def _wait(pol, idx): return (0x01 << 26) | ((pol & 1) << 8) | (idx & 0xFF)
    def _irq(op, idx): return (0x07 << 26) | ((op & 3) << 19) | ((idx & 3) << 10)
    def _xsm_send(src): return (0x13 << 26) | ((src & 7) << 16)

    p, L = [], {}
    def emit(*ws):
        for w in ws:
            p.append(w)
    def label(n):
        L[n] = len(p)
    def patch(n, w):
        p[L[n]] = w

    # PC 0: skip the setbit handler (which lives at PC 1 == pin 1)
    emit(_jmp(0, 0))                       # patched -> main
    # PC 1..2: setbit handler (reached via JMP 6,1 = "in_pins[1] high")
    emit(_shr(X, 1), _or(X, STATUS))
    label("pthandler"); emit(_jmp(0, 0))   # patched -> next

    label("main")
    emit(_set(STATUS, 0x80), _shr(STATUS, 8))  # STATUS = 0x0080 (set the MSB)
    emit(_set(ISR, 0x80), _shr(ISR, 8))    # ISR = 0x0080 (8-bit counter)
    emit(_wait(1, 1))                      # wait in_pins[1] high (idle)
    emit(_wait(0, 1))                      # wait in_pins[1] low (start)
    emit(_nop(31), _nop(18))               # ~1.5 bit-times (sample mid data-bit-0)

    label("loop")
    emit(_nop(bit_delay))                  # advance ~1 bit-time
    emit(_jmp(6, 1))                       # sample in_pins[1] -> setbit handler
    emit(_shr(X, 1))                       # bit 0 (fall-through)
    emit(_nop(0), _nop(0))                 # pad (match the 3-instruction setbit handler)
    label("next")
    emit(_shr(ISR, 1), _mov(Y, ISR))
    label("ploop"); emit(_jmp(4, 0))       # patched -> loop

    emit(_xsm_send(X))                     # broadcast the received byte
    emit(_irq(0, 0))                       # raise IRQ 0 (wake SM1)
    label("halt"); emit(_jmp(0, 0))        # halt

    patch("pthandler", _jmp(0, L["next"]))
    patch("ploop", _jmp(4, L["loop"]))
    patch("halt", _jmp(0, L["halt"]))
    p[0] = _jmp(0, L["main"])
    return p


async def _drive_uart(dut, byte, bit_time=48):
    """Drive ui_in[1] with a UART 8N1 frame (idle 1, start 0, 8 data LSB-first, stop 1)
    while capturing uo_out. Returns the trace (so the echo's start bit is not missed)."""
    trace = []
    def rd():
        v = 0
        for b in range(8):
            v |= (1 if str(dut.uo_out.value[b]) == "1" else 0) << b
        return v
    dut.ui_in.value = 0xFF                      # idle (high)
    for _ in range(bit_time):
        await RisingEdge(dut.clk); trace.append(rd())
    dut.ui_in.value = 0xFF & ~(1 << 1)          # start bit (low on bit 1)
    for _ in range(bit_time):
        await RisingEdge(dut.clk); trace.append(rd())
    for b in range(8):                          # 8 data bits, LSB-first
        bit = (byte >> b) & 1
        dut.ui_in.value = 0xFF & ~((1 - bit) << 1)
        for _ in range(bit_time):
            await RisingEdge(dut.clk); trace.append(rd())
    dut.ui_in.value = 0xFF                      # stop bit (high)
    for _ in range(bit_time * 12):              # long enough to capture the echoed frame
        await RisingEdge(dut.clk); trace.append(rd())
    return trace


# --- DHT11-style single-wire pulse-width RX (the "not designed for it" demo) ---
def dht11_rx(bits: int = 16, start: int = 0x5BB6):
    """DHT11-style receiver: decode bits distinguished by HIGH-pulse width.

    A DHT11/DHT22 sensor talks on one open-drain wire: the host pulls it low for
    ~18 ms (start), then releases; the sensor ACKs, then sends 40 bits where a 0
    is a 26 us high pulse and a 1 is a 70 us high pulse. This program implements
    the same *receive* skill — measure the high-pulse duration, not the level — on
    a 16-bit frame (the full 40-bit + checksum would not fit the 32-instruction
    imem; the pulse-width decode is the point). `start` is the 16-bit count for the
    start pulse (~18 ms at 60 MHz = 0x5BB6; tests pass a smaller value for speed).

    Pins: out_pins[1] (SM drives the start), in_pins[1] (SM reads the response).
    Registers: X = accumulator, Y = 0x8000 shifted bit counter, ISR = duration
    counter, STATUS = 0x0001 (the increment constant).
    """
    PINS, X, Y, STATUS, ISR = 0, 1, 2, 4, 5
    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _or(d, s):  return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _add(d, s): return (0x09 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _nop(d=0):  return (0x10 << 26) | ((d & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)
    def _wait(pol, idx): return (0x01 << 26) | ((pol & 1) << 8) | (idx & 0xFF)

    p, L = [], {}
    def emit(*ws): p.extend(ws)
    def label(n): L[n] = len(p)
    def patch(n, w): p[L[n]] = w

    # PC 0 -> main; PC 1..2 = the poll count handler (reached via JMP 6,1 = pin 1 high)
    emit(_jmp(0, 0))
    emit(_add(ISR, STATUS))             # PC 1: ISR += 1
    emit(_jmp(0, 0))                    # PC 2 -> poll

    label("main")
    emit(_set(PINS, 0x00))              # start: wire (out_pins[1]) low
    emit(_set(X, (start >> 8) & 0xFF))  # X = start high byte
    emit(_set(ISR, start & 0xFF))       # ISR = start low byte
    emit(_shr(ISR, 8))                  # ISR = low byte
    emit(_or(X, ISR))                   # X = start count
    label("w18"); emit(_nop(31))
    emit(_shr(X, 1))
    label("w18j"); emit(_jmp(2, 0))     # -> w18 while X != 0
    emit(_set(PINS, 0x02))              # release: wire high
    emit(_set(X, 0x00))                 # X = 0 (accumulator)
    emit(_set(Y, 0x80))                 # Y = 0x8000 (16-bit counter)
    emit(_set(STATUS, 0x01))            # STATUS = 0x0100
    emit(_shr(STATUS, 8))               # STATUS = 0x0001
    emit(_wait(0, 1))                   # ACK low
    emit(_wait(1, 1))                   # ACK high

    label("bit")
    emit(_wait(0, 1))                   # bit-start low (50 us)
    emit(_wait(1, 1))                   # high begins
    emit(_set(ISR, 0x00))               # duration counter = 0
    label("poll"); emit(_jmp(6, 1))     # pin 1 high -> PC 1 (count)
    label("polld"); emit(_jmp(0, 0))    # pin low -> done
    label("done")
    emit(_shr(ISR, 8))                  # classify: 0/1 (26 us -> 0, 70 us -> 1)
    emit(_shl(X, 1))
    emit(_or(X, ISR))
    emit(_shr(Y, 1))
    label("bitj"); emit(_jmp(4, 0))     # -> bit while Y != 0

    label("out")
    emit(_mov(PINS, X))                 # out_pins[7:0] = X[15:8]
    label("halt"); emit(_jmp(0, 0))

    p[0] = _jmp(0, L["main"])
    p[2] = _jmp(0, L["poll"])
    patch("w18j", _jmp(2, L["w18"]))
    patch("polld", _jmp(0, L["done"]))
    patch("bitj", _jmp(4, L["bit"]))
    patch("halt", _jmp(0, L["halt"]))
    return p


def _dht11_ref(data: int, bits: int = 16):
    """Reference bit sequence (MSB-first) that the sensor model emits."""
    return [(data >> (bits - 1 - i)) & 1 for i in range(bits)]


@cocotb.test()
async def test_dht11(dut):
    await _setup(dut)
    data = 0xB3A5  # humidity + temp pair (arbitrary; the test just echoes it back)
    bits = _dht11_ref(data)
    # SM0 owns out_pins[0..7] (drives the start on out_pins[1])
    for pin in range(8, 16):
        await host_frame(dut, 0x03, [pin, 0x01])
    prog = dht11_rx(start=0x0010)  # short start pulse for test speed (~12 us)
    for pc, instr in enumerate(prog):
        await host_frame(dut, 0x01, _load_word(0, pc, instr))
    await host_frame(dut, 0x06, [0x01])  # GO

    async def sensor():
        # wait for the start pulse to end (uo_out[1] low -> high)
        for _ in range(200000):
            if str(dut.uo_out.value[1]) == "1":
                break
            await RisingEdge(dut.clk)
        dut._log.info("sensor: start detected")
        await ClockCycles(dut.clk, 2400)       # 40 us release gap
        dut.ui_in.value = 0xFF & ~(1 << 1)     # ACK low
        await ClockCycles(dut.clk, 4800)       # 80 us
        dut.ui_in.value = 0xFF                  # ACK high
        await ClockCycles(dut.clk, 4800)       # 80 us
        dut._log.info("sensor: ACK done, sending bits")
        for i, b in enumerate(bits):
            dut.ui_in.value = 0xFF & ~(1 << 1)  # bit-start low
            await ClockCycles(dut.clk, 3000)    # 50 us
            dut.ui_in.value = 0xFF              # high
            await ClockCycles(dut.clk, 1560 if b == 0 else 4200)  # 26 / 70 us
        dut.ui_in.value = 0xFF & ~(1 << 1)      # end: drive low so the last poll exits
        await ClockCycles(dut.clk, 3000)
        dut._log.info("sensor: all bits sent")

    cocotb.start_soon(sensor())
    await ClockCycles(dut.clk, 200000)
    got = 0
    for b in range(8):
        got |= (1 if str(dut.uo_out.value[b]) == "1" else 0) << b
    want = (data >> 8) & 0xFF  # the high byte (the first 8 bits)
    assert got == want, f"DHT11 high byte {got:#04x} != {want:#04x}"
    dut._log.info(f"DHT11 0x{got:02X} OK")


@cocotb.test()
async def test_echo(dut):
    await _setup(dut)
    for byte in (0x55, 0x33):  # LSB=1 bytes, so the UART start-bit run == one bit period
        await _reset(dut)
        await _load2(dut, xsm_echo_rx(), xsm_emitter())
        got = _uart_check(await _drive_uart(dut, byte))
        assert got == byte, f"echo byte {got:#04x} != {byte:#04x}"
        dut._log.info(f"echo 0x{got:02X} OK")

