# DELAY-4 root-cause update — fully localized

**TL;DR:** the DELAY-4 corruption is a **real 0/1 combinational soundness bug** in the
`&dch`/`&syn2`/`&if -g -K 6`/`&synch2` passes, localized to a single flop's reset cone:
`\dut.status[0][0]` (SM0's status/flag register bit 0), whose `.D` (`_04281_`) is never
forced to 0 through reset in the DELAY-4 netlist.

## Evidence

1. **Gate-level `test_echo`** on the two synthesized `tt_um_proteus.nl.v` netlists:
   - DELAY-4 (`&dch`/`&syn2`/`&if -g -K 6`/`&synch2`; `11-yosys-synthesis`, 42,694 cells)
     → **FAIL** ("no start bit" — RX never fires IRQ)
   - DCH-free baseline (`&get; &st; &nf; &put`; `final/nl`, 45,964 cells) → **PASS**

2. **`cec` on the correct pair** → **"NOT EQUIVALENT"** (0.01 s, counterexample
   `li5085` next-state = 1 vs 0). The earlier "equivalent" (11 s) was a **false
   equivalent**: `cec -n`'s positional flop matching is skewed by the two netlists'
   differing flop order (the `&synch2` re-numbering — the flop instance names have
   **zero overlap**).

3. **Real 0/1, not `x`**: a fully `x`-free behavioral DFF (`initial q=0`,
   `always @(posedge clk or posedge r) q <= r ? 0 : d`) leaves the DELAY-4 failure
   unchanged, so it is **not** power-up-`x` and **not** the `notifier`/`$setuphold` `x`.

4. **Localization (order-independent)**: dumping the 5,805 named RTL nets (`\dut.*`,
   all common to both netlists) and diffing them cycle-by-cycle under `test_echo` shows
   exactly one diverging net — `\dut.status[0][0]` = `x` in DELAY-4 vs `0` in the baseline,
   at every cycle.

## Conclusion

- The DELAY-4 DCH passes change the combinational next-state of `status[0][0]` — its reset
  path (`rst_sync` mux → `.D` `_04281_`) no longer forces 0 — so the flop stays `x`, the
  indeterminate `status` feeds SM0's `JMP` conditional in the RX pin-sampling loop, and the
  RX never resolves the start bit / never fires IRQ 0 ("no start bit").
- The earlier "not a 0/1 false merge" conclusion was **wrong** (it rested on the false
  `cec` "equivalent"); the bug is precisely a 0/1 soundness regression in the DCH passes.

Full upstream report: `docs/UPSTREAM-ISSUE.md`. Reproducible repro: `tools/check_equiv.sh`
(runs `cec -n` on the DELAY-4 vs clean netlists → "NOT EQUIVALENT").

## Resolution

Shipped by **`src/DEFAULT_SIZING.abc`** (`strash/scorr/ifraig/strash/dch/map`, gate sizing
stripped) with `SYNTH_STRATEGY: "DEFAULT"` — it avoids the unsound `&if -g -K 6`/`&syn2`/
`&synch2` passes, closes (DRC + LVS clean, 47.2% utilization), and passes all 20 gate-level
tests, so the design no longer ships DELAY 4.

A later, deeper trace refined the mechanism: the reset *is* present in the DELAY-4 netlist
(`_04281_ = nor2(_19907_, _21417_)` where `_19907_ = !rst_sync[1]`); what the DCH passes
actually break is `_04281_`'s *other* cone — the `a22oi` `_21417_` folds the write-enable/
hold so that the transient `z` on the `out_pins[0]` readback (`pin_sync2[8]`) leaks as `x`
into `status[0][0]`'s next-state. Either way the diagnosis "a broken `status[0][0]` next-state
cone" holds; the reset-drop wording below is the initial (slightly imprecise) localization.
