"""I2C single master with clock stretching, 7-bit addressing, and a slave for the far end.

SDA is `uio[0]`, SCL `uio[1]`, both open drain and worked through `pindirs` (1 = drive low).

One TX word per byte on the bus (`tx_word`), the address byte included:
  bit 31      send a START (a repeated START inside a transaction) before the byte
  bits 30..23 the byte to put on SDA; 0xFF to read
  bit 22      the ACK bit to put on SDA: 1 to listen to the slave, 0 to ACK a byte read
  bit 21      send a STOP after the byte
A word without START that meets an idle bus is dropped. One RX word comes back per byte:
bits 8..1 the byte seen on SDA, bit 0 the ACK bit (1 = NAK).

A NAK on a byte without STOP sends STOP at once and sets IRQ flag 1. The words the host had
queued behind that byte are then dropped, up to the next one that carries START.

With a tick of 12 cycles at 48 MHz this meets fast-mode (400 kHz) minimum timings.
"""

from .assembler import assemble

SDA_PIN, SCL_PIN, NAK_IRQ = 0, 1, 1

MASTER = assemble("""
.program i2c_master
.side_set 1 pindirs                     ; SCL                               SEQ-ENC-003
.define SDA 0
.define SCL 1
idle:                                   ; both lines released
    pull block          side 0          ;                                   SEQ-FIO-003
    mov osr, ~osr       side 0          ; a 1 on the wire is a released pin SEQ-MOV-004
    out x, 1            side 0          ; x = 0 with START                  SEQ-OUT-003
    jmp x--, idle       side 0          ; left over from an aborted one     SEQ-JMP-003
start:
    set pindirs, 1      side 0  [3]     ; SDA falls while SCL is high       SEQ-SET-001
byte:
    set x, 8            side 1          ; 8 data bits and the ACK bit
bit:
    nop                 side 1          ; SCL falls before SDA moves
    out pindirs, 1      side 1  [4]     ; SCL low for 6 ticks               SEQ-EXE-003
    wait 1, pin SCL     side 0  [1]     ; release SCL at the first tick, then wait out a
    in pins, 1          side 0          ;   stretch                         SEQ-ENC-005
    jmp x--, bit        side 0          ;                                   SEQ-JMP-003
    jmp pin SDA, nak                    ; the ACK bit, SCL still high       SEQ-JMP-004
    push block          side 1          ;                                   SEQ-FIO-002
    out y, 1            side 1          ; the STOP flag
    jmp !y, stop        side 1          ;                                   SEQ-JMP-002
    pull block          side 1          ; SCL held low until the host has the next byte
    mov osr, ~osr       side 1
    out x, 1            side 1
    jmp x--, byte       side 1          ; no START: on with the next byte
    set pindirs, 0      side 1  [5]
    wait 1, pin SCL     side 0  [3]     ;                                   SEQ-WAI-001
    jmp start           side 0
nak:
    push block          side 1
    out y, 1            side 1
    jmp !y, stop        side 1          ; the master's own NAK of its last byte read
    irq set 1           side 1          ; the slave refused a byte          SEQ-IRQ-002
stop:
    set pindirs, 1      side 1  [5]
    wait 1, pin SCL     side 0  [3]
    set pindirs, 0      side 0  [5]     ; SDA rises while SCL is high
    jmp idle            side 0
""", OUT_BASE=SDA_PIN, OUT_WIDTH=1, SET_BASE=SDA_PIN, SET_WIDTH=1, SIDE_BASE=SCL_PIN,
    IN_BASE=SDA_PIN, IN_WIDTH=1, OSR_DIR=1, ISR_DIR=1)

OPEN_DRAIN = (SDA_PIN, SCL_PIN)


def tx_word(data=0xFF, *, start=False, ack=1, stop=False):
    return int(start) << 31 | data << 23 | ack << 22 | int(stop) << 21


# UM10204 fast-mode minimums, in cycles of a 48 MHz clock.
FAST_MODE_MIN = {"tLOW": 63, "tHIGH": 29, "tHD;STA": 29, "tSU;STA": 29, "tSU;STO": 29, "tBUF": 63}


class I2cSlave:
    """A slave at `address`. Reads return `read_data` in order; a write is ACKed up to
    `accept` data bytes. `stretch()` is called at each SCL fall and gives the number of cycles
    the slave then holds SCL low. What it does on SDA and SCL reaches the pads one cycle after
    the cycle in which it sees the edge (TOP-LAT-003)."""

    def __init__(self, address, *, read_data=(), accept=None, stretch=lambda: 0):
        self.address = address
        self.read_data = list(read_data)
        self.accept = accept
        self.stretch = stretch
        self.written = []       # data bytes ACKed
        self.events = []        # "S", "P", and (byte, ack bit) for each nine SCL rises
        self.minimum = {}       # shortest time seen for each FAST_MODE_MIN name
        self.stretched = 0      # cycles during which only the slave held SCL low
        self.now = 0
        self.sda = self.scl = 1
        self.sda_out = 1
        self.pulls = {}         # reaches the pads in the next cycle
        self.hold = 0
        self.scl_changed = 0
        self.started = None     # cycle of a START whose SCL fall is still due
        self.stopped = None
        self.bits = []
        self.phase = "idle"     # idle, address, write, read, ignore

    def cycle(self, driven):
        for pin in (SDA_PIN, SCL_PIN):
            assert driven[pin] != 1, "the master drove an open-drain line high"
        sda = int(driven[SDA_PIN] is None and self.sda_out)
        scl = int(driven[SCL_PIN] is None and not self.hold)
        self.stretched += int(driven[SCL_PIN] is None and self.hold > 0)
        if self.scl != scl:
            assert self.sda == sda, f"cycle {self.now}: SDA and SCL changed together"
            (self._scl_rise if scl else self._scl_fall)()
            self.scl_changed = self.now
        elif self.sda != sda and scl:
            (self._stop if sda else self._start)()
        self.sda, self.scl = sda, scl
        if self.hold:
            self.hold -= 1
        self.now += 1
        pulls = {}
        if not self.sda_out:
            pulls[SDA_PIN] = 0
        if self.hold:
            pulls[SCL_PIN] = 0
        pulls, self.pulls = self.pulls, pulls
        return pulls

    def _time(self, name, since):
        value = self.now - since
        self.minimum[name] = min(value, self.minimum.get(name, value))

    def _start(self):
        if self.phase == "idle":
            if self.stopped is not None:
                self._time("tBUF", self.stopped)
        else:
            assert len(self.bits) == 1, "repeated START inside a byte"
            self._time("tSU;STA", self.scl_changed)
        self.events.append("S")
        self.phase, self.bits, self.started = "address", [], self.now

    def _stop(self):
        assert self.phase != "idle" and len(self.bits) == 1, "STOP inside a byte"
        self._time("tSU;STO", self.scl_changed)
        self.events.append("P")
        self.phase, self.bits, self.stopped = "idle", [], self.now

    def _scl_rise(self):
        assert self.phase != "idle", "SCL clocked without a START"
        self._time("tLOW", self.scl_changed)
        self.bits.append(self.sda)

    def _scl_fall(self):
        if self.started is not None:
            self._time("tHD;STA", self.started)
            self.started = None
        else:
            self._time("tHIGH", self.scl_changed)
        if len(self.bits) == 9:
            self._byte_done()
        self.sda_out = 1
        if len(self.bits) == 8:
            self.sda_out = int(not self._acks())
        elif self.phase == "read":
            self.sda_out = (self.out >> (7 - len(self.bits))) & 1
        self.hold = self.stretch()

    def _value(self):
        return int("".join(map(str, self.bits[:8])), 2)

    def _acks(self):
        if self.phase == "address":
            return self._value() >> 1 == self.address
        if self.phase == "write":
            return self.accept is None or len(self.written) < self.accept
        return False            # reading, the ACK bit is the master's

    def _byte_done(self):
        value, ack = self._value(), self.bits[8]
        self.events.append((value, ack))
        self.bits = []
        if ack:
            self.phase = "ignore"
        elif self.phase == "address":
            self.phase = "read" if value & 1 else "write"
        elif self.phase == "write":
            self.written.append(value)
        if self.phase == "read":
            self.out = self.read_data.pop(0)
