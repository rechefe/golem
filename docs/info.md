## How it works

Golem is a reprogrammable protocol-emulator ASIC: four small cycle-exact sequencers drive the
protocol pins with a program that a host loads over SPI. See `PLAN.md` in the repository; the
behaviour is specified in `spec/`.

The chip has an SPI slave (mode 0) for the host, 32 words of program memory and a TX and an RX
FIFO per sequencer, and an array of 13 input and 14 output protocol pins that every sequencer
can reach. MAC-assist units give each sequencer a fractional tick divider, a deadline timer and a
CRC, and share one bit stuffer, NRZI coder and packet detector. The host configures them at
addresses `0x50` to `0x6F`; out of reset they are bypassed and a tick is a clock cycle.

| Pins | Use |
|------|-----|
| `ui_in[0]`, `ui_in[1]`, `ui_in[2]` | Host SPI `CSn`, `SCK`, `MOSI` |
| `uo_out[3]` | Host SPI `MISO` |
| `uo_out[0]` | `ATTN`, high while an unmasked event waits for the host |
| `uio[7:0]` | Protocol pins 0 to 7, input or output, optionally open drain |
| `ui_in[7:3]` | Protocol input pins 8 to 12 |
| `uo_out[1]`, `uo_out[2]`, `uo_out[7:4]` | Protocol output pins 8 to 13 |

## How to test

Clock the design at 48 MHz and pulse `rst_n` low. Hold each `SCK` level for at least 4 clock
cycles (`SCK` at most 6 MHz). Each SPI frame is one command byte, `0x80 | address` to read or
`address` to write, followed by data bytes, most significant bit first. The register map is in
`spec/hst.md`.

1. Read register `0x00`: send `80 00` and the second byte on `MISO` is `47`.
2. Toggle `uio[0]` with sequencer 0. Send these four frames:

| Frame | Effect |
|-------|--------|
| `21 10` | The `SET` pin group of sequencer 0 is one pin wide, at pin 0 |
| `70 00` | Point at word 0 of sequencer 0's program |
| `71 E0 21 E0 01 E0 00 00 01` | `set pindirs, 1`; `set pins, 1`; `set pins, 0`; `jmp 1` |
| `10 01` | Run sequencer 0 |

`uio[0]` then repeats one cycle high and two cycles low, which a logic analyser shows.

## External hardware

A host with an SPI controller (the demo board's RP2040 or RP2350 will do) and a logic analyser
on `uio[0]`.
