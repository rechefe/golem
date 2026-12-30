"""SWD host (debugger side, Arm ADIv5): a read and a write program, and a target for the far end.

SWDIO is `uio[0]`, turned round with `pindirs`; SWCLK is `uo_out[5]`, the side-set. Load `READ`
and `WRITE` into two sequencers: they share both pins, so the host runs one transfer at a time
and starts the next after the last RX word of this one. A bit is 4 ticks low and 4 high. SWDIO
changes as SWCLK falls, and a bit from the target is read 3 cycles before the rise that ends
its clock, so the target has `8 * tick - 3` cycles from one rise to put the next bit out.

The sequencer has no XOR, so the host computes both parity bits (`request`, `write_words`) and
checks the one read (`read_data`). Every transfer ends with 8 idle clocks. A reply other than OK
has no data phase. Line reset and the JTAG-to-SWD sequence are not here.

`READ`   TX: `read_words`. RX: ACK; then, on OK, the data and a word with the parity in bit 31;
         otherwise one zero word.
`WRITE`  TX: `write_words` (all three are taken whatever the ACK). RX: ACK, after the last clock.

`ack_of` reads the ACK word: 1 OK, 2 WAIT, 4 FAULT, 7 no answer.

Loaded with `Program.load_bursts` (HST-PGM-002, PMM-LD-001), one instruction memory each
(PMM-MEM-001); words pass through that sequencer's own FIFOs, in order (FIF-MEM-001, FIF-MEM-002),
and a `pull block` waits for the host's word (FIF-BLK-001).
"""

from .assembler import assemble

SWDIO_PIN, SWCLK_PIN = 0, 11
OK, WAIT, FAULT, NO_ANSWER = 1, 2, 4, 7
IDLE_CLOCKS = 8

_PINS = dict(OUT_BASE=SWDIO_PIN, OUT_WIDTH=1, SET_BASE=SWDIO_PIN, SET_WIDTH=1,
             IN_BASE=SWDIO_PIN, IN_WIDTH=1, SIDE_BASE=SWCLK_PIN)

# The request and the ACK, shared by both programs. ISR shifts right, so ACK[0] ends in bit 29;
# `::` turns OK (ACK[2:0] = 001) into Y = 4.
_HEADER = """
.side_set 1                             ; SWCLK                             SEQ-ENC-003
    set pindirs, 1      side 0          ; the host owns SWDIO between transfers  SEQ-SET-001
next:
    pull block          side 0          ; the request byte                  SEQ-FIO-003
    set x, 7            side 0
req:
    out pins, 1         side 0  [3]     ; LSB first, as SWCLK falls         SEQ-OUT-001
    jmp x--, req        side 1  [3]     ; the target reads on this rise     SEQ-JMP-003
    set pindirs, 0      side 0  [3]     ; turnaround                        SEQ-PIN-004
    set x, 2            side 1  [3]     ;   its rise: the target drives ACK[0]
ack:
    nop                 side 0  [3]
    in pins, 1          side 1  [2]     ;                                   SEQ-IN-001, SEQ-IN-003
    jmp x--, ack        side 1
    mov y, ::isr        side 0          ;                                   SEQ-MOV-004
"""

READ = assemble(".program swd_read" + _HEADER + """
    push block          side 0          ; RX: ACK                           SEQ-FIO-002
    set x, 4            side 0
    jmp x!=y, trn       side 0          ; no data phase                     SEQ-JMP-002
    set x, 31           side 0
rd:
    nop                 side 0  [3]
    in pins, 1          side 1  [2]
    jmp x--, rd         side 1
    push block          side 0  [3]     ; RX: the data; SWCLK waits for room
    in pins, 1          side 1  [3]     ; parity, into bit 31
trn:
    nop                 side 0  [3]     ; turnaround: the target has released
    nop                 side 1  [3]
    set pindirs, 1      side 0          ; the host drives again
    mov osr, null       side 0          ;                                   SEQ-MOV-002
    set x, 7            side 0
idle:
    out pins, 1         side 0  [3]
    jmp x--, idle       side 1  [3]
    push block          side 0          ; RX: the parity, or 0; the transfer is over
    jmp next            side 0
""", **_PINS)

WRITE = assemble(".program swd_write" + _HEADER + """
    pull block          side 0          ; the data, taken whatever the ACK
    set x, 4            side 0
    jmp x!=y, refused   side 0          ;                                   SEQ-JMP-002
    nop                 side 1  [3]     ; turnaround
    set pindirs, 1      side 0          ; the host drives again             SEQ-SET-001
    set x, 31           side 0
data:
    out pins, 1         side 0  [3]     ; 32 bits, LSB first
    jmp x--, data       side 1  [3]
    pull block          side 0          ; the parity in bit 0, zeros above
    set x, 8            side 0          ; the parity and 8 idle clocks
tail:
    out pins, 1         side 0  [3]
    jmp x--, tail       side 1  [3]
    push block          side 0          ; RX: ACK; the transfer is over     SEQ-FIO-002
    jmp next            side 0
refused:
    nop                 side 1  [3]     ; turnaround
    pull block          side 0          ; drop the parity word
    set pindirs, 1      side 0
    mov osr, null       side 0
    set x, 7            side 0
    jmp tail            side 0
""", **_PINS)


def parity(value):
    """Even parity, as ADIv5 has it: 1 where `value` holds an odd number of ones."""
    return bin(value).count("1") & 1


def request(apndp, rnw, addr):
    """The request byte for register `addr` (0x0, 0x4, 0x8 or 0xC), bit 0 first on the wire."""
    a2, a3 = addr >> 2 & 1, addr >> 3 & 1
    return (1 | apndp << 1 | rnw << 2 | a2 << 3 | a3 << 4
            | (apndp ^ rnw ^ a2 ^ a3) << 5 | 1 << 7)  # Start, ..., Parity, Stop 0, Park 1


def write_words(apndp, addr, data):
    return [request(apndp, 0, addr), data, parity(data)]


def read_words(apndp, addr):
    return [request(apndp, 1, addr)]


class SwdError(Exception):
    pass


def ack_of(word):
    return word >> 29


def check_ack(word):
    if ack_of(word) != OK:
        raise SwdError(f"ACK {ack_of(word):03b}")


def read_data(rx):
    """The value from the three RX words of an OK read."""
    check_ack(rx[0])
    data, got = rx[1], rx[2] >> 31
    if got != parity(data):
        raise SwdError(f"read parity {got} with data {data:#010x}")
    return data


class SwdTarget:
    """A SW-DP with four DP and four AP registers, `regs[apndp, addr]`. It takes SWDIO on each
    SWCLK rise and changes its own drive `t_co` cycles after one.

    `acks` gives the reply to each well-formed request in turn (OK once it runs out); a request
    with a bad parity, Stop or Park bit gets none. `bad_parity` makes the read parity bit wrong."""

    def __init__(self, *, t_co=1, acks=(), bad_parity=False):
        self.t_co = t_co
        self.acks = list(acks)
        self.bad_parity = bad_parity
        self.regs = {}
        self.log = []           # (request byte, ACK sent or None) per transfer
        self.write_errors = []  # data of writes dropped for their parity
        self.idle = []          # idle clocks seen after each transfer
        self.shortest = {}      # shortest SWCLK "low" and "high", in cycles
        self.rises = 0
        self.now = 0
        self.swclk, self.swdio = 0, None
        self.edge = None        # cycle of the last SWCLK edge
        self.out = None         # what the target drives; None = released
        self.due = None         # (cycle, level) of its next change
        self.protocol = self._protocol()
        next(self.protocol)

    def cycle(self, driven):
        swclk, swdio = driven[SWCLK_PIN], driven[SWDIO_PIN]  # swdio: the host's drive alone
        if self.due is not None and self.now >= self.due[0]:
            self.out, self.due = self.due[1], None
        assert self.out is None or swdio is None, f"cycle {self.now}: SWDIO driven from both ends"
        if swclk != self.swclk:
            if self.edge is not None:
                name = "low" if swclk else "high"
                width = self.now - self.edge
                self.shortest[name] = min(width, self.shortest.get(name, width))
            self.edge = self.now
            if swclk:
                assert swdio == self.swdio, f"cycle {self.now}: SWDIO changed as SWCLK rose"
                self.rises += 1
                self.protocol.send(swdio)
        elif swclk:
            assert swdio == self.swdio, f"cycle {self.now}: SWDIO changed while SWCLK was high"
        self.swclk, self.swdio = swclk, swdio
        self.now += 1
        return {} if self.out is None else {SWDIO_PIN: self.out}

    def _drive(self, level):
        self.due = (self.now + self.t_co, level)

    def _released(self):
        """Waits for a rise at which the host must have SWDIO released."""
        bit = yield
        assert bit is None, f"cycle {self.now}: the host drives SWDIO out of its turn"

    def _host_bits(self, count, first=()):
        bits = list(first)
        while len(bits) < count:
            bits.append((yield))
        assert None not in bits, f"cycle {self.now}: the host left SWDIO released"
        return bits

    def _protocol(self):
        idle = None             # no idle count before the first transfer
        while True:
            bit = yield
            assert bit is not None, f"cycle {self.now}: SWDIO released between transfers"
            if not bit:
                assert idle is not None, "idle clocks before the first request"
                idle += 1
                self.idle[-1] = idle
                continue
            bits = yield from self._host_bits(8, first=[bit])
            byte = sum(b << k for k, b in enumerate(bits))
            apndp, rnw, a2, a3, par, stop, park = bits[1:]
            key = apndp, a2 << 2 | a3 << 3
            ack = None
            if par == apndp ^ rnw ^ a2 ^ a3 and not stop and park:
                ack = self.acks.pop(0) if self.acks else OK
            self.log.append((byte, ack))
            yield from self._released()     # turnaround
            for k in range(3):
                if ack is not None:
                    self._drive(ack >> k & 1)
                yield from self._released()
            if ack == OK and rnw:
                value = self.regs.get(key, 0)
                out = [value >> k & 1 for k in range(32)]
                # The target counts ones itself: a shared `parity` would hide a wrong convention.
                for level in out + [sum(out) & 1 ^ self.bad_parity]:
                    self._drive(level)
                    yield from self._released()
                self._drive(None)
                yield from self._released()  # turnaround
            else:
                self._drive(None)
                yield from self._released()  # turnaround
                if ack == OK:
                    data = yield from self._host_bits(33)
                    value = sum(b << k for k, b in enumerate(data[:32]))
                    if data[32] == sum(data[:32]) & 1:
                        self.regs[key] = value
                    else:
                        self.write_errors.append(value)
            idle = 0
            self.idle.append(0)
