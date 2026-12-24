# YosysHQ/abc — DELAY-4 DCH passes produce a wrong 0/1 gate-level netlist (localized to a broken reset cone)

## Summary

The `DELAY 4` ABC strategy's DCH passes — `&dch`, `&syn2`, `&if -g -K 6`, `&synch2`
(the ORFS `abc_speed.script`) — synthesize correct RTL into a **functionally wrong
0/1 gate-level netlist** for a specific design. A DCH-free baseline (`&get; &st; &nf; &put`
only) synthesizes the same RTL correctly. The divergence is a genuine combinational 0/1
difference (not `x`-propagation, not the flop init), and I've localized it to a single
flop's reset/next-state cone.

## Repro

- RTL: `project.v` + `protocol_emu.v` (a tiny "Proteus" state-machine core; the top is
  `tt_um_proteus`, two 6-bit-opcode SMs + a byte-serial host interface).
- Synthesis: LibreLane/OpenLane `DELAY 4` (the `&dch`/`&syn2`/`&if -g -K 6`/`&synch2`
  script) vs a DCH-free baseline (`&get; &st; &nf; &put`).
- Test: cocotb + iverilog gate-level `test_echo` — a two-SM full-duplex UART echo. SM0
  (receiver) samples `in_pins[1]` in a `JMP 6` pin-sampling loop, accumulates 8 bits
  LSB-first, broadcasts over XSM and raises IRQ 0; SM1 (transmitter) waits for IRQ 0,
  latches the byte, and emits it as UART 8N1 on `out_pins[0]`.

**Result:** `test_echo` **passes** on the DCH-free netlist, **fails** on the DELAY-4 netlist
("no start bit" — the RX never fires its IRQ, so the echoed frame never starts).

## Evidence (each independently decisive)

1. **Gate-level sim** — `test_echo`: DCH-free → PASS; DELAY-4 → FAIL, deterministic.
2. **`cec` on the correct pair** — `yosys-abc -c "cec -n delay4.blif clean.blif"` → **"Networks
   are NOT EQUIVALENT"** in 0.01 s, with a counterexample (`li5085` next-state = 1 vs 0).
   (An earlier `cec` run reported "equivalent"; that was a false equivalent from the
   flop-dropping + positional PI matching across the two netlists' differing flop order.)
3. **`x`-freedom** — replacing the flop with a fully `x`-free behavioral DFF
   (`initial q=0`; `always @(posedge clk or posedge r) q <= r ? 0 : d`) leaves the DELAY-4
   failure unchanged → the bug is a real 0/1 difference, not the power-up `x` and not the
   `$setuphold`/`notifier` `x`.

## Root cause (localized)

Dumping the 5,805 named RTL nets (`\dut.*`) that are identical in both netlists and
diffing them cycle-by-cycle under the same `test_echo` stimulus shows exactly **one**
diverging net: `\dut.status[0][0]` (SM0's status/flag register bit 0).

| | DELAY-4 | DCH-free |
|---|---|---|
| flop | `sg13cmos5l_dfrbpq_1 _73466_` | `sg13cmos5l_dfrbpq_1 _80006_` |
| `.D` | `_04281_` | `_04281_` (same net name) |
| `.Q` | `\dut.status[0][0]` = **`x`** (stuck) | `\dut.status[0][0]` = `0` |

`status[0][0]` stays `x` through reset in the DELAY-4 netlist — its reset path (the
`rst_sync` mux driving `.D` `_04281_`) never forces the flop to 0. The DCH resynthesis
(`&syn2`/`&if -g -K 6`/`&synch2`) changed that next-state cone so the reset condition no
longer drives 0. The indeterminate `status` then feeds SM0's `JMP` (conditional) in the
RX pin-sampling loop, so the RX never resolves the start bit and never raises IRQ 0.

## What to fix

The DELAY-4 DCH passes are **2-valued-unsound** here: they change the combinational
next-state function of `status[0][0]` (its reset condition). The minimal fix is to make
`&dch`/`&syn2`/`&if -g -K 6`/`&synch2` preserve that reset condition (or verify the pass
pairwise against a DCH-free baseline). Happy to provide the two netlists + the
`test_echo` harness as a regression test.

> **Status (design workaround):** this project ships `src/DEFAULT_SIZING.abc`
> (`strash/scorr/ifraig/strash/dch/map`, gate sizing stripped) which avoids the unsound
> passes and passes all 20 gate-level tests — the tool bug itself is still open upstream.
> See `docs/ISSUE-COMMENT.md` for the resolution + a refined mechanism (the `a22oi`
> next-state folding, not the reset, is the precise cause).

## Netlists / artifacts

- DELAY-4: `runs/wokwi/11-yosys-synthesis/tt_um_proteus.nl.v` (42,694 cells)
- DCH-free: `runs/wokwi/final/nl/tt_um_proteus.nl.v` (45,964 cells)
- `cec` repro script + BLIF conversion (`read_liberty` + `async2sync` + `tribuf -logic` +
  `techmap` gate→LUT + `write_blif`, then `cec -n`): available on request.
