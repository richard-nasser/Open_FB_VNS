// BRING-UP 2/4 -- flash on Pico B. Open the USB serial monitor to read the report once per second.
// Expect: ~250 good packets/s, 0 bad checksums, 0 dropped. Then try raising LINK_BAUD / SAMPLE_RATE_HZ.
#include <stdio.h>
#include "pico/stdlib.h"
#include "hardware/uart.h"
#include "board_config.h"
#include "link_protocol.h"

int main(void) {
    stdio_init_all();
    uart_init(LINK_UART_ID, LINK_BAUD);
    gpio_set_function(LINK_RX_PIN, GPIO_FUNC_UART);
    uart_set_format(LINK_UART_ID, 8, 1, UART_PARITY_NONE);

    uint8_t buf[sizeof(link_pkt_t)];
    int n = 0;                       // bytes collected toward the current packet
    uint32_t good = 0, bad = 0, dropped = 0, resync = 0;
    int have_seq = 0; uint8_t last_seq = 0;
    int16_t last_ecg = 0, last_bp = 0;
    absolute_time_t report = make_timeout_time_ms(1000);

    while (true) {
        while (uart_is_readable(LINK_UART_ID)) {
            uint8_t c = uart_getc(LINK_UART_ID);
            if (n == 0 && c != PKT_SYNC) { resync++; continue; }   // hunt for sync byte
            buf[n++] = c;
            if (n == sizeof buf) {
                link_pkt_t *p = (link_pkt_t *)buf;
                if (link_checksum(p) == p->chk) {
                    if (have_seq) dropped += (uint8_t)(p->seq - last_seq - 1);
                    have_seq = 1; last_seq = p->seq; last_ecg = p->ecg; last_bp = p->bp; good++;
                } else { bad++; }
                n = 0;
            }
        }
        if (time_reached(report)) {
            printf("B: good=%lu bad=%lu dropped=%lu resync_bytes=%lu last ecg=%d bp=%d\n",
                   (unsigned long)good, (unsigned long)bad, (unsigned long)dropped,
                   (unsigned long)resync, last_ecg, last_bp);
            report = delayed_by_ms(report, 1000);
        }
    }
}
