# Sample testbench for a Tiny Tapeout project

This is a sample testbench for a Tiny Tapeout project. It uses [cocotb](https://docs.cocotb.org/en/stable/) to drive the DUT and check the outputs.
See below to get started or for more information, check the [website](https://tinytapeout.com/hdl/testing/).

## Setting up

1. Edit [Makefile](Makefile) and modify `PROJECT_SOURCES` to point to your Verilog files.
2. Edit [tb.v](tb.v) and replace `tt_um_example` with your module name.

## How to run

To run the RTL simulation:

```sh
make -B
```

To run gatelevel simulation, first harden your project and copy `../runs/wokwi/results/final/verilog/gl/{your_module_name}.v` to `gate_level_netlist.v`.

Then run:

```sh
make -B GATES=yes
```

If you wish to save the waveform in VCD format instead of FST format, edit tb.v to use `$dumpfile("tb.vcd");` and then run:

```sh
make -B FST=
```

This will generate `tb.vcd` instead of `tb.fst`.

## How to view the waveform file

Using GTKWave

```sh
gtkwave tb.fst tb.gtkw
```

Using Surfer

```sh
surfer tb.fst
```

## `seq_model.py`

`seq_model.py` is a reference model of the PHY sequencer core (`SEQ-*`), not a cocotb
testbench; its own tests in `test_seq_model.py` run directly with
`python3 -m pytest test/test_seq_model.py -q`, outside `make sim`. See `seq_model.py`'s module
docstring for why.

## `asm/`

`asm/` assembles the sequencer instruction set of `spec/seq.md` (`SEQ-ENC-*`) into program words
and the host write bursts that load them; `asm/assembler.py`'s docstring gives the source syntax.
`make sim` runs its tests, in parallel when pytest-xdist (`requirements.txt`) is installed; on their
own, from `test/`: `python3 -m pytest asm -q -n auto`.

```python
from asm import assemble

program = assemble(source, OUT_BASE=8, OUT_WIDTH=1)   # words, config, labels
program.load_bursts(0)                                # [(address, bytes), ...] for sequencer 0
```

`asm/uart.py`, `asm/spi.py`, `asm/i2c.py` and `asm/swd.py` hold the UART, SPI, I2C and SWD programs,
each with its pin assignment, host word format and a far-end model. `asm/bench.py` runs them on
`seq_model.py`; the far ends see only pad levels, so they do not depend on the model.

`asm/ws2812.py` holds the WS2812 LED data program, its host word format and a model of a chain of
LEDs that checks each bit against the datasheet's tolerances; `asm/test_ws2812.py` runs it on
`seq_model.py`.

`asm/onewire.py` holds the 1-Wire bus master at standard speed, its host word format and a
DS18B20-like slave that measures what the master drives; `asm/test_onewire.py` runs it on
`seq_model.py`.

`asm/nec.py` holds the NEC infrared transmitter and receiver programs, their tick divider settings
and a far end for both written from the NEC format; `asm/test_nec.py` runs them on `seq_model.py`
and `mac_model.py` together.

`asm/usb.py` holds the USB low-speed device programs (the part with a deadline), the MAC register
settings and a host model. `asm/test_usb.py` runs them on `seq_model.py` and `mac_model.py`
together, and `test_chip_usb.py` on the whole chip over host SPI.
`test_programs.py` runs the same programs and far ends on the whole chip, loading them and moving
their data over host SPI; it is part of the default bench (`test.py`'s).

`asm/vga.py` holds the four 640x480 VGA programs and a monitor. The frames the tests rebuild from
the colour pins are saved as PNGs in `output/`. `asm/test_vga.py` draws a full frame on the model;
on the whole chip the default bench draws 8 visible lines, and the full frame (a few minutes)
runs only when asked for:

```
rm -f results.xml
VGA_FULL=1 make results.xml COCOTB_TEST_MODULES=test_programs COCOTB_TEST_FILTER=vga_full
```
