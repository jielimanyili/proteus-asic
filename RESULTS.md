# GDS closure results

One row per gds run. `util` is the **effective utilization** from the floorplan
(the `Effective utilization` line in the flow log). `status`:

- **CLOSES** — flow completed (DRC + LVS clean)
- **OVER-UTIL** — global placement exceeded 100% (`GPL-0301`)
- **FAIL** — a later stage failed (e.g. CTS legalization)
- **SRAM-PDN** — `check_power_grid` connectivity failure (`PSM-0069`)

Regenerate any row with `tools/gds_summary.sh <logfile>`.

| commit | date | imem (instr/SM) | effective util | status | reason |
|---|---|---|---|---|---|
| `9ecc6e9` | 2026-12-15 | 128 | 148.8% | OVER-UTIL | GPL-0301: Utilization 152.997% exceeds |
| `a9521e9` | 2026-12-15 | 128 | 148.8% | OVER-UTIL | GPL-0301: Utilization 152.997% exceeds |
| `8b627e1` | 2026-12-15 | 64 | 92.8% | FAIL | OpenROAD.CTS failed (legalizer: 2078 violations) |
| `6d4a2d2` | 2026-12-16 | 32 | 56.7% | CLOSES | DRC + LVS clean; precheck passed. gl_test 12 pass + 1 skip (usb_crc RTL-only) |
| `780c193` | 2026-12-17 | 32 | 56.7% | CLOSES | DRC + LVS clean; precheck passed. gl_test 15 pass + 3 skip (usb_crc/ps2/manchester RTL-only — DELAY-4 tool bug, see below) |
| `e867b7c` | 2026-12-22 | 32 | 47.2% | CLOSES | DRC + LVS clean; gl_test 19 pass + 0 skip (DEFAULT_SIZING.abc — the DELAY-4 bug is fixed, see below) |
| `64f8a64` | 2026-12-27 | 32 | ~43% | CLOSES | DRC + LVS clean; setup/hold clean at 66.76 MHz (async reset + `map -B 0.1` — see below) |

**Local baseline** (pre-campaign): 32 instr/SM hardened at **54.7%** effective
utilization, DRC + LVS clean (`harden11.log`). The "57%" figure in earlier commit
messages was a rounded/stale estimate of that same run — trust the log, not the
commit message.

## Why 32 instr/SM

The 64-instr imem (128 words) was only needed for the *unrolled* USB CRC-16 (56)
and NRZI (40) stretch programs, but it pushed effective utilization to 92.8% and
failed CTS. At 32 instr/SM the whole firmware suite fits — UART 22, SPI 25, I2C 27,
USB CRC 28, USB NRZI 32 — and the design hardens at ~55%, a comfortable margin under
the ~60% `PL_TARGET_DENSITY_PCT` the flow targets.

## Synthesis-tool bug — root-caused, then fixed by DEFAULT_SIZING.abc

The looped USB CRC-16, PS/2, Manchester, and two-SM echo programs pass RTL but synthesized
to incorrect logic under the `DELAY 4` ABC strategy: `&if -g -K 6` + `&syn2`/`&synch2`
corrupts the `AND Y, STATUS` + `JMP` (and `SHR X,1`/`OR X,STATUS` + `JMP 6`) loop shapes
(CRC loops forever; PS/2 reads all-zero; Manchester truncates; the echo never starts). Root
cause: a single flop (`status[0][0]`'s sync reset dropped) — see `docs/UPSTREAM-ISSUE.md`.

The fix is `src/DEFAULT_SIZING.abc` (`strash/scorr/ifraig/strash/dch/map`, gate sizing
stripped), which avoids the unsound `&if -g -K 6`/`&syn2`/`&synch2` passes. It closes the
flow (DRC + LVS clean, no hold/slew/cap violations) at 47.2% effective utilization and
passes all 19 gate-level tests — including CRC-16 / PS/2 / Manchester / echo — so there are
no RTL-only skips. The DELAY-4 finding stays documented (and reported upstream at
berkeley-abc/abc#650) as a verification result: gate-level sim caught a bug that RTL, lint,
and FPGA synthesis all missed.

## Setup closure — async reset + `map -B 0.1`

The sizing-stripped `DEFAULT_SIZING.abc` closed the flow but failed setup at the slow corner
(59.05 MHz — 0.27 ns short). The critical path was the synchronous reset: `rst_sync[1]`
(as `rst_sync_n`) gated every flop's `D`, a 566-fanout mux on the data path. Two changes
closed it:

1. **Asynchronous reset on `rst_n`** (RTL) — moved the reset to the flop's async pin, removing
   the reset mux from the data path entirely.
2. **`map -B 0.1`** (ABC delay bias) — sped up the instruction-decode `nor2`/`inv` gates that
   were the residual critical path.

Result: slow-corner sign-off Fmax **66.76 MHz** (60 MHz required), DRC/LVS clean, no
setup/hold/slew/cap violations. (`map -B 0.4` over-tightened and caused a max-slew blowup;
`buffer`/`upsize`/`dnsize` either congested routing or wedged the DRT — the light-touch
`-B 0.1` was the sweet spot.)
