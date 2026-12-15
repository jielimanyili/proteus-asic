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
    """SPI master TX, MSB-first. mode 0-3 = (CPOL<<1)|CPHA; SCK=out_pins[0], MOSI=out_pins[1]."""
    cpol = (mode >> 1) & 1
    cpha = mode & 1
    idle = cpol
    prog = [_set(PINS, idle), _nop(delay)]            # idle: SCK=idle, MOSI=0
    prev = 0
    for b in range(7, -1, -1):                        # MSB first
        mosi = ((byte >> b) & 1) << 1
        if cpha == 0:
            prog += [_set(PINS, mosi | idle), _nop(delay)]          # set MOSI (SCK idle)
            prog += [_set(PINS, mosi | (1 - idle)), _nop(delay)]    # SCK toggle (leading, sample)
            prog += [_set(PINS, mosi | idle), _nop(delay)]          # SCK back (trailing)
        else:
            prog += [_set(PINS, prev | (1 - idle)), _nop(delay)]    # SCK toggle (leading)
            prog += [_set(PINS, mosi | (1 - idle)), _nop(delay)]    # set MOSI (SCK held)
            prog += [_set(PINS, mosi | idle), _nop(delay)]          # SCK back (trailing, sample)
        prev = mosi
    return prog


def usb_crc(byte: int) -> list[int]:
    """USB CRC-16 (poly 0x8005 reflected -> 0xA001) of one byte.

    Computes the CRC in X (init 0xFFFF, LSB-first) and outputs a 0xAA marker, then
    the CRC low byte and high byte, on out_pins[0..7]. 56 instructions — fits the
    64-instruction imem. The `crc16` reference is in loop_core.conformance.
    """
    PINS, X, Y, ISR, OSR = 0, 1, 2, 5, 6

    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _and(d, s): return (0x0C << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _or(d, s):  return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _xor(d, s): return (0x0B << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x3F)

    prog = []
    prog += [_set(X, 0xFF), _set(Y, 0xFF), _shr(Y, 8), _or(X, Y)]      # X = 0xFFFF
    prog += [_set(ISR, 1), _shr(ISR, 8)]                              # ISR = 1
    prog += [_set(OSR, 0xA0), _set(Y, 1), _shr(Y, 8), _or(OSR, Y)]    # OSR = 0xA001
    prog += [_set(Y, byte), _shr(Y, 8)]                               # Y = byte
    prog += [_xor(X, Y)]                                              # crc ^= byte
    for _ in range(8):                                                # unrolled: 8 bits
        prog += [_mov(Y, X), _and(Y, ISR), _shr(X, 1)]                # Y = LSB; X >>= 1
        skip = len(prog)
        prog += [_jmp(3, 0)]                                          # patched: skip XOR if Y==0
        prog += [_xor(X, OSR)]                                        # X ^= 0xA001
        prog[skip] = _jmp(3, len(prog))
    prog += [_set(PINS, 0xAA), _mov(PINS, X), _shl(X, 8), _mov(PINS, X)]  # marker, hi, lo
    return prog


def usb_nrzi(byte: int) -> list[int]:
    """USB-LS NRZI line-coding + bit-stuffing of one byte, LSB-first.

    Emits the level (0/1) on out_pins[0] as a sequence of ``MOV PINS, Y`` writes:
    the idle/start level (1), then one level per data bit, plus a forced
    (stuffed) transition after every 6 consecutive 1s. The ``_make_usb_nrzi_checker``
    reference is in loop_core.conformance. 40 instructions.

    Register plan (4 data registers + STATUS, which is a full r/w reg):
        OSR    = data with a sentinel bit 8 (loop bound: shifts out LSB-first)
        X      = scratch (the current bit / count / level)
        Y      = level in bit 8 (``MOV PINS, Y`` writes Y[15:8] -> out_pins)
        ISR    = run length as a shifted-1 (1,2,4,8,16,32,64; 64 == 6 ones)
        STATUS = constant 1 (count reset base)
    """
    PINS, X, Y, STATUS, ISR, OSR = 0, 1, 2, 4, 5, 6

    def _set(d, i): return (0x08 << 26) | ((d & 7) << 19) | (i & 0xFF)
    def _mov(d, s): return (0x06 << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _out(d, n): return (0x03 << 26) | ((d & 7) << 16) | ((n & 0x1F) << 8)
    def _or(d, s):  return (0x0D << 26) | ((d & 7) << 19) | ((s & 7) << 16)
    def _shl(d, n): return (0x0E << 26) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _shr(d, n): return (0x0E << 26) | (1 << 22) | ((d & 7) << 19) | ((n & 0x1F) << 8)
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x7F)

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
    emit(_set(STATUS, 1), _shr(STATUS, 8))             # STATUS = 1 (constant)
    emit(_mov(ISR, STATUS))                            # ISR = 1 (run length base = 0 ones)
    emit(_set(OSR, 1))                                 # OSR = 0x0100 (sentinel in bit 8)
    emit(_set(X, byte), _shr(X, 8))                    # X = byte
    emit(_or(OSR, X))                                  # OSR = 0x0100 | byte
    emit(_mov(PINS, Y))                                # output idle/start level (1)

    label("loop")
    emit(_mov(X, OSR), _shr(X, 1))                     # X = OSR >> 1
    label("pchk"); emit(_jmp(1, 0))                    # if X == 0 (only sentinel left) -> done
    emit(_out(X, 1))                                   # X = LSB, OSR >>= 1
    label("pone"); emit(_jmp(2, 0))                    # if bit == 1 -> one
    emit(_mov(X, Y), _shr(X, 8))                       # X = level
    label("ps0"); emit(_jmp(2, 0))                     # if level == 1 -> s0
    emit(_set(Y, 1))                                   # level = 1 (was 0)
    label("pzr"); emit(_jmp(0, 0))                     # -> zr
    label("s0"); emit(_set(Y, 0))                      # level = 0 (was 1)
    label("zr"); emit(_mov(ISR, STATUS))               # reset run length (= 1)
    label("pout0"); emit(_jmp(0, 0))                   # -> out

    label("one")
    emit(_shl(ISR, 1), _mov(X, ISR), _shr(X, 6))       # run <<= 1; X = 1 if run == 64
    label("pstf"); emit(_jmp(2, 0))                    # if run == 64 (6 ones) -> stuff
    label("pout1"); emit(_jmp(0, 0))                   # else -> out
    label("stuff")
    emit(_mov(PINS, Y))                                # output the 6th 1 (no transition)
    emit(_mov(X, Y), _shr(X, 8))
    label("ps1"); emit(_jmp(2, 0))                     # if level == 1 -> s1
    emit(_set(Y, 1))
    label("psd"); emit(_jmp(0, 0))                     # -> sd
    label("s1"); emit(_set(Y, 0))
    label("sd"); emit(_mov(ISR, STATUS))               # reset run length
    emit(_mov(PINS, Y))                                # output stuffed 0 (transition)
    label("ploop2"); emit(_jmp(0, 0))                  # -> loop

    label("out"); emit(_mov(PINS, Y))                  # output level
    label("ploop"); emit(_jmp(0, 0))                   # -> loop
    label("done"); emit(_jmp(0, 0))                    # halt

    patch("pchk", _jmp(1, labels["done"]))
    patch("pone", _jmp(2, labels["one"]))
    patch("ps0", _jmp(2, labels["s0"]))
    patch("pzr", _jmp(0, labels["zr"]))
    patch("pout0", _jmp(0, labels["out"]))
    patch("pstf", _jmp(2, labels["stuff"]))
    patch("pout1", _jmp(0, labels["out"]))
    patch("ps1", _jmp(2, labels["s1"]))
    patch("psd", _jmp(0, labels["sd"]))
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
    def _jmp(c, t): return (0x00 << 26) | ((c & 0xF) << 8) | (t & 0x7F)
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
    SCL=out_pins[0], SDA=out_pins[1] (both driven via SET PINS)."""
    prog = [_set(PINS, 0x03), _nop(delay)]            # idle: SCL=1, SDA=1
    prog += [_set(PINS, 0x01), _nop(delay)]           # START: SCL=1, SDA=0
    for b in range(7, -1, -1):                        # MSB first
        sda = ((byte >> b) & 1) << 1
        prog += [_set(PINS, sda), _nop(delay)]                     # SCL=0, SDA=bit
        prog += [_set(PINS, sda | 1), _nop(delay)]                 # SCL=1, SDA=bit
    prog += [_set(PINS, 0x00), _nop(delay)]           # ACK: SCL=0, SDA=0
    prog += [_set(PINS, 0x01), _nop(delay)]                        # SCL=1, SDA=0 (target ACK)
    prog += [_set(PINS, 0x00), _nop(delay)]           # STOP prelude: SCL=0, SDA=0
    prog += [_set(PINS, 0x01), _nop(delay)]                        # SCL=1, SDA=0
    prog += [_set(PINS, 0x03), _nop(delay)]                        # SDA rises while SCL high -> STOP
    return prog

