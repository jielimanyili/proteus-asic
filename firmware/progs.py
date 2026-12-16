"""Firmware suite (programmatic): UART/SPI protocol TX programs.

These are the per-artifact tests that ship with the RTL (Phase 4). The .asm files in
this directory are the human-readable examples; the functions here generate the same
encodings and are used by `verify.py`.
"""
from __future__ import annotations

PINS = 0


def _set(dst: int, imm8: int) -> int:
    return (0x08 << 26) | ((dst & 7) << 19) | (imm8 & 0xFF)


def _nop(delay: int = 0) -> int:
    return (0x10 << 26) | ((delay & 0x1F) << 8)


def uart_tx(byte: int, delay: int = 8) -> list[int]:
    """Emit `byte` as UART 8N1 on out_pins[0], LSB-first (SET PINS maps imm8 -> out_pins)."""
    prog = [_set(PINS, 0x01), _nop(delay)]            # idle
    prog += [_set(PINS, 0x00), _nop(delay)]           # start bit
    for b in range(8):
        prog += [_set(PINS, (byte >> b) & 1), _nop(delay)]  # data, LSB-first
    prog += [_set(PINS, 0x01), _nop(delay)]           # stop bit
    return prog


def spi_tx(byte: int, mode: int = 0, delay: int = 4) -> list[int]:
    """SPI master TX, MSB-first. mode 0-3 = (CPOL<<1)|CPHA; SCK=out_pins[0], MOSI=out_pins[1].

    One instruction per bit phase (no per-bit NOP: the clock divider sets the rate),
    with a single idle NOP so the testbench catches the idle SCK level. 26 instructions.
    """
    cpol = (mode >> 1) & 1
    cpha = mode & 1
    idle = cpol
    prog = [_set(PINS, idle), _nop(delay)]  # idle: SCK=idle, MOSI=0
    prev = 0
    for b in range(7, -1, -1):           # MSB first
        mosi = ((byte >> b) & 1) << 1
        if cpha == 0:
            prog += [_set(PINS, mosi | idle)]          # set MOSI (SCK idle)
            prog += [_set(PINS, mosi | (1 - idle))]    # SCK toggle (leading, sample)
            prog += [_set(PINS, mosi | idle)]          # SCK back (trailing)
        else:
            prog += [_set(PINS, prev | (1 - idle))]    # SCK toggle (leading)
            prog += [_set(PINS, mosi | (1 - idle))]    # set MOSI (SCK held)
            prog += [_set(PINS, mosi | idle)]          # SCK back (trailing, sample)
        prev = mosi
    return prog


def usb_crc(byte: int) -> list[int]:
    """USB CRC-16 (poly 0x8005 reflected -> 0xA001) of one byte.

    Computes the CRC in X (init 0xFFFF, LSB-first) with a looped 8-iteration bit
    loop bounded by a shifted-1 counter in ISR, and outputs a 0xAA marker, then the
    CRC high byte and low byte, on out_pins[0..7]. 28 instructions — fits the
    32-instruction imem. The `crc16` reference is in loop_core.conformance.
    """
    PINS, X, Y, STATUS, ISR, OSR = 0, 1, 2, 4, 5, 6

    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _and(d, s): return (0x0C << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s):  return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _xor(d, s): return (0x0B << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)

    prog = []
    prog += [_set(STATUS, 1), _shr(STATUS, 8)]                      # STATUS = 1 (LSB mask)
    prog += [_set(X, 0xFF), _set(Y, 0xFF), _shr(Y, 8), _or(X, Y)]   # X = 0xFFFF
    prog += [_set(OSR, 0xA0), _set(Y, 1), _shr(Y, 8), _or(OSR, Y)]  # OSR = 0xA001
    prog += [_set(Y, byte), _shr(Y, 8)]                             # Y = byte
    prog += [_xor(X, Y)]                                            # crc ^= byte
    prog += [_set(ISR, 0x80), _shr(ISR, 8)]                         # ISR = 0x80 (8 iters)
    loop = len(prog)
    prog += [_mov(Y, X), _and(Y, STATUS), _shr(X, 1)]               # Y = LSB; X >>= 1
    prog += [_jmp(3, 0)]                                            # patched: skip XOR if Y==0
    prog += [_xor(X, OSR)]                                          # X ^= 0xA001
    prog[len(prog) - 2] = _jmp(3, len(prog))
    prog += [_shr(ISR, 1), _mov(Y, ISR), _jmp(4, loop)]             # counter; loop while Y!=0
    prog += [_set(PINS, 0xAA), _mov(PINS, X), _shl(X, 8), _mov(PINS, X)]  # marker, hi, lo
    prog += [_jmp(0, len(prog))]                                    # halt
    return prog


def usb_nrzi(byte: int) -> list[int]:
    """USB-LS NRZI line-coding + bit-stuffing of one byte, LSB-first.

    Emits the level (0/1) on out_pins[0] as a sequence of ``MOV PINS, Y`` writes:
    the idle/start level (1), then one level per data bit, plus a forced
    (stuffed) transition after every 6 consecutive 1s. The
    ``_make_usb_nrzi_checker`` reference is in loop_core.conformance. 32 instructions.

    Register plan:
        OSR    = data with a sentinel bit 8 (loop bound: shifts out LSB-first)
        Y      = level in bit 8 (``MOV PINS, Y`` writes Y[15:8] -> out_pins)
        X      = scratch (the current bit / count)
        ISR    = run length as a shifted-1 (1,2,4,8,16,32,64; 64 == 6 ones)
        STATUS = 0x0100 (level-toggle XOR constant)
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

    p: list[int] = []
    labels: dict[str, int] = {}

    def emit(*ws: int) -> None:
        for w in ws:
            p.append(w)

    def label(name: str) -> None:
        labels[name] = len(p)

    def patch(name: str, w: int) -> None:
        p[labels[name]] = w

    emit(_set(Y, 1))                                   # Y = 0x0100: level = 1
    emit(_set(STATUS, 1))                              # STATUS = 0x0100 (toggle)
    emit(_set(ISR, 1), _shr(ISR, 8))                   # ISR = 1 (run length base)
    emit(_set(OSR, 1))                                 # OSR = 0x0100 (sentinel in bit 8)
    emit(_set(X, byte), _shr(X, 8))                    # X = byte
    emit(_or(OSR, X))                                  # OSR = 0x0100 | byte
    emit(_mov(PINS, Y))                                # output idle/start level (1)

    label("loop")
    emit(_mov(X, OSR), _shr(X, 1))                     # X = OSR >> 1
    label("pchk"); emit(_jmp(1, 0))                    # if X == 0 (only sentinel left) -> done
    emit(_out(X, 1))                                   # X = LSB, OSR >>= 1
    label("pone"); emit(_jmp(2, 0))                    # if bit == 1 -> one
    emit(_xor(Y, STATUS))                              # bit == 0: toggle level
    emit(_set(ISR, 1), _shr(ISR, 8))                   # reset run length
    label("pout"); emit(_jmp(0, 0))                    # -> out

    label("one")
    emit(_shl(ISR, 1), _mov(X, ISR), _shr(X, 6))       # run <<= 1; X = 1 if run == 64
    label("pstf"); emit(_jmp(2, 0))                    # if run == 64 (6 ones) -> stuff
    label("pout1"); emit(_jmp(0, 0))                   # else -> out

    label("stuff")
    emit(_mov(PINS, Y))                                # output the 6th 1 (no transition)
    emit(_xor(Y, STATUS))                              # toggle level
    emit(_set(ISR, 1), _shr(ISR, 8))                   # reset run length
    emit(_mov(PINS, Y))                                # output stuffed 0 (transition)
    label("ploop2"); emit(_jmp(0, 0))                  # -> loop

    label("out"); emit(_mov(PINS, Y))                  # output level
    label("ploop"); emit(_jmp(0, 0))                   # -> loop
    label("done"); emit(_jmp(0, 0))                    # halt

    patch("pchk", _jmp(1, labels["done"]))
    patch("pone", _jmp(2, labels["one"]))
    patch("pout", _jmp(0, labels["out"]))
    patch("pstf", _jmp(2, labels["stuff"]))
    patch("pout1", _jmp(0, labels["out"]))
    patch("ploop2", _jmp(0, labels["loop"]))
    patch("ploop", _jmp(0, labels["loop"]))
    patch("done", _jmp(0, labels["done"]))
    return p


def i2c_target(addr: int, ack_pin: int = 1) -> list[int]:
    """I2C target (firmware): read SCL/SDA and ACK when the address matches.

    Pins (logical demo): SCL = in_pins[0], SDA = in_pins[1], ACK = out_pins[ack_pin].
    The target waits for a START (SDA fall while SCL high), clocks in 8 address bits
    (MSB-first, sampling SDA while SCL is high), and drives the ACK pin high when the
    received byte equals `addr` (7-bit address << 1 | R/W).

    The SDA sample uses ``JMP 6`` (cond = pin value), whose pin index is the jump
    target's low 5 bits — so the ``setbit`` handler is aligned to PC & 0x1F == 1
    (pin 1 == SDA). A loop counter in ISR (shifted 0x80) bounds the 8-bit read.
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

    p: list[int] = []
    L: dict[str, int] = {}

    def emit(*ws: int) -> None:
        for w in ws:
            p.append(w)

    def label(n: str) -> None:
        L[n] = len(p)

    def patch(n: str, w: int) -> None:
        p[L[n]] = w

    # PC 0: skip the SDA==1 handler (which lives at PC 1 == pin 1, the SDA pin)
    emit(_jmp(0, 0))                                   # patched -> main
    # PC 1..3: setbit handler (reached via JMP 6,1 = "SDA (pin 1) is high")
    emit(_shl(X, 1), _or(X, STATUS))                   # X = (X<<1) | 1
    label("pthandler"); emit(_jmp(0, 0))               # patched -> next

    label("main")
    emit(_set(PINS, 0))                                # ACK = 0 (idle)
    emit(_set(STATUS, 1), _shr(STATUS, 8))             # STATUS = 1 (constant)
    emit(_set(ISR, 0x80), _shr(ISR, 8))                # ISR = 0x0080 (loop counter, bit 7)
    emit(_wait(1, 0))                                  # wait SCL high (idle)
    emit(_wait(0, 1))                                  # wait SDA low (START)

    label("loop")
    emit(_wait(0, 0))                                  # wait SCL low (controller sets up the bit)
    emit(_wait(1, 0))                                  # wait SCL high (bit valid)
    emit(_jmp(6, 1))                                   # sample SDA (pin 1) -> handler at PC 1
    emit(_shl(X, 1))                                   # bit 0 (fall-through: SDA == 0)
    label("next")
    emit(_shr(ISR, 1), _mov(Y, ISR))                   # counter >>= 1
    label("ploop"); emit(_jmp(4, 0))                   # loop while Y != 0

    emit(_set(Y, addr), _shr(Y, 8))                    # Y = expected addr
    label("pnoack"); emit(_jmp(5, 0))                  # if X != Y -> noack
    emit(_set(PINS, 1 << ack_pin))                     # ACK high
    label("noack")
    emit(_wait(1, 0))                                  # wait SCL high (ACK clock / stop)
    emit(_wait(1, 1))                                  # wait SDA high (STOP)
    label("prestart"); emit(_jmp(0, 0))                # restart

    patch("pthandler", _jmp(0, L["next"]))
    patch("ploop", _jmp(4, L["loop"]))
    patch("pnoack", _jmp(5, L["noack"]))
    patch("prestart", _jmp(0, L["loop"]))
    # the very first instruction (PC 0) jumps to main
    p[0] = _jmp(0, L["main"])
    return p


def i2c_tx(byte: int, delay: int = 4) -> list[int]:
    """I2C controller TX: START + 8 bits (MSB-first) + ACK + STOP.
    SCL=out_pins[0], SDA=out_pins[1] (both driven via SET PINS). 27 instructions.
    """
    prog = [_set(PINS, 0x03), _nop(delay)]            # idle: SCL=1, SDA=1
    prog += [_set(PINS, 0x01), _nop(delay)]           # START: SCL=1, SDA=0
    for b in range(7, -1, -1):                        # MSB first
        sda = ((byte >> b) & 1) << 1
        prog += [_set(PINS, sda)]                     # SCL=0, SDA=bit
        prog += [_set(PINS, sda | 1)]                 # SCL=1, SDA=bit
    prog += [_set(PINS, 0x00), _nop(delay)]           # ACK: SCL=0, SDA=0
    prog += [_set(PINS, 0x01)]                        # SCL=1, SDA=0 (target ACK)
    prog += [_set(PINS, 0x00), _nop(delay)]           # STOP prelude: SCL=0, SDA=0
    prog += [_set(PINS, 0x01)]                        # SCL=1, SDA=0
    prog += [_set(PINS, 0x03)]                        # SDA rises while SCL high -> STOP
    return prog


def manchester(byte: int) -> list[int]:
    """Manchester (IEEE 802.3) TX of one byte, LSB-first, on out_pins[0].

    bit 1 -> low->high (0,1); bit 0 -> high->low (1,0). Two symbols per bit. The loop
    is the NRZI-style OSR-sentinel + ``OUT`` shape (which provably passes gate-level
    synthesis). 20 instructions. The ``_make_manchester_checker`` reference is in
    loop_core.conformance.
    """
    PINS, X, Y, OSR = 0, 1, 2, 6

    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s):  return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _out(d, n): return (0x03 << 26) | ((d & 7) << 16) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)

    p: list[int] = []
    labels: dict[str, int] = {}

    def emit(*ws: int) -> None:
        for w in ws:
            p.append(w)

    def label(name: str) -> None:
        labels[name] = len(p)

    def patch(name: str, w: int) -> None:
        p[labels[name]] = w

    emit(_set(OSR, 1))                                 # OSR = 0x0100 (sentinel)
    emit(_set(X, byte), _shr(X, 8))                    # X = byte
    emit(_or(OSR, X))                                  # OSR = 0x0100 | byte

    label("loop")
    emit(_mov(X, OSR), _shr(X, 1))                     # X = OSR >> 1
    label("pchk"); emit(_jmp(1, 0))                    # if X == 0 -> done
    emit(_out(X, 1))                                   # X = LSB, OSR >>= 1
    label("pone"); emit(_jmp(2, 0))                    # if X != 0 (bit 1) -> one
    # bit 0: high->low
    emit(_set(Y, 1), _mov(PINS, Y))                    # output 1
    emit(_set(Y, 0), _mov(PINS, Y))                    # output 0
    label("ploop0"); emit(_jmp(0, 0))                  # -> loop
    # bit 1: low->high
    label("one")
    emit(_set(Y, 0), _mov(PINS, Y))                    # output 0
    emit(_set(Y, 1), _mov(PINS, Y))                    # output 1
    label("ploop1"); emit(_jmp(0, 0))                  # -> loop
    label("done"); emit(_jmp(0, 0))                    # halt

    patch("pchk", _jmp(1, labels["done"]))
    patch("pone", _jmp(2, labels["one"]))
    patch("ploop0", _jmp(0, labels["loop"]))
    patch("ploop1", _jmp(0, labels["loop"]))
    patch("done", _jmp(0, labels["done"]))
    return p


def ps2_host() -> list[int]:
    """PS/2 host (receive): read an 11-bit keyboard frame — start (0), 8 data bits
    LSB-first, odd parity, stop (1) — on CLK=in_pins[0], DATA=in_pins[1], and drive the
    received scan code onto out_pins[7:0].

    The byte is built LSB-first with SHL+set-LSB (via the ``JMP 6`` pin-sample trick,
    same as ``i2c_target``), so it lands bit-reversed in X[7:0]; a final ``SHL 8`` moves
    it to X[15:8] for the ``MOV PINS`` output. 19 instructions. The ``_make_ps2_checker``
    reference is in loop_core.conformance.
    """
    PINS, X, Y, STATUS, ISR = 0, 1, 2, 4, 5

    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s):  return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)
    def _wait(pol, idx): return (0x01 << 26) | ((pol & 1) << 8) | (idx & 0xFF)

    p: list[int] = []
    labels: dict[str, int] = {}

    def emit(*ws: int) -> None:
        for w in ws:
            p.append(w)

    def label(name: str) -> None:
        labels[name] = len(p)

    def patch(name: str, w: int) -> None:
        p[labels[name]] = w

    # PC 0: jump over the setbit handler (which lives at PC 1 == pin 1 == DATA)
    emit(_jmp(0, 0))
    # PC 1..2: setbit handler (reached via JMP 6,1 = "DATA (pin 1) is high")
    emit(_shl(X, 1), _or(X, STATUS))
    label("pthandler"); emit(_jmp(0, 0))

    label("main")
    emit(_set(STATUS, 1), _shr(STATUS, 8))            # STATUS = 1
    emit(_set(ISR, 0x80), _shr(ISR, 8))               # ISR = 0x0080 (8-bit counter)
    emit(_wait(1, 0))                                 # wait CLK high (idle)
    emit(_wait(0, 0))                                 # wait CLK low (start bit)

    label("loop")
    emit(_wait(1, 0))                                 # wait CLK high
    emit(_wait(0, 0))                                 # wait CLK low (bit valid)
    emit(_jmp(6, 1))                                  # sample DATA (pin 1) -> setbit if high
    emit(_shl(X, 1))                                  # bit 0 (fall-through)
    label("next")
    emit(_shr(ISR, 1), _mov(Y, ISR))                  # counter >>= 1
    label("ploop"); emit(_jmp(4, 0))                  # loop while Y != 0

    emit(_shl(X, 8))                                  # move the byte to X[15:8]
    emit(_mov(PINS, X))                               # out_pins = X[15:8] (reversed scan code)
    label("halt"); emit(_jmp(0, 0))                   # halt

    patch("pthandler", _jmp(0, labels["next"]))
    patch("ploop", _jmp(4, labels["loop"]))
    patch("halt", _jmp(0, labels["halt"]))
    p[0] = _jmp(0, labels["main"])
    return p


def lin_pid(id6: int) -> int:
    """LIN PID: 6-bit ID + P0/P1 parity (P0 = ID0^ID1^ID2^ID4, P1 = ~(ID1^ID3^ID4^ID5))."""
    i = id6 & 0x3F
    p0 = ((i >> 0) ^ (i >> 1) ^ (i >> 2) ^ (i >> 4)) & 1
    p1 = 1 - (((i >> 1) ^ (i >> 3) ^ (i >> 4) ^ (i >> 5)) & 1)
    return i | (p0 << 6) | (p1 << 7)


def lin_header(id6: int, delay: int = 4) -> list[int]:
    """LIN master header on out_pins[0]: break (13+ dominant bit-times) + delimiter
    (1 recessive) + sync (0x55) + PID, each byte sent as UART 8N1 (LSB-first).

    The two bytes are *framed* into the OSR as 10-bit values (``(1<<9)|(byte<<1)``,
    i.e. start 0 + 8 data + stop 1) and shifted out LSB-first by a uniform
    7-instruction bit loop, so every bit (start/data/stop) has the same period — which
    is what lets a fixed-bit-period UART decoder recover them. 30 instructions. The
    ``_make_lin_checker`` reference is in loop_core.conformance.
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

    p: list[int] = []
    # break: >= 13 dominant bit-times via a shifted-sentinel counter loop (~562 cycles)
    p += [_set(PINS, 0)]
    p += [_set(X, 0x08)]                  # X = 0x0800 (break counter, 12 iterations)
    break_loop = len(p)
    p += [_nop(31), _shr(X, 1), _jmp(2, break_loop)]
    p += [_set(PINS, 1), _nop(delay)]     # delimiter
    p += load16(fs)
    p += [_set(X, 2), _shr(X, 8)]         # byte counter X = 2
    byte_loop = len(p)
    p += [_set(ISR, 0x02)]                # bit counter ISR = 0x0200 (10 bits)
    bit_loop = len(p)
    p += [_out(Y, 1), _shl(Y, 8), _mov(PINS, Y), _nop(delay)]
    p += [_shr(ISR, 1), _mov(Y, ISR), _jmp(4, bit_loop)]
    p += [_shr(X, 1)]
    pdone = len(p)
    p += [_jmp(1, 0)]                     # patched -> done
    p += load16(fp)
    p += [_jmp(0, byte_loop)]
    done = len(p)
    p += [_jmp(0, done)]
    p[pdone] = _jmp(1, done)
    return p


def one_wire(byte: int, delay: int = 4) -> list[int]:
    """1-Wire master TX on out_pins[0] (open-drain single wire, scaled timing):
    reset (long low) + write SKIP ROM (0xCC) + write `byte`, LSB-first.

    Each bit is a write slot: pull the line low for ~14 cycles (write-1) or ~71
    cycles (write-0), then release. Timing is scaled (real 1-Wire is microsecond-scale;
    only the *relative* write-1/write-0 durations matter for decoding). 26 instructions.
    The ``_make_onewire_checker`` reference is in loop_core.conformance.
    """
    PINS, X, Y, ISR, OSR = 0, 1, 2, 5, 6

    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _nop(d=0): return (0x10 << 26) | ((d & 0x1F) << 8)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s): return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _out(d, n): return (0x03 << 26) | ((d & 7) << 16) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)

    p: list[int] = []
    labels: dict[str, int] = {}

    def emit(*ws: int) -> None:
        for w in ws:
            p.append(w)

    def label(n: str) -> None:
        labels[n] = len(p)

    def patch(n: str, w: int) -> None:
        p[labels[n]] = w

    emit(_set(PINS, 0))                       # reset: pull low
    emit(_set(X, 0x08))                       # X = 0x0800 (reset counter)
    label("rloop"); emit(_nop(31), _shr(X, 1))
    label("prj"); emit(_jmp(2, 0))            # patched -> rloop
    emit(_set(PINS, 1), _nop(delay))          # release + presence window
    emit(_set(OSR, 0xCC), _shr(OSR, 8))       # OSR = 0x00CC
    emit(_set(X, byte), _or(OSR, X))          # OSR = (byte << 8) | 0xCC
    emit(_set(ISR, 0x80))                     # bit counter = 0x8000 (16 bits)
    label("wloop")
    emit(_out(X, 1))                          # X = bit, OSR >>= 1
    label("pw1"); emit(_jmp(2, 0))            # patched -> write1
    emit(_set(PINS, 0), _nop(31), _nop(25), _set(PINS, 1))   # write-0 (long low)
    label("pnx"); emit(_jmp(0, 0))            # patched -> next
    label("write1")
    emit(_set(PINS, 0), _nop(4), _set(PINS, 1))               # write-1 (short low)
    label("next")
    emit(_shr(ISR, 1), _mov(Y, ISR))
    label("pwl"); emit(_jmp(4, 0))            # patched -> wloop
    label("done"); emit(_jmp(0, 0))           # halt

    patch("prj", _jmp(2, labels["rloop"]))
    patch("pw1", _jmp(2, labels["write1"]))
    patch("pnx", _jmp(0, labels["next"]))
    patch("pwl", _jmp(4, labels["wloop"]))
    patch("done", _jmp(0, labels["done"]))
    return p


def xsm_producer(byte: int) -> list[int]:
    """SM0 (controller) of the cross-SM demo: broadcast `byte` on the XSM bus, then
    raise IRQ 0 to wake SM1. 5 instructions."""
    X = 1

    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _irq(op, idx): return (0x07 << 26) | ((op & 3) << 19) | ((idx & 3) << 10)
    def _xsm_send(src): return (0x13 << 26) | ((src & 7) << 16)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)

    return [_set(X, byte), _shr(X, 8), _xsm_send(X), _irq(0, 0), _jmp(0, 4)]


def xsm_emitter(delay: int = 8) -> list[int]:
    """SM1 (transmitter) of the cross-SM demo: wait for IRQ 0, latch the XSM byte, and
    emit it as UART 8N1 (framed) on out_pins[0]. 17 instructions."""
    PINS, X, Y, ISR, OSR = 0, 1, 2, 5, 6

    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _nop(d=0): return (0x10 << 26) | ((d & 0x1F) << 8)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s): return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _out(d, n): return (0x03 << 26) | ((d & 7) << 16) | ((n & 0x1F) << 8)
    def _irq(op, idx): return (0x07 << 26) | ((op & 3) << 19) | ((idx & 3) << 10)
    def _xsm_recv(dst): return (0x14 << 26) | ((dst & 7) << 19)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x1F)

    p: list[int] = []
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
