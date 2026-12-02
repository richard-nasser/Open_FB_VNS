// BRING-UP 1/4 -- flash on Pico A.
// Sends a known ramp over the A->B link at SAMPLE_RATE_HZ. Pair with bringup_uart_rx on Pico B.
#include <stdio.h>
#include "pico/stdlib.h"
#include "hardware/uart.h"
#include "board_config.h"
#include "link_protocol.h"

int main(void) {
    stdio_init_all();
    uart_init(LINK_UART_ID, LINK_BAUD);
    gpio_set_function(LINK_TX_PIN, GPIO_FUNC_UART);
    uart_set_format(LINK_UART_ID, 8, 1, UART_PARITY_NONE);

    uint8_t seq = 0;
    int16_t ramp = 0;
    absolute_time_t next = get_absolute_time();
    uint32_t sent = 0;

    while (true) {
        link_pkt_t p = { .sync = PKT_SYNC, .seq = seq++, .ecg = ramp, .bp = (int16_t)(1200 - ramp / 4) };
        p.chk = link_checksum(&p);
        uart_write_blocking(LINK_UART_ID, (const uint8_t *)&p, sizeof p);
        ramp += 7; if (ramp > 1000) ramp = -1000;
        if (++sent % SAMPLE_RATE_HZ == 0) printf("A: sent %lu packets\n", (unsigned long)sent);
        next = delayed_by_us(next, 1000000 / SAMPLE_RATE_HZ);
        sleep_until(next);
    }
}
