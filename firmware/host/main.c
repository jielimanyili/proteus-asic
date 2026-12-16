// Demo: bring up tt_um_proteus on the Tiny Tapeout demo board — clock, reset,
// load a firmware program, assert GO, and read back the output pins.
//
// This is the "adjust inputs -> verify outputs" bring-up step, in firmware.

#include <stdio.h>
#include "pico/stdlib.h"
#include "hardware/pwm.h"
#include "host.h"

// Output-pin map: the chip's uo_out[7:0] -> RP2350 GPIOs (fill from the board's pins.h).
#define PIN_UO_OUT {12, 13, 14, 15, 16, 17, 18, 19}

static void clock_60mhz(void) {
    // 60 MHz on PIN_CLK via PWM. Per the challenge SPEC the RP2350 runs at
    // 120 MHz (sysclk from the 12 MHz crystal through the PLL) and the PWM
    // divides by exactly 2 -> 60 MHz, 50% duty.
    gpio_set_function(PIN_CLK, GPIO_FUNC_PWM);
    uint slice = pwm_gpio_to_slice_num(PIN_CLK);
    uint chan  = pwm_gpio_to_channel(PIN_CLK);
    pwm_set_clkdiv(slice, 1.0f);
    pwm_set_wrap(slice, 1);
    pwm_set_chan_level(slice, chan, 1);
    pwm_set_enabled(slice, true);
}

int main(void) {
    stdio_init_all();
    host_init();
    clock_60mhz();

    // Reset the chip (hold rst_n low briefly, then release).
    gpio_put(PIN_RST_N, 0);
    sleep_ms(10);
    gpio_put(PIN_RST_N, 1);
    sleep_ms(10);

    // SM0 owns out_pins[8..15] (the 8 output pins).
    for (int pin = 8; pin < 16; pin++)
        host_set_pin_owner(pin, 1);

    // Load a trivial program: SET PINS, 0xAA ; halt.
    //   SET PINS, 0xAA = 0x200000AA   -> drives out_pins[7:0] = 0xAA
    //   JMP 0, 1       = 0x00000001   -> self-loop (halt)
    host_write_imem(0, 0, 0x200000AA);
    host_write_imem(0, 1, 0x00000001);

    // GO SM0.
    host_go(0x01);

    // Read back the 8 output pins and verify they are 0xAA.
    sleep_ms(10);
    const uint8_t uo[8] = PIN_UO_OUT;
    uint8_t got = 0;
    for (int i = 0; i < 8; i++) {
        gpio_init(uo[i]);
        gpio_set_dir(uo[i], GPIO_IN);
        got |= (gpio_get(uo[i]) ? 1 : 0) << i;
    }
    printf("out_pins = 0x%02x (expected 0xAA)%s\n", got, got == 0xAA ? "  OK" : "  MISMATCH");

    // To run a real protocol program, load its instruction words via
    // host_write_imem() (generate them with firmware/progs.py). E.g. UART TX of
    // 0x55 (uart_tx(0x55, delay=30)) is the 22 words:
    //   0x20000001,0x40001e00,0x20000000,0x40001e00,0x20000001,0x40001e00,
    //   0x20000000,0x40001e00,0x20000001,0x40001e00,0x20000000,0x40001e00,
    //   0x20000001,0x40001e00,0x20000000,0x40001e00,0x20000001,0x40001e00,
    //   0x20000000,0x40001e00,0x20000001,0x40001e00

    return 0;
}
