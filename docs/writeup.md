# Golem: competition write-up

Golem is a reprogrammable protocol-emulator ASIC for the Jane Street Protocol Emulator ASIC
competition, built for Tiny Tapeout on IHP 130 nm CMOS5L. Repository:
<https://github.com/rechefe/golem>.

The normative behaviour is in `spec/`; this file summarises it. Requirement IDs (`SEQ-ENC-002`)
are the spec's own; `#n` is an issue or PR in the repository.

The die is 8x4 Tiny Tapeout tiles, 1724 x 711 um, clocked at 48 MHz.

## 1. Summary

Golem is four small, cycle-exact sequencers that drive and sample a shared array of protocol
pins. A host (the RP2040 or RP2350 on the Tiny Tapeout demo board) loads a program into each
sequencer over SPI, configures its pins, starts it, and moves data through per-sequencer TX and RX
FIFOs over the same link. A protocol is a program of at most 32 16-bit instructions plus a few
configuration bytes. The chip has no logic for any one protocol: the MAC-assist units are
configurable helpers (a tick divider, a deadline timer, a CRC with a programmable polynomial, a
bit stuffer, a line coder, a packet-boundary detector) that a program uses or leaves alone.

The instruction set (`spec/seq.md`) is close to the RP2040 PIO's. That is a result, not a
starting point: the project's workload study wrote UART, SPI, I2C, SWD and USB low-speed as
pseudo-assembly against a minimal machine and kept only what those programs needed. The study
(`spec/workloads/summary.md` on branch `spec/3-workload-study`) names four departures from PIO,
each forced by a workload: a conditional branch whose pin index is in the instruction
(`SEQ-JMP-004`, needed by I2C), and three MAC-assist features: a CRC/stuffer/coder chain in the
sequencer's clock-enable path as well as its data path (USB bit stuffing), a deadline timer that
can break a blocked `WAIT` (I2C clock stretching), and a fractional tick divider with edge resync
(UART and USB receive). All four are in this build: the MAC units (`spec/mac.md`) were wired into
the chip by #299 on 2026-12-31. Out of reset they are bypassed and every clock is a tick.

What is demonstrated today, in simulation of the RTL of the whole chip (`test/test_programs.py`
and `test/test_chip_usb.py`):

- a UART transmitter and receiver on two sequencers at once, full duplex, with framing-error
  detection through an IRQ flag;
- an SPI mode-0 master, full duplex, including backpressure when the host leaves the RX FIFO full;
- an I2C single master with open-drain pins, clock stretching, repeated START, reads, writes and
  NAK recovery;
- an SWD host (debugger side): a read program and a write program on two sequencers that share
  SWDIO and SWCLK, checked for writes, reads, WAIT, FAULT, no answer and a wrong read parity;
- a JTAG host (IEEE 1149.1): one program that clocks the TAP while the host computes TMS,
  checked for reset, IDCODE, instruction and data register scans, a register written and read
  back, and a 300-bit BYPASS scan that the host leaves unread until both FIFOs stop it;
- a USB low-speed device, the part with a deadline: a receiver and a transmitter on two
  sequencers with the MAC units, which ACKs a data packet with a good CRC16 inside USB's
  turnaround window, ignores a bad one, and sends no ACK for a packet the RX FIFO could not take;
- a WS2812 LED data line, checked bit by bit against the datasheet's timing by a chain of LED
  models, with the host feeding a 12-LED strip while it is being sent;
- a 1-Wire bus master at standard speed: reset and presence, and Read ROM from a DS18B20-like
  slave whose timing is as late and short as the datasheet allows;
- an NEC infrared transmitter (38 kHz carrier) and receiver running at once on two sequencers;
- a VGA 640x480 output on all four sequencers, a colour-bar picture that the test rebuilds from
  the pads and compares pixel by pixel.

Each program is assembled, loaded over the host SPI link as a host would load it, run, and
checked against an independent far-end model on the pins. The tests use only the top-level
ports, so they also run on the gate-level netlist (`GATES=yes`).

The `gds` workflow (`.github/workflows/gds.yaml`) hardens the design, runs the Tiny Tapeout
precheck and runs the whole-chip bench (`test.py`, `test_programs.py`, `test_top.py`,
`test_chip_mac.py` and `test_chip_usb.py`, `test/Makefile`) on the gate-level netlist. Only the
whole-chip bench runs on the netlist: the block-level benches (`Makefile.seq`, `.pmm`, `.hst`,
`.fif`, `.uart_tx`, `.mac` and the others) run on RTL only, also inside that job. The MAC build
on 8x4 at 48 MHz, gds run 53215730759 on 72e1145 (2027-01-01/02), passed GDS, gate level and
precheck (section 8). Its `src/`, `rtl/` and `info.yaml` are the same as `main`'s at fc3f7e8,
and its tests include every program above, so each has run on the netlist, the VGA test with 8
visible lines. Two whole-chip tests do not run at gate level: the full VGA frame, which runs
only when asked for (`VGA_FULL=1`), and the NEC test at the real bit rate, skipped on the
netlist for its length (700 000 clocks).

## 2. Architecture

```mermaid
flowchart LR
    host["Host MCU<br/>(SPI master)"] -- "CSn, SCK, MOSI<br/>ui_in[2:0]" --> sync["2-flop synchronisers<br/>(TOP-SYN-002)"]
    sync --> hst["golem_hst<br/>SPI slave, mode 0<br/>128-byte register map"]
    hst -- "MISO uo_out[3]<br/>ATTN uo_out[0]" --> host
    hst -- "PMEM_PTR / PMEM_DATA" --> pmm["golem_pmm<br/>4 x 32 x 16-bit words<br/>(flip-flops)"]
    hst -- "config bytes<br/>(cfg_decode)" --> seq
    hst -- "RUN, SRST, IRQ clear" --> seq
    pmm -- "instr at pc<br/>(combinational)" --> seq["golem_seq_array<br/>4 sequencers +<br/>protocol pin array"]
    seq -- "pc" --> pmm
    hst -- "TXD / RXD windows" --> fif["golem_fif<br/>TX + RX FIFO per sequencer<br/>4 x 32-bit each"]
    fif -- "tx_data, rx_full" --> seq
    seq -- "tx_pop, rx_push, stall" --> fif
    fif -- "levels, sticky errors" --> hst
    hst -- "config bytes 0x50..0x6F<br/>RUN, SRST" --> mac["golem_mac<br/>MAC-assist units"]
    seq -- "maccfg, pin_in, chain data" --> mac
    mac -- "tick_en, mac_flags, mac_crc,<br/>chain, trap, irq_set" --> seq
    seq <-- "uio[7:0], ui_in[7:3], uo_out[7:4,2:1]" --> pins(["protocol pins"])
```

The top level, `rtl/src/top.ml`, instantiates five blocks and wires them by the signal names of
their spec interface tables:

| Block | Spec | RTL | What it is |
|-------|------|-----|------------|
| `golem_hst` | `spec/hst.md` (`HST-*`) | `rtl/src/hst.ml` | SPI slave, mode 0, oversampled in the core clock domain; a flat map of 128 one-byte registers with an auto-incrementing address; the program-load and FIFO windows; `RUN`, `SRST`, `IRQ`, `ATTN`. |
| `golem_pmm` | `spec/pmm.md` (`PMM-*`) | `rtl/src/pmm.ml` | Instruction memory: `N` x 32 words x 16 bits = 2048 flip-flops, read combinationally at `pc` so a taken branch costs no cycle (`PMM-MEM-002`). Park-and-reload for programs longer than 32 words (`PMM-PAR-*`). |
| `golem_seq_array` | `spec/seq.md` (`SEQ-*`) | `rtl/src/seq_array.ml`, `seq_core.ml`, `seq_pins.ml` | Four sequencer cores, their configuration registers, the protocol input synchronisers and the pin output registers. |
| `golem_fif` | `spec/fif.md` (`FIF-*`) | `rtl/src/fif.ml` | Two FIFOs per sequencer (TX and RX), `DEPTH` = 4 words of 32 bits each, levels, park/stall status and sticky overflow/underflow bits. |
| `golem_mac` | `spec/mac.md` (`MAC-*`) | `rtl/src/mac.ml` | MAC-assist units, wired in by #299: per sequencer a fractional tick divider with resync, a deadline timer and a 16-bit CRC; once, a claimable bit stuffer and NRZI coder and a SOP/EOP detector. Configured by the host at `0x50` to `0x6F` (`MAC-MAP-001`); bypassed out of reset. `src/golem.v` also holds `golem_mac_crc32`, the `CRC_W` = 32 build, for tests only (#346, `MAC-CRC-005`); the chip does not use it. |

**One sequencer.** State is `PC` (5 bits), scratch registers `X` and `Y`, and 32-bit shift
registers `OSR` (filled from the TX FIFO) and `ISR` (drained to the RX FIFO), each with a shift
counter, direction and autopull/autopush threshold (`SEQ-REG-*`); no ALU, data memory or stack.
Each instruction is applied at exactly one tick edge and may add up to 31 delay ticks
(`SEQ-EXE-001`, `SEQ-EXE-003`). A sequencer stops for exactly four causes, reported one-hot to the
host: no tick, a delay, a false `WAIT`, or a blocking FIFO access (`SEQ-EXE-004`). There is no
fetch stall or arbitration, so a program's pin waveform is computable from its source
(`SEQ-EXE-006`).

**The pin array.** Instructions address an input space of 13 pins and an output space of 14
(`seq.md`, "Pin index spaces"), through four windows per sequencer, `OUT`, `SET`, `IN` and
side-set, each a base and a width. Per pin the host sets open drain (`uio` only), output and
input invert, and synchroniser depth 1 or 2 (`SEQ-PIN-007` to `-010`). If two sequencers write a
pin at one edge the lowest-numbered wins (`SEQ-PIN-006`). Eight IRQ flags are shared by all
sequencers and the host (`SEQ-IRQ-001`), and a MAC deadline timer can raise one (`SEQ-IRQ-004`);
that is how sequencers hand off within a bit time.

### Pin map

From `spec/top.md` (`TOP-PIN-002` to `TOP-PIN-006`) and `info.yaml`:

| TT pin | Use | Pin index |
|--------|-----|-----------|
| `ui_in[0]`, `ui_in[1]`, `ui_in[2]` | Host SPI `CSn`, `SCK`, `MOSI` | none |
| `uo_out[3]` | Host SPI `MISO` | none |
| `uo_out[0]` | `ATTN`: high while an unmasked cause is pending (`HST-ATN-003`) | none |
| `uio[7:0]` | Bidirectional protocol pins, optional open drain | in 0..7, out 0..7 |
| `ui_in[7:3]` | Input-only protocol pins | in 8..12 |
| `uo_out[1]`, `[2]`, `[4]`, `[5]`, `[6]`, `[7]` | Output-only protocol pins | out 8..13 |

The host link uses no `uio` pin. MISO is on `uo_out[3]` so both demo-board generations can run
the link from a hardware SPI peripheral (`spec/top.md`, "Pin map"). `JMP pin` reaches input
indices 0 to 7 only (`SEQ-JMP-004`), so a pin a program branches on must be a `uio`.

### Clock and reset

- One clock domain: `clk` clocks every flip-flop and nothing derives or gates a clock
  (`TOP-CLK-001`). Clock: 48 MHz target (see `src/config.json`, `CLOCK_PERIOD` 20.833 ns;
  `TOP-CLK-002`). 48 rather than 50 MHz because USB low speed is then exactly 32 cycles per bit.
- The host's `SCK` is data, not a clock. The link oversamples it, so each `SCK` level must last at
  least 4 `clk` cycles: `SCK` at most 6 MHz at the target clock (`TOP-CLK-004`, `HST-FRM-002`).
- `rst_n` passes two flip-flops and becomes `clear`, a synchronous active-high reset for every
  block (`TOP-RST-001`). Out of reset all outputs are low, every `uio` is an input, every
  sequencer is parked and every configuration bit is 0 (`TOP-RST-*`, `SEQ-RST-003`,
  `HST-CTL-001`). Instruction memory has no reset contents (`PMM-RST-001`).
- Pad latency: 1 cycle out, 1 or 2 in, a 4-cycle round trip at depth 2 (`TOP-LAT-001` to `-004`).

## 3. Instruction set

`spec/seq.md` is the normative reference, frozen with MAS v1. A word is 16 bits:
`instr[15:13]` opcode, `instr[12:8]` delay/side-set, `instr[7:0]` operands (`SEQ-ENC-001`). All
eight opcodes are used; there is no second word length and no escape (`SEQ-ENC-002`).

| `[15:13]` | Mnemonic | Operand fields | Delay/side-set | Requirements |
|-----------|----------|----------------|----------------|--------------|
| 0 | `JMP cond, addr` | `cond` = `[7:5]`, `addr` = `[4:0]` | yes, except `pin` and `macflag` | `SEQ-JMP-001` to `-005` |
| 1 | `WAIT pol, src, idx` | `pol` = `[7]`, `src` = `[6:5]` (pin, irq, macflag), `idx` = `[4:0]` | yes | `SEQ-WAI-001`, `-002` |
| 2 | `IN src, n` | `src` = `[7:5]` (pins, x, y, null), `n` = `[4:0]`, 0 means 32 | yes | `SEQ-IN-001` to `-003` |
| 3 | `OUT dst, n` | `dst` = `[7:5]` (pins, pindirs, x, y, null, maccfg), `n` = `[4:0]` | yes | `SEQ-OUT-001` to `-004` |
| 4 | `PUSH` / `PULL` | `dir` = `[7]` (0 push, 1 pull), `iffull`/`ifempty` = `[6]`, `block` = `[5]` | yes | `SEQ-FIO-001` to `-004`, `SEQ-REG-005`, `-006` |
| 5 | `MOV dst, op src` | `dst` = `[7:5]` (pins, pindirs, x, y, isr, osr), `op` = `[4:3]` (none, invert, bit-reverse), `src` = `[2:0]` (pins, x, y, isr, osr, crc, null) | yes | `SEQ-MOV-001` to `-004` |
| 6 | `IRQ` | `clear` = `[7]`, `wait` = `[6]`, `i` = `[5:3]` | yes | `SEQ-IRQ-001` to `-005` |
| 7 | `SET dst, imm` | `dst` = `[7:5]` (as `OUT`), `imm` = `[4:0]` | yes | `SEQ-SET-001`, `SEQ-OUT-003` |

`JMP` conditions (`SEQ-JMP-002`): 0 `always`, 1 `!x`, 2 `x--` (branch if `X` is non-zero, then
decrement), 3 `!y`, 4 `x!=y`, 5 `!osre` (output shift register not exhausted), 6 `pin`, 7
`macflag`. For conditions 6 and 7, `instr[12:8]` is not a delay or side-set but
`{pol, -, i[2:0]}`: the polarity and a pin or flag index carried in the instruction
(`SEQ-ENC-006`), where PIO configures one jump pin per state machine. It is what lets I2C `WAIT` on
SCL and branch on SDA four ticks apart.

**Delay and side-set** (`SEQ-ENC-003` to `SEQ-ENC-005`). The per-sequencer field `SIDE_WIDTH`
(0 to 5) splits `instr[12:8]`: the top `SIDE_WIDTH` bits are a value written to the side-set pins
(or their directions, with `SIDE_PINDIRS`), the rest is a delay `d`, and the instruction occupies
`d + 1` ticks. The side-set is written at the instruction's first tick even if the instruction
then blocks, which is what lets `pull block side 1` drive SCL low while waiting for data.

A reserved field value makes the instruction a no-op that still delays, side-sets and advances
`PC`; nothing traps (`SEQ-ENC-007`). `nop` is an assembler alias for a `jmp` to the next word.
There is no call, return, indirect branch, arithmetic or `y--`; wider constants come from the TX
FIFO (`out x, n`).

## 4. Toolchain and programs

### The assembler

`test/asm/assembler.py` (standard-library Python, about 360 lines; its docstring is the syntax
reference) takes PIO-style source with `.program`, `.side_set N [pindirs]`, `.define`, labels,
`[delay]` and `side V`. `spec/seq.md` leaves mnemonics to the assembler on purpose. Beyond field
ranges it enforces that every instruction under `.side_set N` carries `side V`, since the hardware
has no "side-set absent" bit (`SEQ-ENC-005`); that `jmp pin` and `jmp macflag` take no delay or
side-set, since those bits are the index and polarity (`SEQ-ENC-006`); and that reserved values
and a 33rd instruction are errors. Nothing is truncated silently.

```python
from asm import assemble
program = assemble(source, OUT_BASE=12, OUT_WIDTH=1, OSR_DIR=1)  # words, config, labels
program.load_bursts(0)   # [(0x20, 6 config bytes), (0x70, pointer byte + program bytes)]
```

`test/asm/test_assembler.py` checks every row of the opcode map against hand-written words and a
second decoder that shares no constant with the assembler.

### Example programs

All ten live in `test/asm/`, each with its pin assignment, its host word format and a
far-end model that sees only pad levels. Assembled sizes: UART TX 9 words, UART RX 13, SPI
master 11, I2C master 30, SWD read 29, SWD write 31, JTAG 4, USB receiver 32 and transmitter
25, WS2812 11, 1-Wire master 24, NEC transmitter 27 and receiver 29, VGA 12, 27, 17 and 16 (one
program per sequencer), against the 32-word limit.

**UART** (`test/asm/uart.py`): 8N1, LSB first, 8 ticks per bit; TX on sequencer 0 (`uio[0]`), RX
on sequencer 1 (`uio[1]`). The TX program:

```
    set pins, 1                 ; idle level first, then drive the pad
    set pindirs, 1
tx_loop:
    pull block                  ; wait for a byte with the line high
    set pins, 0                 ; start bit: this tick and the next 7
    set x, 7            [6]
tx_bit:
    out pins, 1         [6]     ; 7 ticks, LSB first
    jmp x--, tx_bit             ; 1 tick
    set pins, 1         [7]     ; stop bit
    jmp tx_loop
```

The RX program waits for the start edge, samples the middle of each bit with `in pins, 1 [6]`,
checks the stop bit with `jmp !pin`, and on a framing error raises IRQ flag 0 and drops the byte
(`mov isr, null`).

**SPI master** (`test/asm/spi.py`): mode 0, 8 bits MSB first, one `CSn` frame per byte, 6 ticks
per bit. SCK is side-set, so it changes in the same tick as MOSI; SCK, MOSI and `CSn` are on
output-only pins `uo_out[5..7]`, MISO on `ui_in[3]`. The inner loop:

```
bit:
    out pins, 1         side 0  [2]     ; MOSI changes as SCK falls
    nop                 side 1
    in pins, 1          side 1
    jmp x--, bit        side 1
    push block          side 0          ; holds the frame open if the RX FIFO is full
```

MISO is sampled 4 ticks after the SCK fall that changes it, which at one cycle per tick leaves the
slave one cycle of clock-to-out (`TOP-LAT-003`).

**I2C master** (`test/asm/i2c.py`): SDA on `uio[0]`, SCL on `uio[1]`, open drain, with SCL as
side-set onto pin directions. One TX word per bus byte carries START, the byte, the ACK to send and
STOP; one RX word returns the byte and the ACK seen. Clock stretching is `wait 1, pin SCL` after
releasing SCL; `jmp pin SDA, nak` reads the ACK; a NAK raises IRQ flag 1 and drops the queued
words up to the next START. `mov osr, ~osr` maps a data byte to open-drain directions.

**SWD host** (`test/asm/swd.py`, model tests in `test/asm/test_swd.py`): Arm ADIv5, debugger
side. SWDIO is `uio[0]`, turned round with `pindirs`; SWCLK is the side-set on `uo_out[5]`; a bit
is 4 ticks low and 4 high. The read and write programs run on two sequencers that share both
pins, so the host runs one transfer at a time. The sequencer has no XOR, so the host computes
both parity bits it sends and checks the one it reads. Line reset and the JTAG-to-SWD sequence
are not in the programs.

**JTAG host** (`test/asm/jtag.py`, model tests in `test/asm/test_jtag.py`): IEEE 1149.1. TCK is
the side-set on `uo_out[5]`, TDI and TMS the two-pin `OUT` group on `uo_out[6]` and
`uo_out[7]`, TDO is `ui_in[3]`; a bit is 4 ticks low and 4 high, and TDO is read 3 ticks after
the rise. The program is four words and knows nothing of the TAP: each TX word carries 16
clocks as (TMS, TDI) pairs, the host computes TMS for reset, IR and DR scans, and the RX FIFO
returns one TDO bit per clock, 32 to a word. TCK stops low while the program waits for a TX
word and high while the RX FIFO is full. There is no `TRST`; the TAP is reset with five clocks
of TMS high.

**USB low-speed device** (`test/asm/usb.py`, model tests in `test/asm/test_usb.py`, whole chip
in `test/test_chip_usb.py`; #355, #367): the part of a device with a deadline. D+ is `uio[0]`,
D- `uio[1]`; a tick is 4 clocks and a bit 8 ticks (1.5 Mbit/s), with the divider resynced on D+
(`MAC-CLK-002`). Sequencer 0 receives with the MAC units doing NRZI, bit stuffing, SOP/EOP and
CRC16; sequencer 1 transmits the handshake and owns a deadline timer, so a packet that is not
stored in time gets no answer (`MAC-TMR-*`). The whole-chip test checks that a good data packet
is ACKed and read back whole, that a bad CRC16 gets no answer and raises a flag, that a packet
with stuffed bits is ACKed, that a packet the RX FIFO cannot take is not ACKed (#367), and that
a NAK the host queues replaces the ACK. The answer starts 2.88 bit times after the EOP on the
whole chip, inside USB 2.0's window of 2 to 7.5. Limits: the host queues one expected token,
read once from the TX FIFO, and the CRC5 is checked by an exact match of the whole token, so
the device answers one address, endpoint and PID; there are no IN transactions; the data PID is
not checked (the receiver uses all 32 words); buffering and enumeration are the host's.

**WS2812** (`test/asm/ws2812.py`, #361): the LED data line on `uo_out[1]`, one clock per tick.
A bit is 60 clocks (1.25 us), high for 19 (a 0) or 38 (a 1). The host sends a bit count, then
one word per LED. The far end is a chain of LED models that decodes each bit by its high time,
checks every high and low time against the datasheet's tolerance, latches on the 50 us reset
and passes extra bits on; the whole-chip test sends two frames back to back into three LEDs,
then a 12-LED strip that the host feeds while it is being sent. Limits: the gap after a frame is
64 us, which covers the 50 us reset but not the 280 us newer WS2812B parts need; the host must
deliver each LED word within 30 us, or the line rests low inside a frame.

**1-Wire master** (`test/asm/onewire.py`, #362): DQ on `uio[0]`, open drain, one tick per us
from the tick divider. One TX word per operation: a reset with presence detect, or eight slots
that write a byte and read the line in each. The far end is a DS18B20-like slave that times
what the master drives against the datasheet's limits; the whole-chip test resets an empty bus
(no presence), then reads the ROM code from a slave whose presence pulse and read 0 are as late
and short as allowed, and the host checks the CRC8. The slave knows only reset and Read ROM, so
only those are tested; standard speed only.

**NEC infrared** (`test/asm/nec.py`, #364): the transmitter drives the 38 kHz-modulated LED
signal on `uo_out[5]` (a tick is an eighth of a carrier period); the receiver reads a
demodulator module's output on `uio[1]` at T/16 per tick and pushes the frame's four bytes as
one word, a repeat code as 0, and raises IRQ flag 0 on a bad frame. Both run at once on the
whole chip, with the dividers and the far end's timing scaled down: two frames out; frames, a
repeat code and a bad inverted byte in. A second test, on RTL only, runs the real rate: a 9 ms
leader of 38 kHz carrier and a received repeat code. Limits: the receiver checks only the
command's inverse (the address pair does not fit in the 32 words and is the host's to check); a
frame cut short is not timed out, so the next frame is lost and, for cuts after 14 to 18 bits,
a wrong word can be pushed with no flag (`test/asm/nec.py`); the input must be a `uio` pin
(`SEQ-JMP-004`); the transmitter sends no repeat codes.

**VGA 640x480** (`test/asm/vga.py`, #363): four sequencers. Sequencer 0 times the line and
drives HSYNC on `uio[0]`; sequencer 1 counts lines and drives VSYNC on `uio[1]`; sequencer 2
draws the pixels; sequencer 3 toggles a band pin, `uio[2]`, that sequencer 2 branches on. They
hand off through IRQ flags. A pixel is 2 clocks, 24 MHz instead of 25.175, so the frame rate is
57.14 Hz. Colour is 2 bits each of R, G and B on the six output-only pins; the picture is 64
colour bars of 10 pixels whose order flips every 80 lines. The far end is a monitor model that
measures both syncs and the colour pins with no tolerance and rebuilds the frame. The full
640x480 frame passes on the whole chip with `VGA_FULL=1` (about 4 minutes of simulation), and
its image is byte-identical to the one the model run draws; CI and the gate-level run draw 8
visible lines.

### Loading and running a program over SPI

A transfer is mode 0, MSB first: a command byte `{rw, addr[6:0]}` (`HST-FRM-004`; write `addr`,
read `0x80 | addr`), then data bytes at an address that increments per byte, except in a window,
where it holds (`HST-FRM-006`, `HST-WIN-001`). The map is in `spec/hst.md`. The sequence
`test/test_programs.py` uses:

1. Pulse `rst_n` low (all sequencers parked), then read `ID`: send `80 00`; the second byte back is
   `0x47`.
2. Write sequencer `s`'s six configuration bytes in one burst at `0x20 + 8s`: `PMAP_OUT`,
   `PMAP_SET`, `PMAP_IN`, `PMAP_SIDE`, `OSHIFT`, `ISHIFT` (`HST-MAP-004`).
3. Write per-pin modes if the program needs them (any time before step 7): `OD` (`0x40`),
   `OINV0/1`, `IINV0/1`, `SDEPTH0/1` (`0x41` to `0x46`). The I2C test writes `OD` = `0x03`.
   If the program uses the MAC units, write their configuration in the same way: `MSEL` at
   `0x50` picks the sequencer whose fields `0x51` to `0x66` then write (tick divider, deadline
   timer, CRC); the shared stuffer, coder, detector and CRC-select fields are at `0x67` to
   `0x6C` (`MAC-MAP-001`). The 1-Wire, NEC and USB tests do this.
4. Load the program in one transfer: command `0x70`, the pointer byte `s << 5` (`PMEM_PTR`), then
   two bytes per instruction, high byte first, into `PMEM_DATA` (`HST-PGM-001`, `HST-PGM-002`).
   The pointer carries from the word index into the sequencer index, so one 258-byte transfer can
   load all four. At 6 MHz one program takes 88 us (`hst.md`, "Observations").
5. Optionally queue data: 4 bytes per word, MSB first, to `TXD<s>` at `0x74 + s`
   (`HST-FIO-001`).
6. Set `ATTN_MASK` (`0x14`) for the causes the host wants on the `ATTN` pin: RX word available,
   running program starved, FIFO error, IRQ flag set (`HST-ATN-002`).
7. Start: set bit `s` of `RUN` (`0x10`).
8. Service: on `ATTN`, read `ATTN_CAUSE` (`0x13`), then `SSTAT<s>`/`SLVL<s>` (`0x08 + 2s`,
   `0x09 + 2s`: park, stall cause, FIFO levels), `IRQ` (`0x12`) and `SERR<s>` (`0x18 + s`). Read
   RX words from `RXD<s>` (`0x78 + s`). Clear by writing 1s to `ATTN_CAUSE`, `IRQ` or `SERR<s>`.

`docs/info.md` ("How to test") gives the smallest example, four frames that toggle `uio[0]`:
`21 10` (one-pin `SET` group at pin 0), `70 00`, `71 E0 21 E0 01 E0 00 00 01`
(`set pindirs, 1`; `set pins, 1`; `set pins, 0`; `jmp 1`), `10 01`.

Parking one sequencer, reloading it and restarting it leaves the others running; a program
longer than 32 words can run in phases this way, outside any deadline window (`PMM-PAR-*`).

## 5. Flexibility

The judging question is whether the chip can be reprogrammed for protocols it was not designed
for. Golem's answer is structural: there is no logic for any one protocol in the chip as built.
UART, SPI, I2C, SWD, JTAG, USB, WS2812, 1-Wire, NEC and VGA exist only as files in `test/asm/`,
and the whole-chip tests load them over the host link like any other program. A new protocol is
a new program, a pin configuration, MAC settings if it uses the units, and a host-side word
format.

Every program since the chip was wired was added that way. SWD (#327, 2026-12-30) and JTAG (#343,
2026-12-31) came after the core chip was wired; USB low speed (#355, with #367 on 2027-01-01),
WS2812 (#361), 1-Wire (#362), NEC (#364) and VGA (#363), all on 2026-12-31, came after the MAC
units were wired (#299, the same day). Each PR changed only files under `test/`: the programs,
a far-end model and their tests. No RTL or spec file changed. SWD and USB were workload-study
protocols, and the MAC units were designed for USB, so they show the reprogramming path on the
finished chip, not protocols outside what the chip was sized for. JTAG was a planned target
(`PLAN.md`'s Must tier lists JTAG/SWD, and the `SEQ-PIN-002` and `SEQ-MAC-002` Notes size the
pin group for its `out pins, 2`), but the study had no JTAG program, and none existed until
JTAG's PR, #343.

1-Wire, WS2812, NEC and VGA were added at the owner's request to show protocols the competition
does not list (it lists UART, SPI, I2C, USB low speed, 10 Mbit Ethernet, JTAG, SWD, PS/2 and
CAN). None of the four is named in `PLAN.md` or in `spec/`, and none was among the workload
study's programs (UART, SPI, I2C, SWD, USB low speed), so none was a planned target. 1-Wire and
NEC use the tick divider; WS2812 and VGA run at one tick per clock.

A program can drive and sample any pin with exact tick timing, make a clock with side-set in the
same tick as data, shift 1 to 32 bits in either bit order, wait or branch on pins, flags and
counters, use open drain, divide its tick by a fractional ratio, put a CRC, a bit stuffer and a
line coder between its shift registers and the pins, break a blocked wait with a deadline, and
coordinate up to four sequencers through IRQ flags. Status per protocol ("written" means on
`main` and passing on the chip RTL; the rest is analysis):

| Protocol | Status | What it needs from Golem |
|----------|--------|--------------------------|
| UART, SPI master, I2C master | Written, tested on the whole chip | Nothing beyond this build. Real-world bit rates come from the tick divider (`MAC-CLK-001`); the whole-chip tests run them at one tick per clock (section 8). |
| SWD | Written, tested on the whole chip (#327): a read and a write program on two sequencers, `test/asm/swd.py`, `test_programs.test_swd_loaded_over_host_spi` | Nothing beyond this build; the host computes and checks parity. |
| JTAG | Written, tested on the whole chip (#343): one program, `test/asm/jtag.py`, `test_programs.test_jtag_loaded_over_host_spi` | Nothing beyond this build: 4 pins, `out pins, 2` for TDI/TMS, side-set TCK; the host computes TMS. No `TRST`. |
| USB low speed (device) | Written, tested on the whole chip (#355, #367): a receiver and a transmitter, `test/asm/usb.py`, `test_chip_usb.test_mac_flg_001_usb_ls_handshake_over_the_chip` | The MAC units: NRZI, bit stuffing that stalls the sequencer's tick, CRC16 with a residue flag, tick resync, SOP/EOP detection and a deadline timer. The two sequencers hand off through IRQ flags. One token per run, no IN transactions (section 4). |
| WS2812 | Written, tested on the whole chip (#361): `test/asm/ws2812.py`, `test_programs.test_ws2812_loaded_over_host_spi` | Nothing beyond one output pin; a 64 us reset gap, and the host must keep the FIFO fed (section 4). |
| 1-Wire master | Written, tested on the whole chip (#362): `test/asm/onewire.py`, `test_programs.test_onewire_loaded_over_host_spi` | Open drain on a `uio` pin and the tick divider (1 us per tick); the host checks the CRC8. Standard speed only. |
| NEC infrared TX and RX | Written, tested on the whole chip (#364): `test/asm/nec.py`, `test_programs.test_nec_loaded_over_host_spi` and `test_nec_at_the_real_rate` | The tick divider on each sequencer; the receiver's input on a `uio` pin. No repeat codes sent; the host checks the address pair (section 4). |
| VGA 640x480 | Written, tested on the whole chip (#363): four programs, `test/asm/vga.py`, `test_programs.test_vga_short_frame_loaded_over_host_spi` and `test_vga_full_frame_loaded_over_host_spi` (`VGA_FULL=1`) | All four sequencers, handing off through IRQ flags; 2 clocks per pixel (57.14 Hz frame), 2 bits per colour channel. |
| PS/2 | Not written, not analysed in the specs | Named only in `PLAN.md`'s list of cut programs. Two open-drain lines with a device-driven clock fit `WAIT` on the clock pin plus `IN`/`OUT`; parity as for SWD. |
| CAN | Not written | Needs an external transceiver and stuffing after five equal bits of either value with the stuffed bit counted in the next run, which the v1 stuffer does not do (`spec/mac.md`, "What this file does not specify"). |
| 10BASE-T | Dropped | Needs Manchester coding, which the v1 coder does not have (`MAC-CLM-006` Note), and an external analogue front end. `PLAN.md`'s Focus removed it from the goal. |

The limits a new protocol will meet: 32 words per sequencer (escapes: split across sequencers
with IRQ handoff, or park-and-reload); 5-bit immediates; `JMP pin` reaches only the eight `uio`
pins; 8 IRQ flags; one stuffer, one coder and one detector, shared by all sequencers; the host
link's bandwidth, about 150 k 32-bit words per second across all sequencers at 6 MHz (`fif.md`,
"Observations"), which is why anything with a deadline under about 10 us must run on chip.

There is no FPGA demonstration. `PLAN.md`'s submission package planned a video of a Nexys Video
board running a protocol written after the spec freeze, but no bitstream for that board is
built in this repository (`agents/README.md`, gap 5) and no video is submitted. The evidence
for this question is simulation, formal proof and gate-level simulation only.

## 6. Verification

### Method: the spec is the source of truth

Every behaviour is a permanent, numbered requirement (`<BLOCK>-<AREA>-<NNN>`) with a Statement
in terms of the block's ports and exactly one check, an emet block or a prose Acceptance line
(`spec/README.md`, "Conventions"). Code, properties, tests and PRs cite the IDs (`CLAUDE.md`). A
designer and a verifier work from the same requirement in separate runs, fenced from each other's
files, so a mismatch points at an ambiguous spec and is fixed there (section 7).

Counts, taken on 2027-01-02 from `main` at fc3f7e8:

| What | Count | How counted |
|------|-------|-------------|
| Requirements | 231 IDs, 1 withdrawn: `TOP` 27, `SEQ` 77, `HST` 31, `PMM` 12, `FIF` 24, `MAC` 51, `UTX` 9 | `### <ID>` headings in `spec/*.md` |
| Live requirements cited by at least one check | 229 of 230 | IDs found in `test/` and `formal/` `.py`, `.v` and `.sby` files, `_` read as `-`, after removing comments (`#`, `//`, `/* */`); a mention in a comment is not a citation, one in a docstring or string is |
| Not cited | `PMM-PAR-005` | the difference of the two lists. `PMM-PAR-005` is a rule on programs, checked by inspection as its Acceptance asks; it is named only in comments (`test/asm/__init__.py`, `test/test_top.py`, #377). The `SEQ-MAC-*` checks in RTL simulation and formal switch on where `src/golem.v` has the MAC ports (`test/mac_ports.py`), which it has since #299, so they run on this build |
| SymbiYosys jobs | 6: `seq`, `seq_ref`, `hst`, `fif`, `top`, `uart_tx` | `formal/*.sby`, all run by `make formal`. None is for `golem_mac`, whose checks are prose Acceptance lines (`spec/mac.md`) |
| Formal assertions / covers | 183 / 150 (`seq` 95/67, `seq_ref` 35/19, `fif` 21/27, `hst` 19/29, `uart_tx` 7/4, `top` 6/4) | non-comment lines with `assert (` / `cover (` in `formal/*_props.v`; a line inside a loop over the sequencers counts once. The `seq` and `seq_ref` counts include lines under `GOLEM_SEQ_MAC`, which are on in this build |
| cocotb tests | 182 in 14 modules; on RTL 1 is skipped unless asked for (the full VGA frame, `VGA_FULL=1`), and at gate level also the NEC test at the real rate | `@cocotb.test` decorator lines in `test/*.py` (a mention in a docstring is not counted) |
| pytest tests | 113 reference model, 79 assembler and programs, 105 emet compiler, 6 traceability generator | `def test_` functions in `test/test_seq_model.py`, `test/asm/test_*.py`, `formal/emet/test/` and `test/test_traceability.py`, before parametrisation. No `make` target runs the last file |
| Hardcaml expect tests (designer's) | 117 | `let%expect_test` in `rtl/test/*.ml` |

A citation is not proof that a check can fail when the requirement is broken. Since #292 the
agents' rules say a test may cite a requirement only if it fails when that requirement is broken;
designer PRs #223 and #266 were partly about making such checks falsifiable. Since #368 a
generated traceability matrix, `test/traceability.md` (from `test/traceability.py`), maps each
requirement to the properties and tests that cite it. Its mutation-kill column, which `PLAN.md`
asks for, is filled for the sequencer array only (section 8); the other blocks read "not
measured". The matrix counts a mention in a comment as a citation, so its "no named property
or test" list differs from the count in the table above.

### emet, the property language

`spec/emet.md` defines six patterns (invariant, `at`, `within`, `hold`, `stable ... until`,
`onehot`/`mutex`) plus `cover`, written in fenced blocks under the requirement they check.
`formal/emet/` (standard-library Python) compiles each spec's `unit` block into one plain-Verilog
monitor with immediate assertions (no SVA: Yosys' SVA support is partial), used by both SymbiYosys
and cocotb, so a property cannot drift between formal and simulation. emet has no `assume`, which
would mean one thing to a formal engine and nothing in simulation.

Honestly, emet has one user: `spec/uart_tx.md`, the flow-proving UART transmitter (8 blocks). The
chip block specs are prose by recorded decision (`spec/README.md`, "Which files carry emet"),
mainly because emet cannot quantify over the `N` sequencers or name signals below a module's
ports. The generated UART `prove` job proves 12 of 18 assertions and times out on six, so it is
not in `make formal` (#164; `formal/emet/README.md`, section 4); the hand-written
`formal/uart_tx_props.v` proves the block unbounded in about 50 seconds.

### Formal

Every job proves its assertions unbounded and has a cover task that reaches every cover, so no
assertion holds vacuously. Five jobs prove with `abc pdr` and cover with `smtbmc` (Boolector).

`formal/seq_ref.sby` compares `golem_seq_array` with a reference model written from
`spec/seq.md` alone (`formal/seq_ref.v`). Each assertion is port equality at the edges where the
model says a requirement acts, so state with no port, such as `X` and `OSR`, is checked through
what it later drives. Plain PDR on this comparison does not finish, so ABC first merges the
model's registers with the design's (`scorr`) and then runs `pdr`. `scorr` needs a defined start,
so flip-flops with no initial value do not power up free: the proof runs twice, once with all of
them at 0 (`prove`) and once with all at 1 (`prove_ones`). A power-up state that mixes the two is
not checked. Its covers use `btor btormc`, to depth 40.

Between them, the two sequencer jobs prove most of `SEQ-*`. The header of `formal/seq.sby`
lists the clauses that job proves (among them the reset family, the stall cause of every edge
and the closed list of `PC` writers) and says that `seq_ref.sby` proves the other `SEQ-*`
requirements. Their checks of the MAC connection (`SEQ-MAC-001` to `-006` and `SEQ-IRQ-004`'s
`irq_set`, #300) switch on where `src/golem.v` has the MAC ports (`test/mac_ports.py`), which
it has since #299, so they run in `make formal`. Neither job checks structural claims about the
elaborated graph (#231). No formal job covers `golem_mac` itself (see "Simulation against
reference models").

The harnesses assume the reset anchor their spec states (`SEQ-RST-006`, `FIF-RST-003`,
`UTX-RST-002`) and, for the host link, `HST-FRM-002`'s host obligations. `seq_ref` also
assumes that the MAC inputs other than `claim_ref` (MAC flag 7, left free) sit at their bypass
values (`SEQ-MAC-001`), so it compares the sequencers with the units bypassed, and that no
instruction reads a pin at the two edges after a clear edge, where the input synchronisers hold
unconstrained values (`TOP-RST-006`; `formal/seq_ref.sby`, header).

`formal/top.sby` adds netlist checks (`formal/top_netlist.py`), such as two flip-flops on each
host-link input (`TOP-SYN-002`).

### Simulation against reference models

`test/seq_model.py` (the executable model `SEQ-EXE-006` calls for), `test/hst_model.py`,
`test/fif_model.py` and `test/mac_model.py` are written from the spec alone, and the RTL is
compared with them cycle by cycle: `test/test_seq_rtl.py` (every opcode, `JMP` condition and
stall cause, `srst` and `clear` mid-instruction, and the MAC connection), `test_pmm_par_rtl.py`,
`test_hst_rtl.py`, `test_fif_chip_rtl.py`, and `test_mac_rtl.py` (#344: `golem_mac` at its own
ports, every output compared every cycle, 57 tests) with `test_mac_crc32_rtl.py` for the
`CRC_W` = 32 build. `test/asm/bench.py` runs the programs on the model with a tick divider, and
on the sequencer and MAC models together for USB and NEC; the I2C fast-mode timing check runs
there at 12 cycles per tick (`test/asm/test_i2c.py`).

Two counterexamples against the RTL (issues #174 and #207) traced to sampling races in the test
harness, not to the RTL, and were resolved in the harness (PR #185; issue #212) rather than by
RTL changes.

### Whole-chip and gate-level tests

`test/test_programs.py` uses only the top-level ports: it plays the host at the fastest legal
`SCK` (4 clocks per level), loads each program, connects a far-end model with pull-ups on
released `uio` pins, and fails if a program drives a pad it does not own. `test/test_top.py`
checks the `TOP-*` requirements the same way and `test/test.py` checks reset values under
random inputs. `test/test_chip_mac.py` (#300: the host's `SRST` reaches the MAC units'
per-sequencer state) and `test/test_chip_usb.py` are also in this bench, and run now that the
chip has the MAC ports. These are the default bench (`test/Makefile`), run on RTL for every PR
and on the gate-level netlist (`GATES=yes`, IHP CMOS5L cell models) by the `gds` workflow on
`main`.

### CI gates

`.github/workflows/ci.yaml`, required on every non-draft PR: `rtl` (Hardcaml build, expect
tests, generated Verilog matches the OCaml), `sim` (reference-model tests, emet output up to date,
all cocotb and assembler tests) and `formal` (emet compiler tests, every SymbiYosys job).
`gds.yaml` (on `main` and nightly, not a PR gate) hardens, runs the precheck and the gate-level
tests. It takes hours on this die: in the MAC build's run 53215730759 the `gds` job took 3 hours
33 minutes and `precheck` 1 hour 4 minutes; before the MAC, in run 52604828586, the `gds` job
alone took about 4 hours, `precheck` about 5 hours 10 minutes and the whole run about 9 hours.
A `gds` job is cancelled at 6 hours. A PR also needs the reviewer's approval (section 7).

## 7. How AI was used

Almost all of the repository was written by Claude agents running in GitHub Actions. The owner
wrote `PLAN.md`, the agents' rules (`CLAUDE.md`, `agents/`) and the workflows in `.github/`,
and made the decisions the specs record as the owner's (issue #9 for the host link, #10 for the
instruction set, #11 for program memory, #12 for the FIFOs, #13 for the MAC units). On `main`,
121 of the 132 commits since 2026-12-13 (first parent, to fc3f7e8) are by `claude[bot]` (squash
merges, one per PR); the other 11 are the owner's. This write-up was also drafted by an agent
from the repository's own files. The owner, Eyal Rechef, read the write-up of PR #328, in
addition to the reviewer agent's review rounds on that PR. This update adds the MAC units and the
programs written since (USB, WS2812, 1-Wire, NEC, VGA).

### Roles and lanes

| Role | Model | Writes |
|------|-------|--------|
| spec | Opus | `spec/` and the emet compiler's generated output |
| designer | Sonnet, Opus from the third attempt | `rtl/`, `src/*.v` (generated), flow config, `docs/info.md` |
| verifier | Sonnet, Opus from the third attempt | `formal/`, `test/` |
| reviewer | Opus | review comments and the `reviewer` status only |
| orchestrator | Sonnet | issues, labels, comments |
| harness | Opus | the other agents' instructions, outside owner-marked blocks |

Models are pinned to `claude-opus-5-6` and `claude-sonnet-5-6` (`agent.yaml`, `reviewer.yaml`,
`orchestrator.yaml`, #243). A PR may change only its role's lane, chosen by branch prefix;
`reviewer.yaml` refuses any other path before review (`PLAN.md`, "No owner gates"). The designer
cannot use the Read tool on `formal/` or `test/`, and the verifier cannot on `rtl/`. That is a
guard rail, not a sandbox: shell access is unrestricted (`agents/README.md`, gap 4).

### The loop

`agents/README.md` documents it with diagrams. The **orchestrator** (every three hours)
dispatches issues in the order of `PLAN.md`'s Focus list within a daily budget
(`AGENT_RUNS_PER_DAY`, sized to half of a Max plan's weekly usage) and settles stuck and blocked
issues in `Decision:` comments. A **worker** runs on one issue, opens a PR and returns done or
blocked with a reason (a blocked run opens a draft PR, #8); each issue gets three attempts. When
`ci` finishes, `rework.yaml` sends a red PR back to its agent and a green one to the
**reviewer**, whose verdict is a required check: `request_changes` sends the PR back, `approve`
merges it. Since 2026-12-13 nothing waits for the owner (#60).

The reviewer checks lane, traceability, cycle-level spec conformance, weakened properties,
vacuity, generated files and scope (`agents/reviewer.md`). Since #168 (2026-12-24) round 1 must
report every blocker at once; later rounds block only on unfixed findings and on defects in the
new delta, and anything else becomes a follow-up issue. The owner's exception: a real RTL
behaviour bug blocks in every round, as do lane violations and weakened properties.

**Nightly evals** (`.github/evals/`): every Claude run uploads metrics (no prompt text); a scorer
outside every agent's lane gives each role a 0 to 100 health score from GitHub state and those
metrics. The reviewer is scored on convergence and on probes that plant a bug. Recurring findings
and the agents' retros feed the **harness** agent, whose small, evidence-cited changes to the
instructions meet a stricter review.

### What went well

- After the Focus list narrowed the goal to a working chip (2026-12-24, #170), the chip went from
  the sequencer core to whole-chip program tests in four days on `main`: program memory (#196)
  and host link (#187) on 2026-12-24, FIFOs (#255) on 2026-12-25, MAC RTL (#284) and the assembler
  (#283) on 2026-12-26, chip wiring (#294), the three programs (#293) and their whole-chip tests
  (#295) on 2026-12-27.
- The MAC units were wired on 2026-12-31 (#299, merged 07:16 UTC); the USB, WS2812, 1-Wire, NEC
  and VGA programs, with their far-end models and whole-chip tests, merged the same day between
  18:22 and 23:09 UTC in five PRs, each changing only `test/`.
- Separate designer and verifier runs against one spec surfaced spec ambiguities as spec PRs; 38
  of the first-parent commits on `main` are spec changes or spec clarification batches (subject
  starting `spec:` or `Spec clarifications`).
- Independent checks drove RTL fixes, for example `miso` held at 0 when `CSn` falls after a read
  (#262, `HST-RDL-002`).
- The machinery became more robust through recorded failures: one reviewer signal per commit,
  a capped attempt counter, an explicit blocked outcome, staged landing for changes that need both
  RTL and test halves (#304).

### What failed

- **The early loop stalled.** `main` has no commits between 2026-09-20 and 2026-12-13. PRs opened
  by 2026-09-20 (numbered below #31, which merged that day), such as #18 (emet v0), #21 (the UART
  spec in emet) and #30 (the emet compiler), merged only from 2026-12-13, after #60 removed the
  owner gates. `PLAN.md`'s milestone table records that the
  dates passed with only the UART transmitter built.
- **Review did not converge.** Up to 2026-12-24 a block took five to seven review rounds. Of 58
  late-round blockers, 26 were in text an earlier round had already read, 9 depended on work that
  merged later, and 8 were PR-body hygiene (`agents/reviewer.md`). The fix is #168's rule set; its
  effect is measured nightly but not reported here.
- **Workflow plumbing cost weeks.** PR #5 died because a required check that no PR event reported
  left it unmergeable; agent pushes under the default token started no CI run; a PR holding both
  the designer's and the verifier's half never lands (#300). Each is recorded in
  `agents/README.md` ("Known gaps") or `CLAUDE.md`.
- **False alarms from the test harness.** #174 and #207 looked like RTL bugs and were harness
  sampling races; each cost several runs to resolve.
- **The flagship verification idea is under-used.** emet carries one block, its proof job does not
  close (#164), and the chip blocks are checked with prose Acceptance lines, Python models, cocotb
  and hand-written SymbiYosys monitors.
- **The MAC build did not fit the `gds` job at first.** Three runs failed before one passed
  (section 8): one hit the 6-hour limit in detailed routing, one missed hold at the fast corner,
  and one passed GDS and gate level but its precheck hit the 6-hour limit.
- **Owner-only documents drift.** Agents cannot edit `README.md`, and its Status section
  described the September gate build until this write-up's PR (#328) rewrote it, and then
  described the MAC units as not wired until this update.

## 8. Status and limitations

This build, as of 2027-01-02 (`main` at fc3f7e8):

- **MAC units wired.** `golem_mac` (tick divider, deadline timer, CRC, stuffer, NRZI coder,
  SOP/EOP detector) is instantiated by `tt_um_rechefe_golem` since #299 and drives the
  sequencers' `tick_en`, `mac_flags`, `mac_crc`, chain, trap and `irq_set` (`rtl/src/top.ml`).
  The chip's CRC is 16 bits (`CRC_W` = 16); `golem_mac_crc32` is emitted for tests only (#346).
  The checks that switch on with the MAC ports (`test/mac_ports.py`, #300) now run.
- **Tick divider off by default.** Out of reset every clock is a tick (`MAC-RST-001`). UART,
  SPI, I2C, SWD, JTAG, WS2812 and VGA are tested that way: the UART program is 8 cycles per bit
  (6 Mbit/s at 48 MHz) and the SPI master 6 cycles per bit (8 MHz SCK). 1-Wire, NEC and USB set
  the divider. The whole-chip tests of UART, SPI and I2C check protocol behaviour (framing, bit
  order, handshakes, stretching, NAK), not real-world bus timing, and set no divider; I2C
  fast-mode timing is checked only on the reference model at 12 cycles per tick.
- **Not written on `main`:** PS/2 and CAN programs (section 5); the host side of USB
  (enumeration, IN transactions); a host SDK (the cocotb `Chip` class in
  `test/test_programs.py` is the only host implementation).
- **Mutation kill measured on one block.** An `mcy` run on `golem_seq_array` (#379, merged
  2027-01-02) made 49 mutants: 31 killed by `test/test_seq_rtl.py`, 13 by the `seq_ref` proof
  and 5 proven equivalent, so 44 of 44 non-equivalent mutants were killed. The sample is small:
  #379 puts the one-sided 95% lower bound near 93%, under the 95% in `PLAN.md`'s Definition of
  done item 3. The score is one block-level figure recorded against every live `SEQ-*` ID, the
  run is not part of `make ci`, and the other blocks are not measured (issue #51). No `make`
  target or CI job checks that the matrix is current; it was current at fc3f7e8 (`python3
  test/traceability.py --check`).
- **Checked by inspection only:** `PMM-PAR-005` (a rule on programs), named in comments.
- **No read-back** of `PC`, instruction memory or write-only registers (the MAC configuration
  region included), and no FIFO flush.
- **Clock:** 48 MHz (`src/config.json`, `TOP-CLK-002`).

**The MAC build.** At 48 MHz (20.833 ns) on the 8x4 die, gds run 53215730759 on 72e1145
(2027-01-01/02) hardened the chip with the MAC units. Its `src/`, `rtl/` and `info.yaml` are the
same as `main`'s at fc3f7e8. The `gds` job passed in 3 hours 33 minutes. The flow reported no
setup violations and no hold violations at any of the three corners, slow (1.08 V, 125 °C),
typical (1.20 V, 25 °C) and fast (1.32 V, -40 °C), and max-slew warnings at the slow corner
only. Global placement starts at 55.0% utilisation, against 46.4% before the MAC. `gl_test`
passed (the whole-chip bench on the netlist, with the two tests named in section 1 skipped), and
`precheck` passed in 1 hour 4 minutes. This write-up does not give slack figures for the MAC
build.

Three changes to `src/config.json` made it pass, each job inside 6 hours: #354 runs OpenROAD on
the runner's 4 threads (it had routed on one) and drops the clock nets' non-default routing
rule; #366 derates global-routing capacity less (10% instead of 30%, after about 1200
overflows) and widens the post-global-routing hold margin from 0.05 to 0.1 ns; and #376 makes
Magic, not KLayout, write the submitted GDS, because KLayout's GDS made every via a cell
instance and the precheck's single-threaded DRC connectivity extraction then ran for over 6
hours. The earlier MAC attempts: run 52926314909 hit the 6-hour limit in detailed routing, run
53011278387 failed hold at the fast corner (with setup warnings at the slow corner and max-cap
warnings at all three, which #366's routing change addressed), and run 53109096296 passed GDS
and gate level but its precheck hit the 6-hour limit.

**Before the MAC (history).** Pre-MAC, gds run 52784721474 (2026-12-30/31) met setup at all
three corners with #330's configuration (wire RC values and a repair step after global
routing, in `src/config.json` only; on `main` as 9d5dddf). Its pre-MAC signoff setup slacks,
read from that run's STA summary on #329, were +0.58 ns slow, +8.04 ns typical and +12.40 ns
fast, and hold was met at all three (worst +0.08 ns, fast); the final layout was at 51.7%
utilisation with 45,849 standard cells, with 13 max-slew violations at the slow corner as
warnings. Before #330, run 52604828586 met setup at typical and fast and missed it at the
slow corner: `spec/top.md` (`TOP-CLK-002`, from that run's STA reports) gives a worst setup
slack of -8.07 ns there, against +2.91 ns at typical and +9.03 ns at fast, and the discussion
on #329 traces the failing paths: reg-to-reg, from the sequencer PCs through the
program-memory read mux. Earlier, a 40 MHz experiment (run 52368009639) also missed setup at
the slow corner, and on the 6x4 die the chip missed setup at typical and slow and the job
failed (run 52267922940). The competition requires 8x4; this failure is why the change was
made then (#307).

## 9. Repository map

| Path | Contents |
|------|----------|
| `PLAN.md` | Decisions, Focus list, definition of done, budget, submission package |
| `spec/README.md` | Spec conventions: requirement shape, timing terms, reset, which check each requirement gets |
| `spec/top.md`, `seq.md`, `hst.md`, `pmm.md`, `fif.md`, `mac.md` | Block specs (MAS v1); `seq.md` is the ISA reference |
| `spec/uart_tx.md`, `spec/emet.md` | The flow-proving UART transmitter; the emet language |
| `rtl/src/*.ml`, `rtl/bin/`, `rtl/test/` | Hardcaml source (`top.ml` shows what is wired), generator, expect tests |
| `src/golem.v`, `src/config.json`, `info.yaml` | Generated Verilog (never hand-edited); flow config and metadata |
| `docs/info.md` | Datasheet page: pins and a first test |
| `test/asm/` | Assembler, UART/SPI/I2C/SWD/JTAG/USB/WS2812/1-Wire/NEC/VGA programs with far-end models, model bench and tests |
| `test/test_programs.py`, `test_chip_usb.py`, `test_chip_mac.py`, `test_top.py`, `test.py` | Whole-chip tests (RTL and gate level) |
| `test/test_*_rtl.py`, `test/Makefile.*`, `test/tb_*.v` | Block-level cocotb tests |
| `test/seq_model.py`, `hst_model.py`, `fif_model.py`, `mac_model.py` | Python reference models |
| `test/traceability.md`, `test/traceability.py` | Generated traceability matrix and its generator |
| `formal/*.sby`, `formal/*_props.v`, `formal/top_netlist.py` | SymbiYosys jobs and monitors |
| `formal/emet/` | emet compiler, its tests and its generated monitors |
| `CLAUDE.md`, `agents/` | Agent rules, role files, and `agents/README.md` on the dispatch machinery |
| `.github/workflows/` | `ci`, `gds`, `agent`, `reviewer`, `rework`, `orchestrator`, `evals`, `docs`, `setup`, `fpga` |
| `.github/evals/` | Nightly scorecard: metrics extraction, scoring, budgets, probes |
| `Makefile` | `make ci` runs every check CI runs |
