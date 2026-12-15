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


def spi_tx(byte: int, delay: int = 4) -> list[int]:
    """SPI master TX, mode 0 (CPOL=0, CPHA=0): SCK=out_pins[0], MOSI=out_pins[1], MSB-first."""
    prog = [_set(PINS, 0x00), _nop(delay)]            # idle: SCK=0, MOSI=0
    for b in range(7, -1, -1):                        # MSB first
        mosi = ((byte >> b) & 1) << 1
        prog += [_set(PINS, mosi)]                    # set MOSI (SCK low)
        prog += [_set(PINS, mosi | 1)]                # SCK high (sample)
        prog += [_set(PINS, mosi)]                    # SCK low
    return prog


def i2c_tx(byte: int, delay: int = 4) -> list[int]:
    """I2C controller TX: START + 8 bits (MSB-first) + ACK + STOP.
    SCL=out_pins[0], SDA=out_pins[1] (both driven via SET PINS)."""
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

