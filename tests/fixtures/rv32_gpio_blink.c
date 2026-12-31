/* Integer-only MMIO-style GPIO blink kernel (freestanding _start).
 * Avoids M/A/F/D/V instructions so it targets esp32-c3, esp32-c6, rp2350-rv32,
 * and ch32v003 (rv32ec / ilp32e) cleanly.
 */

#include <stdint.h>

#define GPIO_OUT_ADDR 0x40010000u
#define GPIO_PIN_MASK 0x00000001u

static void delay_cycles(unsigned int count) {
    volatile unsigned int i = 0u;
    while (i < count) {
        i = i + 1u;
    }
}

void _start(void) {
    volatile uint32_t *gpio_out = (volatile uint32_t *)(uintptr_t)GPIO_OUT_ADDR;
    for (unsigned int step = 0u; step < 4u; ++step) {
        *gpio_out ^= GPIO_PIN_MASK;
        delay_cycles(8u);
    }
}
