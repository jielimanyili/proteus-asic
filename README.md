# Proteus — a firmware-reprogrammable protocol emulator ASIC

[![gds](https://github.com/jielimanyili/proteus-asic/actions/workflows/gds.yaml/badge.svg)](https://github.com/jielimanyili/proteus-asic/actions/workflows/gds.yaml)
[![test](https://github.com/jielimanyili/proteus-asic/actions/workflows/test.yaml/badge.svg)](https://github.com/jielimanyili/proteus-asic/actions/workflows/test.yaml)

Proteus is a **general-purpose protocol emulator**: a chip that is programmable *after
fabrication* to read pins, write pins, count cycles, and hit timing precisely enough to
implement real protocols — UART, SPI, I2C — in **firmware** rather than fixed logic.

> A Tiny Tapeout project targeting the **8×4 tile** on **IHP SG13 CMOS5L** (`ttihp27a`).

---

## The idea

The chip is **not a CPU**. It is a fixed RTL datapath that is *reprogrammed* by loading a
program into per-SM instruction memory through a byte-serial host interface, then asserting
a `GO` bit. After tape-out, the same silicon can implement any protocol that fits its timing
and I/O envelope — including protocols it was never designed for.

## Architecture

| | |
|---|---|
| State machines | 3 PIO-style SMs (SM0–SM2), each a 4-state sequencer (`FETCH → EXEC → DELAY → WAIT`) |
| Instruction set | 21 opcodes, 32-bit fixed-length word (6-bit opcode at `[31:26]`), 16-bit datapath |
| Instruction memory | 32 × 32-bit instructions per SM (flop-based, 5-bit PC) |
| Registers / SM | 16-bit `X`, `Y`, `ISR`, `OSR`, `STATUS`, carry; `PC`, delay counter, 8-deep call stack |
| FIFOs | 12 total (4 per SM: 2 TX + 2 RX), 8 × 16-bit each |
| Interconnect | 16-bit cross-SM bus (XSM) + 4 global IRQ flags |
| Host interface | byte-serial, 8-bit parallel frames — loads firmware + asserts `GO` |
| Pins | 8 in / 8 out / 8 bidirectional (24 total), per-pin ownership — all banks are SM-drivable/readable |

Opcode map: `JMP` `WAIT` `IN` `OUT` `PUSH` `PULL` `MOV` `IRQ` `SET` `ADD` `SUB` `XOR`
`AND` `OR` `SHL/SHR` `CPY` `NOP` `CALL` `RET` `XSM_SEND` `XSM_RECV`.

`SET PINS, imm8` maps `imm8` to the 8 output pins and drives their output enables — the
primitive that makes firmware-driven pin waveforms concise.

## Protocols (firmware, not hardwired)

The chip ships with example programs that emit real protocol waveforms:

- **UART** — 8N1, LSB-first (`firmware/uart_tx.asm`)
- **SPI** — master TX, **modes 0–3** (CPOL/CPHA), MSB-first (`firmware/spi_tx.asm`)
- **I2C** — **controller** (START/ACK/STOP) and **target** (reads SCL/SDA, ACKs on an address match)
- **USB CRC-16** — the USB CRC polynomial computed in firmware (`usb_crc`)
- **USB NRZI + bit-stuffing** — line coding with a forced transition after 6 consecutive 1s (`usb_nrzi`)
- **DHT11-style single-wire RX** — bits decoded by *high-pulse width* (0 = 26 µs, 1 = 70 µs), a protocol the chip was never designed for (`test/test.py::test_dht11`)

UART, SPI, and I2C run **concurrently** on the three SMs. Programs are assembled from
`firmware/*.asm` by `firmware/assembler.py`, or generated programmatically by
`firmware/progs.py` (which also defines the CRC, NRZI, and I2C-target programs).

## Repository layout

```
.
├── src/            # RTL: project.v (TT wrapper) + protocol_emu.v (the design)
├── test/           # cocotb testbench (drives the host interface, checks the waveforms)
├── firmware/       # example programs + assembler
├── docs/           # Tiny Tapeout documentation page (info.md)
├── info.yaml       # Tiny Tapeout project metadata + pinout
├── WRITEUP.md      # full architecture + verification write-up
└── .github/        # CI: gds (harden/precheck/GL-sim/viewer) + test (cocotb)
```

## Build & test

### CI

Two GitHub Actions workflows run on every push:

- **`gds`** — synthesizes + places-and-routes the GDS (`tt-gds-action@ttihp27a`), then
  runs **precheck**, **gate-level simulation**, and publishes the **viewer**.
- **`test`** — installs Icarus Verilog + cocotb and runs the RTL testbench.

### Locally

```bash
# run the cocotb testbench (needs iverilog + cocotb)
cd test
make            # or: make GATES=yes  (gate-level sim after hardening)
```

The testbench drives the byte-serial host interface, loads a firmware program, asserts
`GO`, captures the pin trace, and checks it against a conformance checker (UART 8N1,
SPI, I2C START/ACK/STOP).

```bash
# assemble an example program
python firmware/assembler.py   # self-tests the assembler
```

## Verification methodology

**"Executable over prose."** Prose specs pin the *interface*; executable references pin
the *semantics*. Correctness is gated by deterministic oracles — never an LLM judge:

1. **Conformance checkers** — small, self-tested encodings of the external protocol
   standards (UART framing, SPI modes, I2C START/ACK/STOP) and the ISA opcode map.
2. **A golden reference RTL** — the executable semantic spec.
3. **Mutation testing** — the harness is proven to *have teeth*: it passes the golden and
   rejects known-bad mutants.

The final RTL passes `iverilog` elaboration, the reprogrammability check, the reset
contract, **0 latches**, and **0 verilator warnings**. The cocotb suite (**20 tests**:
14 protocol + 6 ISA) is green at both RTL and gate level. The design closes at
**47.2% effective utilization** (DRC + LVS clean, `DEFAULT_SIZING.abc` — see WRITEUP §3).

## Reprogrammability

After fabrication, a host (e.g. the RP2350 on the demo board) loads a program through the
byte-serial host interface (`HI_DATA = ui_in[7:0]`, `HI_CLK = uio[0]`, `HI_CS_n = uio[1]`,
frame `[0xA5][cmd][len][payload…][checksum]`) and asserts `GO`. The same silicon therefore
implements UART, SPI, I2C — and, within its timing envelope, protocols it was never
designed for.

## Further reading

- **[WRITEUP.md](WRITEUP.md)** — full architecture, instruction encoding, and verification write-up.
- **[docs/info.md](docs/info.md)** — Tiny Tapeout documentation page (how to test, external hardware).
- **[info.yaml](info.yaml)** — project metadata and pinout.

## License

[Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) (per the SPDX headers in the sources).
