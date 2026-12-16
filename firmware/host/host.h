// RP2350 host firmware for tt_um_proteus — byte-serial host-interface driver.
//
// The Tiny Tapeout demo board's RP2350 drives the chip's pins + clock + reset.
// This header defines the pin map and the host-protocol API (ARCHITECTURE.md §5.1).
//
// Host protocol (8-bit parallel, clocked by HI_CLK while HI_CS_n is low):
//   1. assert HI_CS_n low
//   2. for each byte: put it on HI_DATA, pulse HI_CLK (rising edge), HI_CLK low
//   3. frame = {0xA5, cmd, len, payload[len], 0x00}
//   4. deassert HI_CS_n high
//
// Commands (see protocol_emu.v host parser):
//   0x01 write instruction memory  payload = {sm, pc, word[7:0], word[15:8], word[23:16], word[31:24]}
//   0x03 write config (pin owner)  payload = {pin, owner}
//   0x06 GO / halt                 payload = {go}
//
// Chip pin functions (from the top-level project.v / protocol_emu.v):
//   ui_in[7:0]  = HI_DATA    host -> chip data
//   uio[0]      = HI_CLK     host -> chip clock
//   uio[1]      = HI_CS_n    host -> chip chip-select (active low)
//   uo_out[7:0] = protocol outputs (chip -> host, read back)
//   uio[2:7]    = protocol bidirectional pins (chip <-> host)

#ifndef TT_HOST_H
#define TT_HOST_H

#include <stdint.h>
#include "pico/stdlib.h"

// ---- Pin map ----
// The RP2350 GPIOs that connect to each chip pin. The Tiny Tapeout demo board
// exposes ui_in/uo_out/uio/clk/rst_n on fixed GPIOs — update these to match your
// board revision's pins.h (see the Tiny Tapeout tt-demo / tt-sdk firmware).
#define PIN_HI_DATA  {0, 1, 2, 3, 4, 5, 6, 7}   // ui_in[7:0]
#define PIN_HI_CLK   8                          // uio[0]
#define PIN_HI_CS_N  9                          // uio[1]
#define PIN_CLK      10                         // chip clock (RP2350 PWM output)
#define PIN_RST_N    11                         // chip reset (active low)

// ---- Host protocol API ----
void host_init(void);
void host_frame(uint8_t cmd, const uint8_t *payload, uint8_t len);
void host_write_imem(uint8_t sm, uint8_t pc, uint32_t word);
void host_set_pin_owner(uint8_t pin, uint8_t owner);
void host_go(uint8_t go);

#endif
