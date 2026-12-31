/* Controlled bit-manipulation and CRC-like kernel (freestanding _start).
 * Highlights Zba/Zbb codegen differences on visionfive2, hifive-premier-p550,
 * and rp2350-rv32 when compiled with -O2/-O3.
 */

#include <stddef.h>
#include <stdint.h>

static uint32_t rot_right32(uint32_t x, unsigned int sh) {
    sh &= 31u;
    return sh == 0u ? x : ((x >> sh) | (x << (32u - sh)));
}

static unsigned int popcount32(uint32_t x) {
    unsigned int count = 0u;
    while (x != 0u) {
        x &= (x - 1u);
        count++;
    }
    return count;
}

static unsigned int clz32(uint32_t x) {
    if (x == 0u) {
        return 32u;
    }
    unsigned int n = 0u;
    while ((x & 0x80000000u) == 0u) {
        n++;
        x <<= 1;
    }
    return n;
}

static unsigned int ctz32(uint32_t x) {
    if (x == 0u) {
        return 32u;
    }
    unsigned int n = 0u;
    while ((x & 1u) == 0u) {
        n++;
        x >>= 1;
    }
    return n;
}

uint32_t bitmanip_crc(const uint8_t *data, size_t n) {
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; ++i) {
        crc ^= (uint32_t)data[i];
        crc = rot_right32(crc, 5u) ^ (uint32_t)(clz32(crc) + ctz32(crc) + popcount32(crc));
        for (unsigned int bit = 0u; bit < 8u; ++bit) {
            uint32_t mask = 0u - (crc & 1u);
            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return ~crc;
}

volatile uint32_t crc_out;

void _start(void) {
    const uint8_t payload[6] = {0x4Fu, 0x52u, 0x56u, 0x4Cu, 0x41u, 0x42u};
    crc_out = bitmanip_crc(payload, 6);
}
