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

## DELAY-4 tool bug (usb_crc / ps2 / manchester) — root-caused, RTL-only

The looped USB CRC-16, PS/2, and Manchester programs pass on RTL but synthesize to
incorrect logic on the gate-level netlist (CRC loops forever; PS/2 reads all-zero;
Manchester truncates its waveform). Root cause: the LibreFlow ASIC flow's `DELAY 4` ABC
strategy runs `ifraig -g -K 6` (functional reduction) + `&syn2`/`&synch2`/`topo`/`stime`/
`upsize`/`dnsize`, which corrupts the `AND Y, STATUS` + `JMP` loop construct in these
byte/waveform-output loop shapes.

This is a three-way coupling, not a trivial bug: the `ifraig`/`&syn2`/`&synch2` resynthesis
that corrupts the loop is *also* what gives DELAY 4 its timing closure, small area, and
routability. Every alternative trades one of those away — `DEFAULT` (no sizing) fails
setup/hold at 60 MHz, AREA 3 (no functional reduction) is too large to place, and safe
custom scripts congest the router. So the design ships `DELAY 4` (the only strategy that
closes the flow) and verifies the three stretch programs at RTL only, gated by
`GATE_LEVEL` skips. Documented in WRITEUP §3.
