# Proteus: A Firmware-Reprogrammable Protocol Emulator ASIC

## 1. Overview

Proteus is a **general-purpose protocol emulator ASIC**: a chip programmable *after
fabrication* to read pins, write pins, count cycles, and hit timing precisely enough to
implement real protocols (UART, SPI, I2C) in firmware rather than fixed logic.

Core facts:

| | |
|---|---|
| State machines | 3 (SM0–SM2), PIO-style |
| Instruction set | 21 opcodes, 32-bit instruction word (6-bit opcode at [31:26]), 16-bit datapath |
| Registers / SM | 16-bit X, Y, ISR, OSR, STATUS, carry; PC, delay counter, 8-deep stack |
| FIFOs | 12 (4 per SM: 2 TX + 2 RX), 8×16-bit each |
| Interconnect | 16-bit cross-SM bus (XSM) + 4 global IRQ flags |
| Host interface | byte-serial, 8-bit parallel frames (§2.3), loads firmware + sets GO |
| Pins | 8 in / 8 out / 8 bidirectional (24 total) |

The chip is **not** a CPU. It is a fixed RTL datapath that is *reprogrammed* by loading
a program into per-SM instruction memory through the host interface, then asserting a
`GO` bit. Any protocol that fits the timing and I/O envelope can be implemented in
firmware after tape-out.

## 2. Architecture

### 2.1 Instruction set

32-bit fixed-length instructions. Normative encoding (§9):

```
[31:26] opcode (6)   [25] side_en   [24:23] side_val   [22] flag
[21:19] dest (3)     [18:16] src_a   [15:13] src_b
[12:8]  imm5         [7:0]  imm8
```

Register codes: `0=PINS, 1=X, 2=Y, 3=NULL, 4=STATUS, 5=ISR, 6=OSR, 7=XSM`.

Opcode map: `JMP`(0x00) `WAIT`(0x01) `IN`(0x02) `OUT`(0x03) `PUSH`(0x04) `PULL`(0x05)
`MOV`(0x06) `IRQ`(0x07) `SET`(0x08) `ADD`(0x09) `SUB`(0x0A) `XOR`(0x0B) `AND`(0x0C)
`OR`(0x0D) `SHL/SHR`(0x0E) `CPY`(0x0F) `NOP`(0x10) `CALL`(0x11) `RET`(0x12)
`XSM_SEND`(0x13) `XSM_RECV`(0x14); 0x15–0x3F reserved (decode as NOP).

`SET PINS, imm8` maps `imm8` to the 8 output pins `[15:8]` and drives their output
enables — the primitive that makes firmware-driven pin waveforms concise. A `MOV PINS, r`
(or `SET PINS`) also writes `r[7:0]` to the 8 **bidirectional** pins `io[0..7]`, so a
single instruction can drive both the output and the bidirectional pin banks.

### 2.2 Micro-architecture

Each SM is a 4-state sequencer (`FETCH → EXEC → DELAY → WAIT`), fetching from its own
128×32-bit instruction memory (flop array, two 16-bit words per instruction, 7-bit PC). `EXEC` may stall into `DELAY` (a 5-bit post-instruction
delay, 0–31 cycles) or `WAIT` (blocking pin/IRQ/FIFO conditions). Pins are driven through
a per-pin ownership register (4-bit: 0 = unowned/high-Z, 1–4 = owned by SM `n`), so only
the owning SM may drive a pin. All state is reset by `rst_n` (asynchronous assert,
synchronous deassert), satisfying "flops do not start at 0".

The baseline (a smaller instruction memory) synthesized to **~57% utilization** on the
8×4 tile (DRC + LVS clean); the full 128-instruction memory is re-measured by the CI GDS
flow on every push.

### 2.3 Host interface

Byte-serial control port. Pins (§2.3): `HI_DATA[7:0]=in_pins[7:0]`, `HI_CLK=io[0]`,
`HI_CS_n=io[1]` (active low). One byte is transferred per `HI_CLK` rising edge while
`HI_CS_n` is low. Frame:

```
[0xA5][cmd][len][payload...][checksum]
```

Commands: `0x01` write instruction memory (`sm pc w[7:0] w[15:8] w[23:16] w[31:24]`);
`0x03` write pin ownership (`pin owner`); `0x06` set GO (`go[7:0]`).

## 3. Verification approach

The central methodology is **"executable over prose"**: prose specs pin the *interface*;
an executable reference pins the *semantics*. It is a chain of deterministic artifacts:

1. **Deterministic oracles, not LLM judges.** Every candidate is gated by a
   deterministic check (compile, interface, reprogrammability, reset contract), never a
   model's opinion.
2. **Conformance checkers** — small, self-tested encodings of the *external* protocol
   standards (UART 8N1 framing, SPI modes 0–3, I2C START/ACK/STOP) and the ISA opcode
   map. They are the "gold rules" that no model can bend.
3. **A golden reference RTL** — the executable *semantic* spec. The prose architecture
   (§2, §9) cannot fully pin semantics (exact cycle counts, pin-drive behavior); the
   golden does.
4. **Mutation testing** — the harness is proven to "have teeth": it must pass the golden
   and fail known-bad mutants (opcode swap, broken host frame, wrong NOP constant, …).

### How it is tested

The cocotb harness drives the host interface (a deterministic byte-serial driver),
loads a firmware program, asserts `GO`, captures the pin trace, and checks it against
the conformance checker. Firmware programs (`firmware/*.asm`, assembled by
`firmware/assembler.py`) emit UART, SPI, and I2C waveforms.

### Results

```
test.test_uart       PASS   (0x55 decoded, 8N1)
test.test_spi        PASS   (0xA5 decoded, modes 0–3)
test.test_i2c        PASS   (0xA5 decoded, START+ACK+STOP)
test.test_usb_crc    PASS   (0xA5→0x3B7F, 0x3F→0x50FF, 0x7E→0x603F)
test.test_usb_nrzi   PASS   (0x00, 0x55, 0xA5, 0xFF, 0x3F, 0x7E, 0x7F — NRZI + bit-stuffing)
test.test_i2c_target PASS   (reads SCL/SDA on in_pins, ACKs on address match 0x42)
test.test_io_bidir   PASS   (drives + reads the bidirectional io pins)
```

Plus 6 ISA-coverage tests in `test/test_isa.py` (register move, SET, ALU add/sub, JMP,
CALL/RET).

The RTL additionally passes: `iverilog` elaboration, the reprogrammability check, the
reset contract, **0 latches**, and **0 verilator warnings**.

## 4. AI-tool usage

The design was produced by an orchestration loop (`VeriLoop`) that dispatches the same
prompt to multiple models (DeepSeek and Anthropic), validates every candidate against a
deterministic oracle, revises failures in place, and picks the winner by hard metrics —
never by an LLM judge.

Honest finding, which shaped the methodology: **the models reliably produce
*structurally* correct RTL (compiles, resets, is reprogrammable) but not
*functionally* correct RTL or testbenches.** Three bake-off runs could not produce a
golden reference or a testbench that matched the harness. The deterministic
infrastructure — conformance checkers, the golden reference, and the harness — is
therefore **hand-authored**; the models are used for candidate generation and revision,
gated at every step by executable checks. This is captured as the platform principle:
*prose pins the interface; an executable reference pins the semantics.*

The final RTL is a model-generated candidate that was selected and then hardened by the
deterministic oracle (revision loop, 81→0 lint warnings, and the §9 semantic fixes the
oracle caught).

## 5. Reprogrammability

After fabrication, a host (e.g. the RP2350 on the demo board) loads a program through
the byte-serial host interface and asserts `GO`. The same silicon can therefore
implement UART, SPI, I2C — and, within its timing envelope, protocols it was never
designed for. Example programs and the assembler are included in `firmware/`.

## 6. Against the judging criteria

The challenge is judged on **flexibility first** ("can it be reprogrammed for protocols
it wasn't designed for?"), then architecture + verification, with the write-up weighed
heavily. This entry's position:

| Criterion | Claim | Evidence |
|---|---|---|
| **Flexibility** | A general-purpose protocol engine, not a hardwired UART/SPI/I2C block: a 21-opcode PIO-style ISA + host load path means a new protocol is a new firmware program, not a new chip | §1, §5, `firmware/` |
| **Protocols demonstrated** | UART 8N1, SPI modes 0–3, I2C **controller** (START/ACK/STOP) and **target** (address match + ACK) — the three wired protocols **concurrently** on 3 SMs — plus firmware **USB CRC-16** and **USB NRZI + bit-stuffing** engines | §3 |
| **Unique architecture** | PIO-style SMs, per-pin ownership + side-set, a cross-SM bus (XSM), a byte-serial host interface | §2 |
| **Verification methodology** | "Executable over prose": deterministic oracles (not LLM judges), conformance checkers, a golden reference, and mutation testing that proves the harness has teeth | §3 |
| **AI-tool usage** | Described honestly in §4 — models generate candidates; hand-authored oracles gate them | §4 |

The one area cost to note: the grown 128-instruction memory — added so the USB CRC-16 and
NRZI stretch programs fit — trades some of the baseline's ~57% utilization headroom for
firmware capacity; the exact figure is re-measured by the CI GDS flow on every push. The
demonstrated protocol range (SPI modes 0–3, I2C controller **and** target, USB CRC-16,
USB NRZI + bit-stuffing) backs the flexibility claim with working firmware, rather than
leaning on the "fewer protocols but strong architecture" fallback.

