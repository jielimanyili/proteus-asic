# 1. Local-first hardening workflow

Date: 2026-12-25

## Status

Accepted

## Context

The GDS sign-off (the CI `gds` job) fails on a residual **setup violation** rooted in
the reset structure: the synchronous reset `rst_sync[1]` (as `rst_sync_n`) muxes every
flop's `D`, producing a 566-fanout net that is the slow-corner critical path. Buffering
it — the ABC `buffer` command — fixes the timing but congests the clock routing, so the
correct fix is a narrow, hard-to-guess knob (the `-G` gain, `upsize -c`, `map -B`, …).
The most recent attempt leaves it ~0.27 ns short (slow-corner Fmax 59.05 MHz vs the
60 MHz target).

Iterating on this through the CI is slow and noisy: every push triggers a ~4-hour `gds`
build, most attempts fail late (at the sign-off STA), and each failure lands a broken
commit on `main`.

The local `tt/tt_tool.py --harden` runs the same LibreLane `Classic` flow that the CI's
`tt-gds-action@ttihp27a` runs (same command, same PDK), so a local pass is a faithful
signal — **provided the local toolchain matches the CI's**.

## Decision

1. **Iterate locally first.** Fix `src/DEFAULT_SIZING.abc` (and, if needed, the RTL),
   run `tt/tt_tool.py --harden --pdk ihp-sg13cmos5l` locally, and push to CI only once
   the local build passes (DRC + LVS clean, no setup/hold violations).

2. **Pin the local toolchain to the CI's exact versions** before trusting a local pass:

   | Component | CI (`tt-gds-action@ttihp27a`) | Local (before) | Action |
   |---|---|---|---|
   | librelane | `3.1.1` | `3.1.0rc1` | `pip install librelane==3.1.1` |
   | Python | `3.11` (`setup-python@v7`) | `3.13` | recreate the venv on 3.11 |

   Everything else already matches: `tt-support-tools` at `main` HEAD (`18d8371`),
   `yowasp-yosys==0.55.0.0.post944`, `klayout==0.29.12`, `ciel`, and the
   `ihp-sg13cmos5l` PDK are pinned by `tt/requirements.txt` + `ciel`. The native
   `yosys` on the host PATH is irrelevant — the flow uses `yowasp-yosys`.

3. **Gate on early signals** so a bad iteration is killed before the ~4-hour sign-off:

   | Stage | ~time | Signal |
   |---|---|---|
   | Synthesis | ~15 min | area / buffer count (utilization must stay < ~60%) |
   | Placement | ~30 min | utilization < ~66% (else it hangs like the 66% run) |
   | Detailed routing | 1–2 h | violations → 0, no `DRT-0218` |
   | Sign-off STA | 3–4 h | Fmax ≥ 60 MHz + hold clean |

## Consequences

- **Faster, quieter iteration**: no CI queue, no broken commits on `main`, and early
  kill on the synthesis/placement/routing signals.
- **A trustworthy dry-run**: with librelane `3.1.0` + Python `3.11`, a local pass
  reproduces the CI's flow. The remaining gap is the runner OS (macOS vs ubuntu-26.04);
  the `yowasp-*` WASM tools make this negligible, but it is not literally zero.
- **CI remains the final sign-off**: we still push after a local pass and treat the CI
  `gds` result as authoritative.
- **Disable macOS sleep during local builds**: when the host sleeps, Docker Desktop
  pauses the container and the build freezes — wall-clock keeps counting but no compute
  progresses (the 14 h run above was mostly idle). Run the harden under `caffeinate -i`
  (or otherwise keep the machine awake) so the ~4 h estimate reflects real work.
