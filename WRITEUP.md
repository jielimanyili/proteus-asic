# Proteus: A Firmware-Reprogrammable Protocol Emulator ASIC

## 1. Overview

Proteus is a **general-purpose protocol emulator ASIC**: a chip programmable *after
fabrication* to read pins, write pins, count cycles, and hit timing precisely enough to
implement real protocols — eight families: UART, SPI, I2C, USB, PS/2, Manchester,
LIN, 1-Wire — plus a DHT11-style single-wire pulse-width decode, in firmware rather
than fixed logic.

Core facts:

| | |
|---|---|
| State machines | 3 (SM0–SM2), programmable sequencers |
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

Verification is oracle-driven and runs from RTL down to the gate-level netlist (§3) —
and that gate-level run caught a real synthesis-tool bug, which is root-caused, fixed
(`DEFAULT_SIZING.abc`), and documented in §3. All 20 tests pass at gate level.

## 2. Architecture

### 2.1 Instruction set

32-bit fixed-length instructions. Normative encoding:

```
[31:26] opcode (6)   [22] shr_dir   [21:19] dest (3)   [18:16] src (3)
[12:8]  imm5 / n / delay (5)   [11:8] cond (JMP)   [7:0] imm8 (8)
[4:0]   JMP / CALL target (5, shares the imm8 low bits)
```

The `shr_dir` bit (bit 22) selects right vs. left shift for `SHL/SHR`. `JMP` uses
`[11:8]` as the condition and `[4:0]` as the target; `SET` uses `[7:0]` as the
immediate.

Register codes: `0=PINS, 1=X, 2=Y, 3=NULL, 4=STATUS, 5=ISR, 6=OSR, 7=XSM`.

Opcode map: `JMP`(0x00) `WAIT`(0x01) `IN`(0x02) `OUT`(0x03) `PUSH`(0x04) `PULL`(0x05)
`MOV`(0x06) `IRQ`(0x07) `SET`(0x08) `ADD`(0x09) `SUB`(0x0A) `XOR`(0x0B) `AND`(0x0C)
`OR`(0x0D) `SHL/SHR`(0x0E) `CPY`(0x0F) `NOP`(0x10) `CALL`(0x11) `RET`(0x12)
`XSM_SEND`(0x13) `XSM_RECV`(0x14); 0x15–0x3F reserved (decode as NOP).

`SET PINS, imm8` maps `imm8` to the 8 output pins and drives their output enables —
the primitive that makes firmware-driven pin waveforms concise. `MOV PINS, r` writes
`r[15:8]` to the output pins and `r[7:0]` to the 8 **bidirectional** pins `io[0..7]`,
so one instruction drives both pin banks.

### 2.2 Micro-architecture

Each SM is a 4-state sequencer (`FETCH → EXEC → DELAY → WAIT`), fetching from its own
32×32-bit instruction memory (flop array, two 16-bit words per instruction, 5-bit PC). `EXEC` may stall into `DELAY` (a 5-bit post-instruction
delay, 0–31 cycles) or `WAIT` (blocking pin/IRQ/FIFO conditions). Pins are driven through
a per-pin ownership register (4-bit: 0 = unowned/high-Z, 1–3 = owned by SM0–2), so only
the owning SM may drive a pin. All state is reset asynchronously by `rst_n` (active-low,
asserted on `negedge rst_n`), satisfying "flops do not start at 0".

The final design synthesizes to **41.7% effective utilization** on the 8×4 tile, with
DRC + LVS clean, precheck passing, and no setup/hold violations at the sign-off corners
(confirmed by the CI GDS flow — see `RESULTS.md`).

### 2.3 Host interface

Byte-serial control port. Pins: `HI_DATA[7:0]=in_pins[7:0]`, `HI_CLK=io[0]`,
`HI_CS_n=io[1]` (active low). One byte is transferred per `HI_CLK` rising edge while
`HI_CS_n` is low. Frame:

```
[0xA5][cmd][len][payload...][checksum]
```

Commands: `0x01` write instruction memory (`sm pc w[7:0] w[15:8] w[23:16] w[31:24]`);
`0x03` write pin ownership (`pin owner`); `0x06` set GO (`go[7:0]`).

### 2.4 A composition architecture

What sets Proteus apart from a stock PIO-style sequencer is that it is built to
**compose** protocols, not just emulate one at a time:

- **Per-pin ownership is a global safety property.** A single 24-entry register decides
  which SM (if any) may drive each of the 24 pins, and an SM cannot write a pin it does
  not own. Three SMs can therefore run UART, SPI, and I2C concurrently with the guarantee
  that no two SMs ever drive the same wire — wire contention is a compile-time
  impossibility, not a runtime hazard.
- **The cross-SM bus (XSM) + IRQ flags are the composition primitive.** `XSM_SEND` /
  `XSM_RECV` broadcast a 16-bit word between SMs, and four global IRQ flags let one SM
  signal another. That is what lets one SM sample a pin edge and gate *another* SM's
  timing — a protocol can be built from cooperating SMs, not one monolithic program.

The payoff is concrete: the same silicon runs UART + SPI + I2C **simultaneously** on three
SMs, and the XSM/IRQ path is *exercised*, not just described — `test_xsm` runs a two-SM
demo in which SM0 broadcasts a byte on the XSM bus and raises IRQ 0, and SM1 blocks on
that IRQ, latches the byte, and emits it as UART 8N1.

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
`firmware/assembler.py`) emit eight protocol families — UART, SPI, I2C, USB, PS/2,
Manchester, LIN, and 1-Wire — plus a DHT11-style pulse-width decode and a cross-SM
XSM/IRQ demo (§2.4).

### Simulation ladder

The same tests run at four levels of fidelity, each catching a different class of bug:

| layer | what it runs | catches |
|---|---|---|
| RTL (cocotb, `test` CI) | `protocol_emu.v` directly | logic bugs |
| gate-level (`gl_test` CI) | the synthesized netlist + cell models | synthesis bugs (e.g. the DELAY-4 ABC strategy — see §3) |
| post-layout SDF | netlist + cell + **wire** delays | timing bugs |
| physical (DRC/LVS/IR-drop) | the GDS geometry + power grid | geometry + power-connectivity |

The gate-level netlist is the same netlist the fab uses; the post-layout SDF sim adds the
placed-and-routed wire delays and agrees with the sign-off STA ("no setup/hold violations").
An FPGA synthesis pass (`firmware/host/synth_ice40.ys`) proves the RTL ports to an FPGA,
and the RP2350 host firmware (`firmware/host/`) is the demo-board bring-up code — so the
whole bring-up path is rehearsed before silicon.

### Results

```
test.test_uart       PASS   (0x55 decoded, 8N1)
test.test_spi        PASS   (0xA5 decoded, modes 0–3)
test.test_i2c        PASS   (0xA5 decoded, START+ACK+STOP)
test.test_usb_crc    PASS   (0xA5→0x3B7F, 0x3F→0x50FF, 0x7E→0x603F)
test.test_usb_nrzi   PASS   (0x00, 0x55, 0xA5, 0xFF, 0x3F, 0x7E, 0x7F — NRZI + bit-stuffing)
test.test_i2c_target PASS   (reads SCL/SDA on in_pins, ACKs on address match 0x42)
test.test_ps2        PASS   (0x1C, 0x32, 0x55 scan codes, LSB-first + odd parity)
test.test_manchester PASS   (0xA5, 0x55, 0x00, 0xFF — IEEE 802.3 Manchester TX)
test.test_lin        PASS   (break + 0x55 sync + PID 0x4C/0x6A — LIN master header)
test.test_1wire      PASS   (reset + SKIP ROM 0xCC + 0x5A/0x33 — 1-Wire master TX)
test.test_dht11      PASS   (DHT11-style pulse-width RX: 0 = 26 µs / 1 = 70 µs high, 0xB3A5 decoded)
test.test_xsm        PASS   (SM0 → SM1 byte relay over XSM + IRQ, emitted as UART 8N1)
test.test_io_bidir   PASS   (drives + reads the bidirectional io pins)
```

Plus 6 ISA-coverage tests in `test/test_isa.py` (register move, SET, ALU add/sub, JMP,
CALL/RET).

The RTL additionally passes: `iverilog` elaboration, the reprogrammability check, the
reset contract, **0 latches**, and **0 verilator warnings**.

### A synthesis-tool bug, root-caused

Gate-level simulation caught a real *tool* defect — exactly the class the challenge's
sign-off guidance warns about ("gate-level simulation to catch design (and occasionally
tool) errors"). Four looped byte/waveform-output programs — `test_usb_crc`, `test_ps2`,
`test_manchester`, and `test_echo` (the two-SM full-duplex UART echo's RX `JMP 6` pin-
sampling loop) — pass RTL but synthesize to wrong logic on the gate-level netlist:
the CRC loops forever, PS/2 reads all-zero, Manchester truncates its waveform, and the
echo never asserts its start bit. The echo broadens the corruption family: its loop is a
`SHR X,1`/`OR X,STATUS` + `JMP 6` shape, not the `AND Y, STATUS` + `JMP` of the other three,
so the corruption hits a wider class of pin-sampling loops than the original report
suggested. We
bisected the ASIC flow and pinned the cause to its `DELAY 4` ABC strategy — the ORFS
[`abc_speed.script`](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/blob/master/flow/scripts/abc_speed.script). Running the gate-level `test_echo` on the two synthesized
netlists reproduces it cleanly: the full DELAY-4 netlist **fails** ("no start bit" — the RX
never fires IRQ) while a DCH-free baseline (`&get; &st; &nf; &put` only) **passes**, so the
corruption is squarely in the `&dch`/`&syn2`/`&if -g -K 6`/`&synch2` passes. It is a **real
0/1 combinational soundness bug**: ABC's `cec` on the correct netlist pair reports the two
**NOT equivalent** (0.01 s, a next-state counterexample), and a fully `x`-free behavioral DFF
(`initial q=0`, `always @(posedge clk or posedge r) q <= r ? 0 : d`) leaves the DELAY-4 failure
unchanged — so it is neither power-up-`x` nor the `notifier`/`$setuphold` `x`. (An earlier
`cec` "equivalent" was a false equivalent: `cec -n`'s positional flop matching is skewed by the
two netlists' differing flop order — the `&synch2` re-numbering gives the flop instance names
zero overlap.) Dumping the 5,805 named RTL nets (`\dut.*`, common to both netlists) and diffing
them cycle-by-cycle under `test_echo` localizes it to exactly one diverging net:
`\dut.status[0][0]` (SM0's status/flag bit 0) is `x` in the DELAY-4 netlist vs `0` in the
baseline — its reset path (the `rst_sync` mux driving `.D` `_04281_`) never forces 0, so the
indeterminate `status` stalls SM0's `JMP`-conditional RX loop and the IRQ never fires. Full
report: `docs/UPSTREAM-ISSUE.md`.
(Reading
ABC's source, `&if -g -K 6` is the **`if` command — the FPGA LUT mapper** (`abcMapLut.c`) —
with `-g` = "delay optimization by SOP balancing" (`fDelayOpt`) and `-K 6` = a 6-LUT, *not*
the `fraig` functional-reduction package as originally reported. The classic `fraig` command
does carry a documented known bug — "takes an UNSAT miter and returns a SAT one" — but that
is a separate soundness issue.) The finding is reported upstream at
[`berkeley-abc/abc#650`](https://github.com/berkeley-abc/abc/issues/650); since `&syn2`/`&synch2`
are Yosys-abc-specific, the eventual patch targets **YosysHQ/abc**, not berkeley-abc.

The finding is a genuine three-way coupling, not a trivial bug: the `&if`/`&syn2`/
`&synch2` resynthesis that corrupts the loop is *also* what gives DELAY 4 its timing
closure, small area, and routability. The fix is `src/DEFAULT_SIZING.abc` (`strash/scorr/
ifraig/strash/dch/map -B 0.1`, gate sizing stripped) plus an asynchronous reset on `rst_n`
(the synchronous-reset mux that fed every flop's `D` was the slow-corner setup bottleneck),
which avoids the unsound `&if -g -K 6`/`&syn2`/`&synch2` passes, closes the flow (DRC + LVS
clean, no setup/hold/slew/cap violations, **66.76 MHz slow-corner Fmax**), and passes all
gate-level tests — including the four looped programs — so there are no `GATE_LEVEL` skips.

> **Note.** `src/config.json` ships `SYNTH_STRATEGY: "DEFAULT"` +
> `SYNTH_ABC_STRATEGY_SCRIPT: "src/DEFAULT_SIZING.abc"`, which is the correct strategy
> verified above.

The defect is documented rather than hidden, and it is itself a verification result: the
gate-level rung of the simulation ladder caught a bug that RTL, lint, and FPGA synthesis
all missed.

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
implement all eight demonstrated protocol families (UART, SPI, I2C, USB, PS/2,
Manchester, LIN, 1-Wire) — and, within its timing envelope, protocols it was never
designed for (the DHT11-style pulse-width RX in `test_dht11` is one). Example programs
and the assembler are included in `firmware/`.

## 6. Against the judging criteria

The challenge is judged on **flexibility first** ("can it be reprogrammed for protocols
it wasn't designed for?"), then architecture + verification, with the write-up weighed
heavily. This entry's position:

| Criterion | Claim | Evidence |
|---|---|---|
| **Flexibility** | A general-purpose protocol engine, not a hardwired UART/SPI/I2C block: a 21-opcode PIO-style ISA + host load path means a new protocol is a new firmware program, not a new chip | §1, §5, `firmware/` |
| **Protocols demonstrated** | UART 8N1, SPI modes 0–3, I2C **controller** (START/ACK/STOP) and **target** (address match + ACK) — the three wired protocols **concurrently** on 3 SMs — plus firmware **USB CRC-16**, **USB NRZI + bit-stuffing**, **PS/2 host**, **Manchester (IEEE 802.3) TX**, **LIN master header** (break + sync + PID), **1-Wire master** (reset + SKIP ROM + write), and a **DHT11-style single-wire RX** decoded by pulse width (the "not designed for it" demo) | §3 |
| **Unique architecture** | A **composition architecture**: hard per-pin ownership (concurrent multi-protocol operation is safe by construction), a cross-SM bus (XSM) + IRQ flags for SM coordination, and a byte-serial host interface — demonstrated running UART + SPI + I2C simultaneously on 3 SMs, with the XSM/IRQ path exercised by a two-SM demo (`test_xsm`) | §2 |
| **Verification methodology** | "Executable over prose": deterministic oracles (not LLM judges), conformance checkers, a golden reference, and mutation testing that proves the harness has teeth; gate-level sim then caught a real synthesis-tool bug (the DELAY-4 ABC pass), which was root-caused and documented | §3 |
| **AI-tool usage** | Described honestly in §4 — models generate candidates; hand-authored oracles gate them | §4 |

The main scope constraint is the 32-instruction memory per SM: larger protocols are
written as loops (the USB CRC-16, NRZI, LIN, and 1-Wire programs all are), and it keeps
effective utilization at 41.7% (a comfortable margin under ~60%). Within that budget the
silicon demonstrates eight protocol families plus a DHT11-style pulse-width decode, backing
the flexibility claim with working
firmware rather than the "fewer protocols but strong architecture" fallback.

## 7. What we learned

Things we'd tell a team doing this again:

- **Gate-level simulation is not optional.** The DELAY-4 bug passed RTL, lint, and FPGA
  synthesis, and only surfaced at gate level. That is the single biggest verification
  lesson, and it's exactly the failure class the challenge's sign-off guidance calls out.

- **Synthesis strategy is a three-way coupling, not a menu.** Timing, area, and routability
  are not independent knobs — the `&if`/`&syn2`/`&synch2` resynthesis that corrupts the
  loop is the same pass that gives DELAY 4 its closure. We tried `DEFAULT`, `AREA 3`, and
  several custom scripts; the answer that finally met 60 MHz was not synthesis alone but an
  RTL change (asynchronous reset) plus a gentle `map -B 0.1` delay bias (next bullet).

- **Reset style is a timing decision, not just a style choice.** The first closure gated
  every flop's `D` with `rst_sync[1]` — a 566-fanout synchronous-reset mux that became the
  slow-corner setup critical path. Moving the reset to `rst_n`'s async pin removed that
  whole path, and a gentle `map -B 0.1` delay bias closed the last 0.14 ns of
  instruction-decode logic — together landing **66.76 MHz** (60 MHz required) with DRC/LVS
  clean and no setup/hold/slew/cap violations.

- **Two bit-level details shaped every firmware program.** `SET PINS, imm8` drives the
  output pins directly, but a register value reaches the pins only as `r[15:8]` (via
  `MOV PINS, r`), so a data-dependent bit costs three instructions (`OUT` + `SHL` + `MOV`).
  And each instruction is 5 cycles (FETCH×4 + EXEC) before its post-instruction delay, so
  bit periods are derived from instruction counts rather than assumed.

- **A miss worth recording.** We first blamed an RTL width-mismatch lint warning
  (`COND expects 32 bits`) for the gate-level corruption; it was a harmless lint issue, and
  the real cause was the tool's functional-reduction pass. Lesson: bisect the tool, not
  just the RTL.

- **32 instructions per SM is real discipline.** It forced the sentinel-bit loop bounds,
  the OSR-packing tricks, and the unroll-vs-loop decisions that shape `firmware/` — every
  stretch program is a loop, not unrolled code.

