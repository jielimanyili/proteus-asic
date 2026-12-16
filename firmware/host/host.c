#include "host.h"

static const uint8_t hi_data[8] = PIN_HI_DATA;

static void put_byte(uint8_t b) {
    for (int i = 0; i < 8; i++)
        gpio_put(hi_data[i], (b >> i) & 1);
    sleep_us(1);
    gpio_put(PIN_HI_CLK, 1);   // rising edge: chip samples
    sleep_us(1);
    gpio_put(PIN_HI_CLK, 0);
    sleep_us(1);
}

void host_init(void) {
    for (int i = 0; i < 8; i++) {
        gpio_init(hi_data[i]);
        gpio_set_dir(hi_data[i], GPIO_OUT);
    }
    gpio_init(PIN_HI_CLK);  gpio_set_dir(PIN_HI_CLK, GPIO_OUT);
    gpio_init(PIN_HI_CS_N); gpio_set_dir(PIN_HI_CS_N, GPIO_OUT);
    gpio_init(PIN_CLK);     gpio_set_dir(PIN_CLK, GPIO_OUT);
    gpio_init(PIN_RST_N);   gpio_set_dir(PIN_RST_N, GPIO_OUT);

    gpio_put(PIN_HI_CS_N, 1);  // deassert chip-select
    gpio_put(PIN_HI_CLK, 0);
}

void host_frame(uint8_t cmd, const uint8_t *payload, uint8_t len) {
    gpio_put(PIN_HI_CS_N, 0);  // activate
    sleep_us(1);
    put_byte(0xA5);
    put_byte(cmd);
    put_byte(len);
    for (uint8_t i = 0; i < len; i++)
        put_byte(payload[i]);
    put_byte(0x00);            // checksum
    sleep_us(1);
    gpio_put(PIN_HI_CS_N, 1);  // deactivate
}

void host_write_imem(uint8_t sm, uint8_t pc, uint32_t word) {
    uint8_t p[6] = {
        sm, pc,
        (uint8_t)(word), (uint8_t)(word >> 8),
        (uint8_t)(word >> 16), (uint8_t)(word >> 24)
    };
    host_frame(0x01, p, 6);
}

void host_set_pin_owner(uint8_t pin, uint8_t owner) {
    uint8_t p[2] = {pin, owner};
    host_frame(0x03, p, 2);
}

void host_go(uint8_t go) {
    uint8_t p[1] = {go};
    host_frame(0x06, p, 1);
}
