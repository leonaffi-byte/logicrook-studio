// Uses every library block through its interrupt, then the timer and the console.
#include "system.h"

static volatile uint32_t edges, received, done, wraps, ticks, typed;
static char line[8];

static void on_pins(void) {
    uint32_t events = GP_EVENTS;
    GP_EVENTS = events;
    edges = edges << 8 | events;
}

static void on_serial(void) {
    while (SER_STATUS & FF_UART_RECEIVED) line[received++] = (char)SER_DATA;
}

static void on_spi(void) {
    MEM_STATUS = FF_SPI_DONE;
    done++;
}

static void on_i2c(void) {
    BUS_STATUS = FF_I2C_DONE;
    done++;
}

static void on_wrap(void) {
    FAN_WRAPPED = 1;
    wraps++;
}

static void on_timer(void) {
    ticks++;
    if (ticks == 3) on_interrupt(TIMER_INTERRUPT, 0);
    SYSTEM_TIMER_AT = SYSTEM_TIMER_AT + 2000;
}

static void on_key(void) {
    int c = key();
    if (c >= 0) typed = (uint32_t)c;
}

static uint32_t spi(uint32_t value) {
    uint32_t before = done;
    MEM_DATA = value;
    while (done == before) {}
    return MEM_DATA;
}

static void i2c(uint32_t command) {
    uint32_t before = done;
    BUS_COMMAND = command;
    while (done == before) {}
}

static void i2c_send(uint32_t value, uint32_t more) {
    BUS_DATA = value;
    i2c(FF_I2C_WRITE | more);
    print(BUS_STATUS & FF_I2C_ACKED ? " ok" : " none");
}

static void title(const char *name) {
    print(name);
    print_char(':');
}

static void show(uint32_t value) {
    print_char(' ');
    print_hex(value);
}

int main(void) {
    title("gpio");
    gp_dir_write(7);
    GP_RISE = 0x20;
    GP_FALL = 0x50;
    on_interrupt(GP_SLOT, on_pins);
    GP_OUT = 7;
    for (int i = 0; i < 8; i++) (void)GP_IN;
    show(gp_in_read() & 0x77);
    GP_OUT = 2;
    while ((edges & 0xff) != 0x50) {}
    show(edges);
    GP_RISE = 0;
    GP_FALL = 0;

    title("\nuart");
    SER_DIVIDER = 16;
    SER_IRQ_ON = 1;
    on_interrupt(SER_SLOT, on_serial);
    for (const char *t = "Rook"; *t; t++) {
        while (!(SER_STATUS & FF_UART_READY)) {}
        SER_DATA = (uint32_t)*t;
    }
    while (received < 4) {}
    print_char(' ');
    print(line);

    title("\nspi");
    on_interrupt(MEM_SLOT, on_spi);
    MEM_CONTROL = FF_SPI_HALF(4) | FF_SPI_SELECT;
    show(spi(0x12));
    show(spi(0x34));
    show(spi(0x56));
    MEM_CONTROL = FF_SPI_HALF(4);

    title("\ni2c");
    BUS_QUARTER = 4;
    on_interrupt(BUS_SLOT, on_i2c);
    i2c_send(0xA0, FF_I2C_START);
    i2c_send(0x10, 0);
    i2c_send(0x99, FF_I2C_STOP);
    i2c_send(0xA0, FF_I2C_START);
    i2c_send(0x10, 0);
    i2c_send(0xA1, FF_I2C_START);
    i2c(FF_I2C_READ | FF_I2C_ACK);
    show(BUS_DATA);
    i2c(FF_I2C_READ | FF_I2C_STOP);
    show(BUS_DATA);
    i2c_send(0x42, FF_I2C_START | FF_I2C_STOP);

    title("\npwm");
    FAN_PERIOD = 2000;
    FAN_LEVEL0 = 800;
    on_interrupt(FAN_SLOT, on_wrap);
    while (wraps < 2) {}
    uint32_t start = SYSTEM_TIME_LO, first = wraps;
    edges = 0;
    GP_RISE = 0x80;
    while (wraps < first + 8) {}
    uint32_t took = SYSTEM_TIME_LO - start;
    on_interrupt(FAN_SLOT, 0);
    GP_RISE = 0;
    print(took > 13000 && took < 17000 ? " period" : " wrong period");
    show(edges);

    title("\ntimer");
    uint64_t before = clocks();
    SYSTEM_TIMER_AT = (uint32_t)before + 2000;
    on_interrupt(TIMER_INTERRUPT, on_timer);
    while (ticks < 3) {}
    took = (uint32_t)(clocks() - before);
    delay_ms(1);
    print(took >= 6000 && took < 8000 ? " spaced" : " wrong time");
    show(ticks);
    before = clocks();
    delay_ms(2);
    took = (uint32_t)(clocks() - before);
    print(took >= CLOCK_HZ / 500 && took < CLOCK_HZ / 500 + 1000 ? " delayed" : " wrong delay");

    title("\nconsole");
    on_interrupt(CONSOLE_INTERRUPT, on_key);
    print(" ?");
    while (!typed) {}
    print_char((char)typed);
    print("\n");
    return 7;
}
