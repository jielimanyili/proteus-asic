# Host firmware (RP2350, Tiny Tapeout demo board)

The RP2350 host firmware that drives `tt_um_proteus` on the demo board: it clocks the
chip, holds reset, loads a firmware program through the byte-serial host interface, and
asserts `GO`. This is the "adjust inputs → verify outputs" bring-up step, in firmware.

## Files

- `host.h` — pin map + host-protocol API
- `host.c` — the byte-serial host interface (`put_byte` / `host_frame` / `host_write_imem` / …)
- `main.c` — demo: clock + reset, load `SET PINS, 0xAA`, GO, read back + verify `0xAA`

## Host protocol (ARCHITECTURE.md §5.1)

8-bit parallel, clocked by `HI_CLK` while `HI_CS_n` is low. A frame is
`{0xA5, cmd, len, payload[len], 0x00}`. The chip samples `HI_DATA` on the rising edge
of `HI_CLK`.

| cmd | meaning | payload |
|---|---|---|
| `0x01` | write instruction memory | `{sm, pc, word[7:0], word[15:8], word[23:16], word[31:24]}` |
| `0x03` | write config (pin owner) | `{pin, owner}` |
| `0x06` | GO / halt | `{go}` |

This is a C translation of the cocotb `host_frame`/`host_byte` driver
(`test/test.py`), which is the validated reference for the protocol.

## Pin map

Fill `PIN_*` in `host.h` from the Tiny Tapeout demo board's `pins.h` (see the
`tt-demo` / `tt-sdk` firmware). Chip-pin functions:

- `ui_in[7:0]` = `HI_DATA` (host → chip data)
- `uio[0]` = `HI_CLK`, `uio[1]` = `HI_CS_n` (active low)
- `uo_out[7:0]` = protocol outputs (chip → host, read back)
- `uio[2:7]` = protocol bidirectional pins
- `clk` = 60 MHz (RP2350 PWM ÷ 2), `rst_n` = active-low reset

## Build

With the Raspberry Pi Pico SDK for the RP2350:

```sh
# set PICO_SDK_PATH, then
cmake -S . -B build && cmake --build build
```

## Program words

Generate the instruction words for a protocol program with the Python firmware suite,
then load them via `host_write_imem()`:

```sh
python3 -c "import sys; sys.path.insert(0,'..'); from progs import uart_tx; print([hex(w) for w in uart_tx(0x55, delay=30)])"
```

## FPGA rehearsal

The same firmware + host protocol drives the RTL on an FPGA before silicon: synthesize
`project.v` + `protocol_emu.v` for your FPGA, wire `tt_um_proteus`'s `ui_in`/`uo_out`/
`uio`/`clk`/`rst_n` to the same GPIOs, and run this firmware unchanged.

**Synthesis proof** (`synth_ice40.ys`): `yosys` maps the design to **~8.8K logic cells
+ 3 block RAMs** with no errors. Note two things:

- The per-SM instruction memories (flop arrays) are auto-inferred as **block RAM**
  (`SB_RAM40_4K`) — the FPGA equivalent of the SRAM macros the ASIC flow couldn't land
  (`PSM-0069`), so area is a non-issue on FPGA.
- ~8.8K LCs is ~114% of the iCE40 **HX8k** (7680), so pick a mid-size part — a Lattice
  **ECP5** (e.g. ULX3S / OrangeCrab) or Xilinx **Artix-7** — not the tiny iCE40.

```sh
yosys firmware/host/synth_ice40.ys        # synthesis proof + stats
# full bitstream (add a .pcf with your board's pin constraints):
yosys -q -p 'read_verilog src/project.v src/protocol_emu.v; synth_ice40 -top tt_um_proteus; write_json proteus.json'
nextpnr-ecp5 --json proteus.json --lpf pins.lpf --textcfg proteus.config   # e.g. ECP5
```

