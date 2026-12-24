# Proteus: general-purpose protocol emulator ASIC

Proteus is a firmware-reprogrammable protocol emulator: a chip programmable after
fabrication to read/write pins, count cycles, and hit timing precisely enough to
implement real protocols (UART, SPI, I2C) in firmware.

- **3 PIO-style state machines** (SM0–SM2), each with X/Y/ISR/OSR/STATUS registers,
  a delay counter, and an 8-deep stack.
- **32-bit instruction set** (21 opcodes), fixed-length, 6-bit opcode at [31:26].
- **Byte-serial host interface**: load a program into per-SM instruction memory via
  `HI_DATA=ui_in[7:0]`, `HI_CLK=uio[0]`, `HI_CS_n=uio[1]`, then assert `GO`.

## How to test

The demo board (RP2350) loads a firmware program through the host interface, sets
`GO`, and the chip emits the protocol waveform on `uo_out`. Example firmware for
UART/SPI/I2C (and the USB/PS/2/Manchester/LIN/1-Wire/DHT11-style programs generated
in `test/test.py`) is in `firmware/`; the assembler is `firmware/assembler.py`. The
cocotb suite in `test/` (20 tests: 14 protocol + 6 ISA) loads each program and checks
the decoded waveform/byte against a reference.

## External hardware

I2C requires external pull-ups to 3.3 V on SDA/SCL (e.g. 4.7 kΩ).
