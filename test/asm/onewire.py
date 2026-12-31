"""1-Wire (Dallas/Maxim) bus master at standard speed, and a DS18B20-like slave for the far end.

DQ is `uio[0]`, open drain (OD = 1), turned round with `pindirs` (1 = drive low). One tick is 1 us:
48 cycles of the 48 MHz clock, from the sequencer's tick divider (MAC-CLK-001, `MAC_CONFIG`).

One TX word per operation, one RX word back for each, in order:
  `RESET`           reset pulse and presence detect. RX: the line 70 us after the release, in bit
                    31: 0 = a slave answered (`present`).
  `byte_word(b)`    eight slots, LSB first. A 0 bit is a write-0 slot; a 1 bit is a write-1 slot,
                    which is also the read slot (`byte_word()` reads). RX: the eight levels of the
                    line 13 us into each slot, in bits 31..24 (`byte_of`).

A slot is 68 us: low for 6 us (a 1) or 63 us (a 0). The reset pulse is 482 us low and then more
than 480 us released. The line stays released while the program waits for the host (FIF-BLK-001).

Loaded with `Program.load_bursts` (HST-PGM-002).
"""

from .assembler import assemble

DQ_PIN = 0
OPEN_DRAIN = (DQ_PIN,)
CYCLES_PER_US = 48

# `(address, bytes)` of MAC-MAP-001: MSEL = 0, TDIV_FRAC = 0, TDIV_INT = 48 (low byte first).
MAC_CONFIG = (0x50, (0, 0, CYCLES_PER_US, 0))

MASTER = assemble("""
.program onewire_master
    set pins, 1             ; OD keeps DQ's value 0 all the same            SEQ-PIN-007
next:
    pull block              ;                                               SEQ-FIO-003
    out x, 1                ; bit 0: reset                                  SEQ-OUT-001
    mov osr, ~osr           ; pindirs 1 is low, so a 1 bit must become 0    SEQ-MOV-004
    jmp x--, reset          ;                                               SEQ-JMP-003
    set x, 7
slot:
    set pindirs, 1 [5]      ; DQ falls: every slot starts here              SEQ-SET-001
    out pindirs, 1 [6]      ; 6 us: released for a 1, held for a 0          SEQ-OUT-003
    in pins, 1 [31]         ; 13 us: the read sample                        SEQ-IN-001
    nop [17]
    set pindirs, 0 [3]      ; 63 us: recovery
    jmp x--, slot
done:
    push block              ;                                               SEQ-FIO-002
    jmp next
reset:
    set pindirs, 1
    set x, 14
low:
    jmp x--, low [31]       ; 15 * 32 us                                    SEQ-EXE-003
    set pindirs, 0 [31]     ; 482 us low: release
    nop [31]
    nop [5]
    in pins, 1              ; presence, 70 us after the release
    set x, 13
high:
    jmp x--, high [31]      ; 14 * 32 us more
    jmp done
""", OUT_BASE=DQ_PIN, OUT_WIDTH=1, SET_BASE=DQ_PIN, SET_WIDTH=1, IN_BASE=DQ_PIN, IN_WIDTH=1)

RESET = 1
READ_ROM = 0x33


def byte_word(data=0xFF):
    return data << 1


def read_rom_words():
    """Reset, Read ROM, and eight bytes read."""
    return [RESET, byte_word(READ_ROM)] + [byte_word()] * 8


def present(word):
    assert word in (0, 1 << 31), f"not a reset's RX word: {word:#010x}"
    return word == 0


def byte_of(word):
    return word >> 24


def crc8(data):
    """The 1-Wire CRC, x^8 + x^5 + x^4 + 1, LSB first, from 0 (Maxim AN27)."""
    crc = 0
    for byte in data:
        for k in range(8):
            mix = (crc ^ byte >> k) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
    return crc


class OneWireError(Exception):
    pass


def rom_of(rx):
    """The ROM code from the RX words of `read_rom_words`."""
    if not present(rx[0]):
        raise OneWireError("no presence pulse")
    if byte_of(rx[1]) != READ_ROM:
        raise OneWireError(f"the line read {byte_of(rx[1]):#04x} during Read ROM")
    rom = bytes(byte_of(word) for word in rx[2:])
    if crc8(rom):
        raise OneWireError(f"bad CRC in ROM code {rom.hex()}")
    return rom


# The datasheet's limits for the master, in us (DS18B20, "AC electrical characteristics").
LIMITS = {
    "reset low": (480, 960),
    "reset high": (480, None),
    "write 0 low": (60, 120),
    "write 1 low": (1, 15),
    "slot": (60, None),
    "recovery": (1, None),
}

# Family 0x28, a serial number and its CRC, as sent on the wire.
ROM = bytes([0x28, 0xFF, 0x55, 0x00, 0xA3, 0x01, 0x00, 0xD9])


class Ds18b20:
    """A slave that knows the reset pulse and Read ROM. It measures what the master drives, in
    cycles, and keeps the shortest and longest time seen for each name of `LIMITS`.

    Times are in us, at `us` cycles each; the datasheet's range is in brackets. `t_pdh` [15, 60] is
    the wait before the presence pulse and `t_pdl` [60, 240] its length. `t_sample` [15, 60] is
    when it takes a bit written to it, and `t_hold` [15, 60] how long it holds a 0 it sends, both
    from the fall that starts the slot. What it does reaches the pad no sooner than one cycle after
    the edge it answers (TOP-LAT-003). `present=False` is an empty bus."""

    def __init__(self, rom=ROM, *, us=CYCLES_PER_US, present=True, t_pdh=30, t_pdl=120,
                 t_sample=30, t_hold=30):
        self.rom = bytes(rom)
        self.us = us
        self.present = present
        self.t_pdh, self.t_pdl = t_pdh, t_pdl
        self.t_sample, self.t_hold = t_sample, t_hold
        self.now = 0
        self.low = False            # the master is driving DQ low
        self.line = 1
        self.line_rose = None       # cycle
        self.fall = None            # cycle of the master's last fall
        self.released = None        # end of a reset pulse whose "reset high" is not yet measured
        self.after_slot = False     # the last pulse was a slot
        self.pull = (0, 0)          # the cycles [from, until) in which the slave holds DQ low
        self.sample_at = None
        self.bits = []
        self.sending = []
        self.state = "idle"         # idle, command, send
        self.resets = self.slots = 0
        self.commands = []
        self.seen = {}              # name -> (shortest, longest) in us

    def cycle(self, driven):
        assert driven[DQ_PIN] != 1, f"cycle {self.now}: the master drove an open-drain line high"
        low = driven[DQ_PIN] == 0
        pulling = self.pull[0] <= self.now < self.pull[1]
        line = int(not low and not pulling)
        if low and not self.low:
            self._fall()
        elif self.low and not low:
            self._rise()
        self.low = low
        if line and not self.line:
            self.line_rose = self.now
        self.line = line
        if self.sample_at == self.now:
            self.sample_at = None
            self._bit(line)
        self.now += 1
        return {DQ_PIN: 0} if pulling else {}

    def _time(self, name, since):
        value = (self.now - since) / self.us
        low, high = self.seen.get(name, (value, value))
        self.seen[name] = min(low, value), max(high, value)

    def _fall(self):
        assert self.line, f"cycle {self.now}: the master pulled DQ low while the slave held it"
        if self.line_rose is not None:
            self._time("recovery", self.line_rose)
        if self.released is not None:
            self._time("reset high", self.released)
            self.released = None
        if self.after_slot:
            self._time("slot", self.fall)
        self.fall = self.now
        if self.state == "command":
            self.sample_at = self.now + self.t_sample * self.us
        elif self.state == "send":
            if not self.sending.pop(0):
                self.pull = self.now + 1, self.now + self.t_hold * self.us
            if not self.sending:
                self.state = "idle"

    def _rise(self):
        width = (self.now - self.fall) / self.us
        if width >= LIMITS["reset low"][0]:
            self._time("reset low", self.fall)
            self.resets += 1
            self.released, self.after_slot = self.now, False
            self.bits, self.sample_at = [], None
            self.state = "command" if self.present else "idle"
            if self.present:
                start = self.now + self.t_pdh * self.us
                self.pull = start, start + self.t_pdl * self.us
        else:
            assert width <= 120, f"cycle {self.now}: DQ low for {width} us is no slot and no reset"
            self._time("write 1 low" if width <= 15 else "write 0 low", self.fall)
            self.slots += 1
            self.after_slot = True

    def _bit(self, bit):
        self.bits.append(bit)
        if len(self.bits) == 8:
            command = sum(b << k for k, b in enumerate(self.bits))
            self.commands.append(command)
            self.bits = []
            self.state = "idle"
            if command == READ_ROM:
                self.state = "send"
                self.sending = [byte >> k & 1 for byte in self.rom for k in range(8)]

    def check_timing(self):
        """Every time seen is within the datasheet's limits."""
        for name, (shortest, longest) in self.seen.items():
            low, high = LIMITS[name]
            assert shortest >= low, f"{name}: {shortest} us, under {low}"
            assert high is None or longest <= high, f"{name}: {longest} us, over {high}"
