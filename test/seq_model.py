# SPDX-License-Identifier: Apache-2.0
"""Executable reference model of the PHY sequencer core (spec/seq.md, `SEQ-*`).

spec/seq.md states no `unit` block and no Proof bound: "every check is discharged by
simulation, by an executable reference model, or by reading the generated Verilog" (its own
"Status" paragraph). This is that reference model. Several Acceptance lines name it directly
("the reference model of `SEQ-EXE-006`") and PLAN.md's Design and verification method calls
for one; it is written in Python, not OCaml, because -- exactly as `formal/emet/README.md`
gives for the emet compiler -- it has no use for Hardcaml's circuit-description API and
`test/` is already Python, which is what lets `SEQ-EXE-006`'s own Acceptance ("the model and
the RTL are compared from edge 2 on") drive it from a cocotb test against the sequencer
modules in `src/*.v`. Issue #125 (designer, same `SEQ-*` IDs) landed those -- `golem_seq_core`
and `golem_seq_array` in `src/golem.v`, PR #163 -- so that comparison is writable today; it is
issue #173 (`agent:verifier`) and not this file, which checks the model against the Statement
directly.

Scope and stubs, by the Interface table's peers (spec/seq.md, "Scope" and "Interface"):

- `PMM-*` (issue #11): instruction memory. Stubbed as `programs[s]`, a plain 32-word list this
  model reads combinationally at `pc[s]` -- the one assumption spec/seq.md says it needs of
  that block. Issue #191 (`agent:verifier`) extends the stub with `PMM-LD-*`'s and
  `PMM-RST-001`'s write-edge semantics (`step`'s `pmem_*` arguments, `_apply_pmem_write`) so
  that this model can stand in for a write under a running or parked sequencer. `step`'s
  `_outputs` also returns the fetched word as `instr`, which is what lets a caller discharge
  the two clauses that name this model: `PMM-MEM-001`'s "the reference model of `SEQ-EXE-006`
  **checks** the same isolation on its own `programs[s]`" is checked against this file alone
  (`test_seq_model.py`'s `test_pmm_mem_001_*`), while `PMM-MEM-002`'s "**agrees with the RTL**
  on `pc` and `instr` at every edge" is an RTL-vs-model comparison and so belongs to a cocotb
  test -- `test_pmm_par_rtl.py`'s `_step`, which steps this model and `golem_pmm` +
  `golem_seq_array` with one stimulus and compares `instr` edge by edge. The rest of each
  Acceptance -- the generated Verilog's bit count and read-path structure -- is a design/RTL
  question this model has no part to play in (issue #211, `agent:designer`).
- `FIF-*` (issue #12): the FIFOs. Stubbed as the four signals the Interface table already
  gives this block: `tx_data`, `tx_empty`, `tx_pop`, `rx_data`, `rx_full`, `rx_push`.
- `HST-*` (issue #9): the host register map. Stubbed as direct writes to the configuration
  registers (`SeqConfig`, `PinConfig`) and as the `run`, `srst` and `irq_host_clr` inputs the
  Interface table names, whose architectural effect this file owns (`SEQ-EXE-005`,
  `SEQ-RST-007`, `SEQ-IRQ-004`) while `HST-CTL-002` owns the registers behind them. A
  configuration write that has to land at a known edge goes through `step`'s `cfg_write`.
- `MAC-*` (spec/mac.md): not modelled. Every MAC input of the Interface table is an input of
  `step` (`SEQ-EXE-006`), each defaulting to its bypass value (`SEQ-MAC-001`), and every output
  to `MAC-*` is one of its results.

Every other signal, register and piece of semantics below is this file's own and is modeled
to the Statement, cited by requirement ID in a comment at the line that encodes it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

N = 4  # Parameters and named constants: N sequencers (build parameter, v1 = 4).
WORDS = 32
PINS = 16
FLAGS = 8
MASK32 = (1 << 32) - 1

# Pin index spaces (spec/seq.md, "Pin index spaces"). Index -> (port, bit), or None = no pin.
INPUT_PIN_SPACE = [
    ("uio_in", 0), ("uio_in", 1), ("uio_in", 2), ("uio_in", 3),
    ("uio_in", 4), ("uio_in", 5), ("uio_in", 6), ("uio_in", 7),
    ("ui_in", 3), ("ui_in", 4), ("ui_in", 5), ("ui_in", 6), ("ui_in", 7),
    None, None, None,
]
OUTPUT_PIN_SPACE = [
    ("uio", 0), ("uio", 1), ("uio", 2), ("uio", 3),
    ("uio", 4), ("uio", 5), ("uio", 6), ("uio", 7),
    ("uo_out", 1), ("uo_out", 2), ("uo_out", 4), ("uo_out", 5), ("uo_out", 6), ("uo_out", 7),
    None, None,
]
assert sum(1 for p in INPUT_PIN_SPACE if p is not None) == 13
assert sum(1 for p in OUTPUT_PIN_SPACE if p is not None) == 14

SYNC_INDICES = [i for i, p in enumerate(INPUT_PIN_SPACE) if p is not None]
SYNC_POS = {i: k for k, i in enumerate(SYNC_INDICES)}  # index into IINV and SDEPTH

# SEQ-EXE-004 stall causes, one-hot.
STALL_TICK, STALL_DELAY, STALL_WAIT, STALL_FIFO = 0b0001, 0b0010, 0b0100, 0b1000


def group_pins(base: int, width: int) -> list[int]:
    """SEQ-PIN-002: group pin k, k in 0..width-1, is index (base+k) mod 16."""
    return [(base + k) % PINS for k in range(width)]


def bit_reverse32(v: int) -> int:
    r = 0
    for k in range(32):
        if (v >> k) & 1:
            r |= 1 << (31 - k)
    return r


@dataclass
class SeqConfig:
    """Configuration registers, per sequencer (spec/seq.md, "Configuration registers").
    SEQ-RST-003: every field resets to 0."""

    OUT_BASE: int = 0
    OUT_WIDTH: int = 0
    SET_BASE: int = 0
    SET_WIDTH: int = 0
    IN_BASE: int = 0
    IN_WIDTH: int = 0
    SIDE_BASE: int = 0
    SIDE_WIDTH: int = 0
    SIDE_PINDIRS: int = 0
    OSR_DIR: int = 0
    ISR_DIR: int = 0
    PULL_THRESH: int = 0  # 0 encodes 32; use pull_thresh() for the decoded value.
    PUSH_THRESH: int = 0  # 0 encodes 32; use push_thresh() for the decoded value.
    AUTOPULL: int = 0
    AUTOPUSH: int = 0

    def pull_thresh(self) -> int:
        return 32 if self.PULL_THRESH == 0 else self.PULL_THRESH

    def push_thresh(self) -> int:
        return 32 if self.PUSH_THRESH == 0 else self.PUSH_THRESH


@dataclass
class PinConfig:
    """Per-pin-of-the-protocol-pin-array configuration: not per sequencer (spec/seq.md,
    "Configuration registers"). SEQ-RST-003: every field resets to 0."""

    OD: list[int] = field(default_factory=lambda: [0] * 8)      # uio[7:0]
    OINV: list[int] = field(default_factory=lambda: [0] * 14)   # output pin space
    IINV: list[int] = field(default_factory=lambda: [0] * 13)   # input pin space (real pins)
    SDEPTH: list[int] = field(default_factory=lambda: [0] * 13)  # 0 = depth 2, 1 = depth 1


@dataclass
class SeqState:
    """Architectural state of one sequencer (SEQ-REG-001..004) plus the instruction-boundary
    bookkeeping SEQ-RST-002 requires be reset: an outstanding delay and whether the presented
    instruction has had its first tick edge yet."""

    pc: int = 0
    x: int = 0
    y: int = 0
    osr: int = 0
    osc: int = 32
    isr: int = 0
    isc: int = 0
    delay_left: int = 0
    pending_first_tick: bool = True


@dataclass
class Effects:
    """What one sequencer did at one edge, collected by `_apply` and folded into `step`'s
    per-edge outputs after cross-sequencer pin arbitration."""

    tx_pop: bool = False
    rx_push: bool = False
    rx_data: int = 0
    maccfg_we: bool = False
    maccfg_data: int = 0
    chn_out: bool = False
    chn_out_bit: int = 0
    chn_in: bool = False


class SeqBlock:
    """N sequencers sharing one pin array and one set of IRQ flags.

    `step(...)` advances the block by one clock edge and returns the signals SEQ-EXE-006's
    Acceptance compares against the RTL -- `pc`, `stall`, `tx_pop`, `rx_push`, `rx_data`,
    `pin_out`, `pin_oe`, `irq_flags`, `maccfg_we`, `chn_out`, `chn_out_bit`, `chn_in`, `pin_in`,
    `chn_in_pin` -- plus `maccfg_data`, which that Acceptance does not name, and `instr` (issue
    #191, `PMM-MEM-001`/`PMM-MEM-002`): the word `programs[s]` holds at `pc[s]` after this
    edge's own write, if any, has landed.
    """

    def __init__(self) -> None:
        self.cfg = [SeqConfig() for _ in range(N)]
        self.pin_cfg = PinConfig()
        self.state = [SeqState() for _ in range(N)]
        self.programs = [[0] * WORDS for _ in range(N)]
        self.irq_flags = [0] * FLAGS
        self.pin_value = [0] * PINS   # SEQ-PIN-012: held value, indexed by output space index.
        self.pin_dir = [0] * 8        # uio direction only (SEQ-PIN-014: nowhere else has one).
        # SEQ-PIN-010: two chain stages per of the thirteen protocol input bits.
        self.chain0 = {i: 0 for i in SYNC_INDICES}  # first stage (depth 1)
        self.chain1 = {i: 0 for i in SYNC_INDICES}  # second stage (depth 2)

    def load_program(self, s: int, words: list[int]) -> None:
        """A test's bulk load, not a modelled write edge: establishes `PMM-RST-002`'s anchor
        by initialising sequencer `s`'s memory to known values before this model's caller
        presents any trace, the option that Acceptance line gives alongside a write-edge-by-
        write-edge load (`_apply_pmem_write`, driven through `step`'s `pmem_*` arguments)."""
        assert len(words) == WORDS
        self.programs[s] = list(words)

    def _apply_pmem_write(self, pmem_waddr: int, pmem_we: int, pmem_wdata: int) -> None:
        """`spec/pmm.md`'s write port. `PMM-LD-001`: a write edge (`pmem_we` sampled 1) writes
        exactly one whole word, `pmem_waddr[7:5]`'s sequencer and `pmem_waddr[4:0]`'s word
        index, to `pmem_wdata`, and changes no other word. `PMM-LD-002`: a sequencer index at
        or above `N` reaches no memory -- the write is neither aliased nor dropped onto one that
        exists, simply not applied. `PMM-LD-003`/`PMM-RST-001`: called from both of `step`'s
        return points, so the write lands whatever `clear`, `run` or `srst` carried at this
        edge -- this block has no such ports to gate on, and `PMM-RST-001`'s Statement excepts
        exactly that word at a `clear` edge from its own hold ("about which this requirement
        says nothing and `PMM-LD-001` and `PMM-LD-003` say everything")."""
        if not pmem_we:
            return
        s, w = (pmem_waddr >> 5) & 0x7, pmem_waddr & 0x1F
        if s < N:
            self.programs[s][w] = pmem_wdata & 0xFFFF

    # -- decode ---------------------------------------------------------

    @staticmethod
    def opcode(instr: int) -> int:
        return (instr >> 13) & 0x7

    @staticmethod
    def is_jmp_pin_or_macflag(instr: int) -> bool:
        return SeqBlock.opcode(instr) == 0 and ((instr >> 5) & 0x7) in (6, 7)

    @staticmethod
    def side_set_split(instr: int, side_width: int) -> tuple[int, int]:
        """SEQ-ENC-003: instr[12:8] splits into a side-set value (top `side_width` bits) and
        a delay (the rest)."""
        field58 = (instr >> 8) & 0x1F
        if side_width == 0:
            return 0, field58
        delay_bits = 5 - side_width
        side = field58 >> delay_bits
        delay = field58 & ((1 << delay_bits) - 1)
        return side, delay

    def side_width_reserved(self, s: int) -> bool:
        """SEQ-ENC-008's last row: SIDE_WIDTH in {6, 7} is reserved."""
        return self.cfg[s].SIDE_WIDTH in (6, 7)

    def instr_field_reserved(self, s: int, instr: int) -> bool:
        """SEQ-ENC-007's table, tested on the field alone ("the test is on the field and
        never on the behaviour")."""
        if self.is_jmp_pin_or_macflag(instr):
            return False
        opcode = self.opcode(instr)
        operand = instr & 0xFF
        if opcode == 1:  # WAIT
            return ((operand >> 5) & 0x3) == 3
        if opcode == 2:  # IN
            return ((operand >> 5) & 0x7) in (4, 5, 6, 7)
        if opcode in (3, 7):  # OUT, SET (shared dst table, SEQ-OUT-003)
            return ((operand >> 5) & 0x7) in (6, 7)
        if opcode == 5:  # MOV
            dst = (operand >> 5) & 0x7
            op = (operand >> 3) & 0x3
            src = operand & 0x7
            return dst in (6, 7) or op == 3 or src == 7
        return False

    def is_reserved(self, s: int, instr: int) -> bool:
        """SEQ-ENC-007: reserved by instruction field, or -- "every presented instruction" --
        by a reserved SIDE_WIDTH (SEQ-ENC-008's last row)."""
        return self.side_width_reserved(s) or self.instr_field_reserved(s, instr)

    # -- pin reads --------------------------------------------------------

    def synchronised_value(self, idx: int) -> int:
        """SEQ-PIN-010/SEQ-PIN-011's *synchronised value*: the chain stage SDEPTH selects,
        before input invert. SDEPTH 0 = depth 2 (chain1), 1 = depth 1 (chain0)."""
        sdepth = self.pin_cfg.SDEPTH[SYNC_POS[idx]]
        return self.chain0[idx] if sdepth == 1 else self.chain1[idx]

    def read_value(self, idx: int) -> int:
        """SEQ-PIN-009: input invert, applied after the synchroniser, before every reader.
        *no pin* indices (SEQ-PIN-001) read 0."""
        if INPUT_PIN_SPACE[idx] is None:
            return 0
        v = self.synchronised_value(idx)
        return v ^ self.pin_cfg.IINV[SYNC_POS[idx]]

    def input_pin_value(self, s: int) -> int:
        """SEQ-PIN-003: the 16-bit input pin space, rotated right by IN_BASE, masked to
        IN_WIDTH, zero-extended to 32."""
        bits = [self.read_value(idx) for idx in range(PINS)]
        base, width = self.cfg[s].IN_BASE, self.cfg[s].IN_WIDTH
        rotated = sum(bits[(base + k) % PINS] << k for k in range(PINS))
        if width == 0:
            return 0
        return rotated & ((1 << width) - 1)

    def jmp_pin_bit(self, i: int) -> int:
        """SEQ-JMP-004: JMP pin's `i` is an absolute input-space index 0..7 (uio only)."""
        return self.read_value(i)

    # -- one clock edge -----------------------------------------------------

    def step(self, clear: int, run: list[int], tick_en: list[int], prot_in: dict,
              tx_data: list[int], tx_empty: list[int], rx_full: list[int],
              mac_flags: int, mac_crc: int, irq_host_clr: int, cfg_write=None,
              srst: list[int] | None = None, pmem_waddr: int = 0, pmem_we: int = 0,
              pmem_wdata: int = 0, claim_ref: list[int] | None = None,
              chn_out_pins: list[int] | None = None, stf_we: list[int] | None = None,
              chn_in_bit: list[int] | None = None, trap: list[int] | None = None,
              trap_pc: list[int] | None = None, irq_set: int = 0) -> dict:
        """Advances every sequencer and the shared pin array / IRQ flags by one clock edge.

        `srst` is the per-sequencer reset input of `SEQ-RST-007`, defaulting to all zeros --
        `HST-CTL-002` resets its register to 0, so a caller that does not drive it gets the
        un-reset behaviour. It is sampled, like every other input here, at this edge.

        `pmem_waddr`/`pmem_we`/`pmem_wdata` are `spec/pmm.md`'s write port into `self.programs`
        (stubbed elsewhere in this file as a plain list `PMM-*` owns): defaulting `pmem_we` to 0
        gets every caller that does not drive it the no-write behaviour. A write edge is sampled
        here like every other input, but its effect on `self.programs` is applied by
        `_apply_pmem_write` only after this edge's own fetch has read the old contents and after
        `clear`'s early return, so that the read above and the write below agree with
        `PMM-MEM-002`'s "at the same edge" and `PMM-LD-001`'s "contents at edge e+1": this call
        reports edge `e`'s outputs from the pre-write memory and leaves `self.programs` holding
        edge `e+1`'s contents, whatever `clear`, `run` or `srst` carried at `e` (`PMM-LD-003`,
        `PMM-RST-001`).

        `prot_in` maps an INPUT_PIN_SPACE index (one of the thirteen real ones) to the pad
        value the chain's first stage **captures at this edge**: the value the pad carried
        during the cycle ending here, which is "the pad's value during cycle `e-1`" for this
        call's edge `e` in the terms of `SEQ-IN-003` and `TOP-LAT-002`. Any index not present
        is read as whatever the chain already holds (so a test only has to name the pins it is
        driving this edge). The arithmetic that convention gives -- an instruction applied at
        edge `e` reads the pad's value during cycle `e-1-d` for the depth `d` that pin's
        `SDEPTH` selects -- is `SEQ-IN-003`'s Note exactly.

        `claim_ref`, `stf_we`, `trap`, `trap_pc` (per sequencer) and `irq_set` are the MAC
        inputs, all zeros by default. `chn_out_pins` and `chn_in_bit` default to `None`, their
        bypass values `{0, chn_out_bit}` and `chn_in_pin` (`SEQ-MAC-001`). A caller that sets
        `stf_we` must give `chn_out_pins`: the bypass value follows `chn_out_bit`, which is
        unconstrained where `chn_out` = 0 (`SEQ-MAC-002`). A trace outside `SEQ-MAC-001`'s two
        bounds is refused.

        `cfg_write`, if given, is a callable taking this block; it is invoked **after** every
        read of this edge and after the chains advance, which is how this model carries
        `SEQ-PIN-010`'s "a write to `SDEPTH` that the configuration register captures at edge
        `e` selects the new stage from cycle `e` onwards: the first reader to see the new depth
        is an instruction applied at edge `e + 1`". A host write landing at an edge at which
        `clear` = 1 is sampled is not a case `SEQ-RST-003` settles, so this model refuses it
        rather than choosing a winner.

        The returned dict mixes two edge conventions, both the physically right reading for
        the signal in question: `stall`, `tx_pop`, `rx_push`, `rx_data` and `maccfg_we`/
        `maccfg_data` are *this* edge's values (what the instruction logic decided this edge);
        `pc`, `pin_out`, `pin_oe` and `irq_flags` are the *architectural state after* this edge
        -- "value at edge e+1" in `top.md`'s terms, since they are registers this call updates
        and then reports the new contents of. `chn_out`, `chn_out_bit`, `chn_in`, `chn_in_pin`
        and `pin_in` are this edge's values too. `SEQ-EXE-006` compares them all from a single
        DUT trace, which lines both conventions up automatically; a reader
        building that comparison by hand has to align this dict's two offsets itself.

        `instr` (issue #191) joins the second group: it is `self.programs[s][pc[s]]` read
        *after* this call's own `_apply_pmem_write` has landed, which is `PMM-MEM-002`'s
        combinational read on the memory's post-edge contents and the same reading a cocotb
        comparison gets by sampling `instr_sN` alongside `pc_sN`, both after the edge
        (`test_pmm_par_rtl.py`'s `_step`, which is where that comparison is made). It is
        undefined in the sense that `self.programs` itself is wherever a word no write has
        reached (`PMM-RST-001`'s own "this file does not constrain" value) -- the RTL reads `x`
        there and this model a zero, so a comparison is defined only over the words the trace
        has written -- never in the sense of a missing entry.
        """
        assert not (clear and cfg_write is not None), (
            "a configuration write at a `clear` edge is not a case SEQ-RST-003 settles")
        srst = [0] * N if srst is None else srst
        claim_ref = [0] * N if claim_ref is None else claim_ref
        stf_we = [0] * N if stf_we is None else stf_we
        trap = [0] * N if trap is None else trap
        trap_pc = [0] * N if trap_pc is None else trap_pc
        for s in range(N):
            if trap[s] or stf_we[s]:
                assert not tick_en[s], "SEQ-MAC-001: trap and stf_we come with tick_en = 0"
            if stf_we[s]:
                assert not clear and not srst[s] and run[s], (
                    "SEQ-MAC-001: stf_we only at clear = 0, srst = 0, run = 1")
                assert chn_out_pins is not None and chn_out_pins[s] is not None, (
                    "stf_we needs chn_out_pins driven")
        # SEQ-MAC-004 / SEQ-MAC-003: read before the chains and configuration move.
        pin_in = sum(self.read_value(i) << i for i in range(PINS))
        # Bit 0 of `input_pin_value(s)`, without building the other fifteen.
        chn_in_pin = [self.read_value(c.IN_BASE % PINS) if c.IN_WIDTH else 0 for c in self.cfg]
        new_chain0 = dict(self.chain0)
        new_chain1 = dict(self.chain1)
        for i in SYNC_INDICES:
            new_chain1[i] = self.chain0[i]
            new_chain0[i] = prot_in.get(i, self.chain0[i])

        if clear:
            # SEQ-RST-001..005: every register this file owns resets; SEQ-RST-003's second
            # Note: the synchroniser chains are not reset by this file (this model takes the
            # `TOP-RST-006` wiring in which `clear` does not reach them).
            self.cfg = [SeqConfig() for _ in range(N)]
            self.pin_cfg = PinConfig()
            self.state = [SeqState() for _ in range(N)]
            self.irq_flags = [0] * FLAGS
            self.pin_value = [0] * PINS
            self.pin_dir = [0] * 8
            self.chain0, self.chain1 = new_chain0, new_chain1
            self._apply_pmem_write(pmem_waddr, pmem_we, pmem_wdata)
            # SEQ-EXE-004: stall = 0 at every edge at which clear = 1 is sampled.
            return self._outputs([0] * N, [0] * N, [Effects() for _ in range(N)], pin_in,
                                 chn_in_pin)

        stall = [0] * N
        value_writes: list[dict[int, int]] = [{} for _ in range(N)]
        dir_writes: list[dict[int, int]] = [{} for _ in range(N)]
        irq_sets: set[int] = set()
        irq_clears: set[int] = set()
        fx = [Effects() for _ in range(N)]

        for s in range(N):
            st = self.state[s]

            if srst[s]:
                # SEQ-RST-007: each maximal run of `srst[s]` = 1 opens a *value window* of
                # its own -- scoped to that run, never to the trace -- whose first edge is
                # the edge after the run's first edge: at the run's first edge itself this
                # requirement pins no value, the same one-edge latency `clear` has
                # (`SEQ-RST-001`'s first Note), and what this call reports is the state at
                # *this* edge's `e + 1` (`step`'s docstring). Resetting `self.state[s]`
                # unconditionally at every edge `srst[s]` = 1 is sampled -- the run's first
                # edge included, not only the edges after it -- is that one-edge capture
                # applied every time rather than once: on an interior edge it leaves an
                # already-reset value as it was, and on the run's first edge it is exactly
                # what makes *this* call's reported state (next edge's) the reset one.
                # `stall` = 0 and the bare `continue` before any writer are the Acceptance's
                # other, same-edge claims ("no instruction applied", `tx_pop`/`rx_push`/
                # `maccfg_we` = 0): unlike the state above they hold at every edge `srst[s]`
                # = 1 is sampled with no such shift, because such an edge is not a tick edge
                # (Definitions) whatever `run` carries (SEQ-EXE-004). `srst` writes nothing
                # else: no configuration field (SEQ-RST-003), no pin value or direction
                # (SEQ-RST-004, SEQ-PIN-012), no bit of `irq_flags` (SEQ-RST-005,
                # SEQ-IRQ-004) -- hence `continue` before any of this edge's writers, rather
                # than the `clear` branch's resets.
                self.state[s] = SeqState()
                stall[s] = 0
                continue

            if run[s] == 0:
                stall[s] = 0  # SEQ-EXE-005: retires nothing, writes nothing, while run = 0.
                continue

            if stf_we[s]:
                # SEQ-MAC-005: the stuffer's write of the OUT group, ranked as `s`'s own
                # (SEQ-PIN-006), at any SIDE_WIDTH.
                self._dest_write(s, 0, chn_out_pins[s] & 3, value_writes[s], dir_writes[s],
                                 fx[s], out_group=True)

            if trap[s]:
                # SEQ-MAC-006: a trap edge (clear = 0, srst = 0, run = 1 by here). The
                # presented instruction and its delay are dropped; nothing else moves.
                st.pc = trap_pc[s] % WORDS
                st.delay_left = 0
                st.pending_first_tick = True

            if tick_en[s] == 0:
                stall[s] = STALL_TICK  # SEQ-EXE-004.
                continue

            if st.delay_left > 0:
                st.delay_left -= 1
                stall[s] = STALL_DELAY  # SEQ-EXE-003.
                continue

            instr = self.programs[s][st.pc]
            is_pin_macflag = self.is_jmp_pin_or_macflag(instr)
            reserved = self.is_reserved(s, instr)
            first_tick_now = st.pending_first_tick
            # SEQ-JMP-005: flag 7 is this sequencer's claim_ref; mac_flags[7] is never read.
            flags = (mac_flags & 0x7F) | ((claim_ref[s] & 1) << 7)

            if first_tick_now:
                self._irq_wait_first_tick_set(s, instr, reserved, irq_sets)
            st.pending_first_tick = False

            blocked, cause = self._blocked(s, instr, reserved, is_pin_macflag,
                                            tx_empty[s], rx_full[s], flags, first_tick_now)
            if blocked:
                stall[s] = cause
                # SEQ-ENC-005: the side-set write still lands at the first tick edge even
                # when the instruction is blocked there.
                if first_tick_now:
                    self._write_side_set(s, instr, is_pin_macflag, value_writes[s], dir_writes[s])
                continue

            stall[s] = 0
            self._apply(s, instr, reserved, is_pin_macflag, tx_data[s], tx_empty[s],
                        rx_full[s], flags, mac_crc, value_writes[s], dir_writes[s],
                        irq_sets, irq_clears, fx[s],
                        None if chn_out_pins is None else chn_out_pins[s],
                        chn_in_pin[s] if chn_in_bit is None or chn_in_bit[s] is None else chn_in_bit[s])
            # SEQ-PIN-005: side-set takes precedence over the instruction's own group write
            # to the same pin at the same edge, so it is written *after* `_apply`'s own-group
            # write lands in the same per-sequencer dict, overwriting it there.
            if first_tick_now:
                self._write_side_set(s, instr, is_pin_macflag, value_writes[s], dir_writes[s])

        # SEQ-PIN-006: lowest sequencer index wins, independently for value and direction.
        # SEQ-PIN-005 (side-set over the instruction's own group) is already resolved per
        # sequencer, by the write order in the loop above.
        for pin in range(PINS):
            for s in range(N):
                if pin in value_writes[s]:
                    self.pin_value[pin] = value_writes[s][pin]
                    break
            for s in range(N):
                if pin in dir_writes[s]:
                    port = OUTPUT_PIN_SPACE[pin]
                    if port is not None and port[0] == "uio":
                        self.pin_dir[port[1]] = dir_writes[s][pin]
                    break

        # SEQ-IRQ-002: an applied IRQ drives flag i to 1 (`clear` = 0) or 0 (`clear` = 1) and
        # no other flag changes; otherwise the flag holds.
        # SEQ-IRQ-004: a set beats a simultaneous host clear, the first-tick-edge write of an
        # `irq set k wait` (SEQ-IRQ-003, folded into `irq_sets` above) included.
        # SEQ-IRQ-005: a set beats a *different sequencer's* `irq clear k` at the same edge,
        # by write value alone and never by sequencer index -- which is why `irq_sets` is
        # tested before `irq_clears` here and neither set is ordered. (This rule was an
        # interpretive choice when this file was written and is now the spec's: issue #133,
        # closed by #137.) Where a host clear falls at the same edge as both, SEQ-IRQ-004 and
        # SEQ-IRQ-005 give the same answer, 1, so one branch covers the three-way case.
        # `irq_set` is the sixth writer of SEQ-IRQ-004 and sets like a sequencer's set.
        new_flags = list(self.irq_flags)
        for k in range(FLAGS):
            if k in irq_sets or (irq_set >> k) & 1:
                new_flags[k] = 1
            elif k in irq_clears or ((irq_host_clr >> k) & 1):
                new_flags[k] = 0
        self.irq_flags = new_flags
        self.chain0, self.chain1 = new_chain0, new_chain1
        self._apply_pmem_write(pmem_waddr, pmem_we, pmem_wdata)

        # `_outputs` reads `self.pin_cfg` (`OD`/`OINV`) to compute `pin_out` from the raw
        # `pin_value` register it holds between writes (`SEQ-PIN-012`); that register's read
        # is this edge's, so it has to run against the *old* `pin_cfg`, before `cfg_write`
        # mutates it, the same edge `e` a write lands is the edge `SEQ-PIN-010`'s rule starts
        # the *new* value from -- "the first reader to see [it] is ... applied at edge e + 1",
        # one edge later than this call's own outputs.
        outputs = self._outputs(
            [self.state[s].pc for s in range(N)], stall, fx, pin_in, chn_in_pin)
        if cfg_write is not None:
            cfg_write(self)  # SEQ-PIN-010: captured at this edge, selected from here on.
        return outputs

    # -- first-tick-edge actions (side-set, IRQ wait's flag write) ----------

    def _write_side_set(self, s, instr, is_pin_macflag, value_writes_s, dir_writes_s):
        cfg = self.cfg[s]
        side_width = cfg.SIDE_WIDTH
        # SEQ-ENC-005/SEQ-ENC-006: no side-set for JMP pin/macflag, and SEQ-ENC-007: none
        # while SIDE_WIDTH is itself reserved (no reading splits 6 side-set bits out of 5).
        if is_pin_macflag or self.side_width_reserved(s) or side_width == 0:
            return
        side_val, _ = self.side_set_split(instr, side_width)
        for k, pin in enumerate(group_pins(cfg.SIDE_BASE, side_width)):
            bit = (side_val >> k) & 1
            if cfg.SIDE_PINDIRS:
                dir_writes_s[pin] = bit
            else:
                value_writes_s[pin] = bit

    def _irq_wait_first_tick_set(self, s, instr, reserved, irq_sets):
        if reserved or self.opcode(instr) != 6:
            return
        clear_bit = (instr >> 7) & 1
        wait_bit = (instr >> 6) & 1
        if clear_bit == 0 and wait_bit == 1:
            irq_sets.add((instr >> 3) & 0x7)  # SEQ-IRQ-003: written at the first tick edge.

    # -- blocking (SEQ-EXE-004's two blocking causes) ------------------------

    def _blocked(self, s, instr, reserved, is_pin_macflag, tx_empty_s, rx_full_s, mac_flags,
                 first_tick):
        if reserved:
            return False, 0  # SEQ-ENC-007: never blocks.
        cfg, st = self.cfg[s], self.state[s]
        opcode = self.opcode(instr)
        operand = instr & 0xFF

        # Each opcode below blocks for its own reason (returning early) or falls through
        # un-blocked so far; SEQ-REG-006's generic autopush check, after this if-chain, still
        # gets a chance to block an instruction no opcode-specific test already stopped.
        if opcode == 1:  # WAIT: SEQ-WAI-001/002.
            pol = (operand >> 7) & 1
            src = (operand >> 5) & 0x3
            idx = operand & 0x1F
            if src == 0:
                bit = self.read_value(idx & 0xF)
            elif src == 1:
                bit = self.irq_flags[idx & 0x7]
            else:  # src == 2: macflag. (src == 3 is reserved, filtered above.)
                bit = (mac_flags >> (idx & 0x7)) & 1
            if bit != pol:
                return True, STALL_WAIT

        elif opcode == 6 and not is_pin_macflag:  # IRQ ... wait (SEQ-IRQ-003).
            clear_bit, wait_bit = (instr >> 7) & 1, (instr >> 6) & 1
            if clear_bit == 0 and wait_bit == 1:
                if first_tick:
                    # "blocked at that edge whatever the flag held": the flag write for
                    # *this* edge has not taken effect yet when blocking is decided (it is
                    # folded in only after every sequencer's turn, at the end of `step`), so
                    # a plain read here would see the pre-edge value and -- in the ordinary
                    # case where the flag was 0 -- apply the instruction on its own first
                    # tick, indistinguishable from `irq set i` (not `wait`). Forcing the
                    # block is the fix SEQ-IRQ-003's own Note gives.
                    return True, STALL_WAIT
                i = (instr >> 3) & 0x7
                if self.irq_flags[i] == 1:
                    return True, STALL_WAIT

        elif opcode == 4:  # PUSH/PULL: SEQ-FIO-001..004.
            dir_bit, ifx, block = (instr >> 7) & 1, (instr >> 6) & 1, (instr >> 5) & 1
            if dir_bit == 0:  # PUSH
                if not (ifx == 1 and st.isc < cfg.push_thresh()):  # else SEQ-FIO-004: applied,
                    if rx_full_s == 1 and block == 1:              # does nothing, never blocks.
                        return True, STALL_FIFO
            else:  # PULL
                if not (ifx == 1 and st.osc < cfg.pull_thresh()):
                    if tx_empty_s == 1 and block == 1:
                        return True, STALL_FIFO

        elif opcode == 3:  # OUT: SEQ-OUT-004.
            if cfg.AUTOPULL == 1 and st.osc >= cfg.pull_thresh() and tx_empty_s == 1:
                return True, STALL_FIFO

        # SEQ-REG-006: autopush is a retroactive block on *any* applied instruction, not only
        # IN -- the Statement reads `isc` after the instruction's own effect on it, so compute
        # that per opcode rather than reuse the pre-instruction `isc`. PUSH and `MOV isr, ...`
        # empty it (to 0) as part of their own effect (SEQ-FIO-002, SEQ-MOV-003); IN raises it
        # (SEQ-REG-004); every other opcode leaves it where it was.
        isc_after = st.isc
        if opcode == 2:  # IN.
            n = operand & 0x1F
            n = 32 if n == 0 else n
            isc_after = min(st.isc + n, 32)
        elif opcode == 4 and ((instr >> 7) & 1) == 0:  # PUSH, reached only if not itself
            ifx = (instr >> 6) & 1                      # blocked above.
            if not (ifx == 1 and st.isc < cfg.push_thresh()):  # SEQ-FIO-004's no-op case
                isc_after = 0                                   # aside, PUSH always empties isc.
        elif opcode == 5 and ((operand >> 5) & 0x7) == 4:  # MOV isr, ...
            isc_after = 0
        if cfg.AUTOPUSH == 1 and isc_after >= cfg.push_thresh() and rx_full_s == 1:
            return True, STALL_FIFO
        return False, 0

    # -- apply (the instruction's own effects, plus the two generic FIFO
    #    transfers autopull/autopush make of every applied instruction) ------

    def _apply(self, s, instr, reserved, is_pin_macflag, tx_data_s, tx_empty_s, rx_full_s,
               mac_flags, mac_crc, value_writes_s, dir_writes_s, irq_sets, irq_clears, fx,
               chn_out_pins_s, chn_in_bit_s):
        cfg, st = self.cfg[s], self.state[s]
        opcode = self.opcode(instr)
        operand = instr & 0xFF

        # SEQ-REG-005: general autopull, before this instruction's own effect, for any
        # applied instruction except PULL and MOV dst=osr (tested on the instruction's
        # fields) and except a no-op (reserved).
        is_pull = (not reserved) and opcode == 4 and ((instr >> 7) & 1) == 1
        is_mov_to_osr = (not reserved) and opcode == 5 and ((operand >> 5) & 0x7) == 5
        if (cfg.AUTOPULL == 1 and st.osc >= cfg.pull_thresh() and tx_empty_s == 0
                and not is_pull and not is_mov_to_osr and not reserved):
            st.osr = tx_data_s & MASK32
            st.osc = 0
            fx.tx_pop = True

        if reserved:
            # SEQ-ENC-007: PC + 1, the side-set already written above, nothing else. A
            # reserved SIDE_WIDTH forces d = 0 ("no reading of a five-bit field that gives
            # six side-set bits"); a reserved *instruction* field with a legal SIDE_WIDTH
            # keeps its own decoded delay ("occupies d + 1 tick edges" like any instruction).
            st.pc = (st.pc + 1) % WORDS
            if self.side_width_reserved(s):
                st.delay_left = 0
            else:
                _, delay = self.side_set_split(instr, cfg.SIDE_WIDTH)
                if delay:
                    st.delay_left = delay
            st.pending_first_tick = True
            return

        side_width = None if is_pin_macflag else cfg.SIDE_WIDTH
        _, delay = (0, 0) if is_pin_macflag else self.side_set_split(instr, side_width)

        if opcode == 0:
            self._apply_jmp(s, instr, is_pin_macflag, mac_flags)
        elif opcode == 1:
            st.pc = (st.pc + 1) % WORDS  # WAIT: no state effect beyond PC (condition was true).
        elif opcode == 2:
            self._apply_in(s, operand, chn_in_bit_s, fx)
        elif opcode == 3:
            self._apply_out(s, operand, chn_out_pins_s, value_writes_s, dir_writes_s, fx)
        elif opcode == 4:
            self._apply_fio(s, instr, tx_data_s, tx_empty_s, fx)
        elif opcode == 5:
            self._apply_mov(s, operand, mac_crc, value_writes_s, dir_writes_s)
        elif opcode == 6:
            self._apply_irq(s, instr, irq_sets, irq_clears)
        elif opcode == 7:
            self._apply_set(s, operand, value_writes_s, dir_writes_s, fx)

        # SEQ-REG-006: general autopush, after this instruction's own effect on ISR/isc, for
        # any applied instruction. `_blocked`'s generic retroactive check (mirroring this one)
        # already turned every case that would reach the threshold with `rx_full` = 1 into a
        # block before `_apply` was ever called, so by this point either `isc` is below
        # threshold or `rx_full` is 0, and firing unconditionally here is safe.
        if cfg.AUTOPUSH == 1 and st.isc >= cfg.push_thresh() and rx_full_s == 0 and not fx.rx_push:
            fx.rx_push = True
            fx.rx_data = st.isr
            st.isr, st.isc = 0, 0

        if delay:
            st.delay_left = delay
        st.pending_first_tick = True

    def _apply_jmp(self, s, instr, is_pin_macflag, mac_flags):
        st, cfg = self.state[s], self.cfg[s]
        operand = instr & 0xFF
        if is_pin_macflag:
            # SEQ-ENC-006: instr[12:8] is {pol, -, i}, not a delay/side-set, but the opcode's
            # own operand field (instr[7:0] = cond/addr) is unchanged -- a taken branch still
            # goes to `addr` exactly as SEQ-JMP-001 says.
            cond = (operand >> 5) & 0x7
            addr = operand & 0x1F
            pol = (instr >> 12) & 1
            i = (instr >> 8) & 0x7
            taken = (self.jmp_pin_bit(i) == pol) if cond == 6 else (((mac_flags >> i) & 1) == pol)
            st.pc = addr if taken else (st.pc + 1) % WORDS
            return
        cond = (operand >> 5) & 0x7
        addr = operand & 0x1F
        if cond == 0:
            taken = True
        elif cond == 1:
            taken = st.x == 0
        elif cond == 2:  # x--: decrements regardless of whether it branches (SEQ-JMP-003).
            taken = st.x != 0
            st.x = (st.x - 1) & MASK32
        elif cond == 3:
            taken = st.y == 0
        elif cond == 4:
            taken = st.x != st.y
        else:  # cond == 5: !osre (SEQ-REG-007), after any autopull this same edge.
            taken = st.osc < cfg.pull_thresh()
        st.pc = addr if taken else (st.pc + 1) % WORDS

    def _dest_write(self, s, dst, w, value_writes_s, dir_writes_s, fx, out_group):
        cfg = self.cfg[s]
        st = self.state[s]
        base, width = (cfg.OUT_BASE, cfg.OUT_WIDTH) if out_group else (cfg.SET_BASE, cfg.SET_WIDTH)
        if dst == 0:  # pins
            for k, pin in enumerate(group_pins(base, width)):
                value_writes_s[pin] = (w >> k) & 1
        elif dst == 1:  # pindirs
            for k, pin in enumerate(group_pins(base, width)):
                dir_writes_s[pin] = (w >> k) & 1
        elif dst == 2:
            st.x = w & MASK32
        elif dst == 3:
            st.y = w & MASK32
        elif dst == 4:
            pass  # null: discarded.
        elif dst == 5:
            fx.maccfg_we = True
            fx.maccfg_data = w & 0x1F
        # dst in (6, 7): unreachable here -- caught as reserved before `_apply` is entered.

    def _apply_in(self, s, operand, chn_in_bit_s, fx):
        st, cfg = self.state[s], self.cfg[s]
        src = (operand >> 5) & 0x7
        n = operand & 0x1F
        n = 32 if n == 0 else n
        if src == 0:
            val = self.input_pin_value(s)
        elif src == 1:
            val = st.x
        elif src == 2:
            val = st.y
        else:
            val = 0  # null (src == 3)
        if src == 0 and n == 1:  # SEQ-MAC-003: ISR takes the chain's bit.
            fx.chn_in = True
            val = chn_in_bit_s
        if cfg.ISR_DIR == 0:  # right: new bits enter at the top.
            st.isr = ((st.isr >> n) | ((val & ((1 << n) - 1)) << (32 - n))) & MASK32
        else:  # left: new bits enter at the bottom.
            st.isr = ((st.isr << n) | (val & ((1 << n) - 1))) & MASK32
        st.isc = min(st.isc + n, 32)
        st.pc = (st.pc + 1) % WORDS

    def _apply_out(self, s, operand, chn_out_pins_s, value_writes_s, dir_writes_s, fx):
        st, cfg = self.state[s], self.cfg[s]
        dst = (operand >> 5) & 0x7
        n = operand & 0x1F
        n = 32 if n == 0 else n
        if cfg.OSR_DIR == 0:  # right
            w = st.osr & ((1 << n) - 1)
            st.osr = (st.osr >> n) & MASK32
        else:  # left
            w = (st.osr >> (32 - n)) & ((1 << n) - 1)
            st.osr = (st.osr << n) & MASK32
        st.osc = min(st.osc + n, 32)
        if dst == 0 and n == 1:  # SEQ-MAC-002: the group takes the chain's two bits.
            fx.chn_out = True
            fx.chn_out_bit = w
            w = w if chn_out_pins_s is None else chn_out_pins_s & 3
        self._dest_write(s, dst, w, value_writes_s, dir_writes_s, fx, out_group=True)
        st.pc = (st.pc + 1) % WORDS

    def _apply_fio(self, s, instr, tx_data_s, tx_empty_s, fx):
        st, cfg = self.state[s], self.cfg[s]
        dir_bit, ifx = (instr >> 7) & 1, (instr >> 6) & 1
        if dir_bit == 0:  # PUSH
            if not (ifx == 1 and st.isc < cfg.push_thresh()):
                # SEQ-FIO-002: the strobe marks the attempt, not the acceptance -- asserted
                # (and `rx_data` driven from ISR) whether or not the RX FIFO is full.
                fx.rx_push = True
                fx.rx_data = st.isr
                st.isr, st.isc = 0, 0
        else:  # PULL
            if not (ifx == 1 and st.osc < cfg.pull_thresh()):
                # SEQ-FIO-003: same amendment; an empty TX FIFO still asserts `tx_pop`, but
                # OSR/osc hold -- the all-zero word an empty FIFO presents is never loaded.
                fx.tx_pop = True
                if tx_empty_s == 0:
                    st.osr = tx_data_s & MASK32
                    st.osc = 0
        st.pc = (st.pc + 1) % WORDS

    def _apply_mov(self, s, operand, mac_crc, value_writes_s, dir_writes_s):
        st = self.state[s]
        dst, op, src = (operand >> 5) & 0x7, (operand >> 3) & 0x3, operand & 0x7
        srcs = {0: lambda: self.input_pin_value(s), 1: lambda: st.x, 2: lambda: st.y,
                3: lambda: st.isr, 4: lambda: st.osr, 5: lambda: mac_crc & MASK32,
                6: lambda: 0}
        sval = srcs[src]()
        r = sval if op == 0 else ((~sval) & MASK32 if op == 1 else bit_reverse32(sval))
        if dst in (0, 1):
            self._dest_write(s, dst, r, value_writes_s, dir_writes_s, Effects(), out_group=True)
        elif dst == 2:
            st.x = r & MASK32
        elif dst == 3:
            st.y = r & MASK32
        elif dst == 4:
            st.isr, st.isc = r & MASK32, 0
        elif dst == 5:
            st.osr, st.osc = r & MASK32, 0
        st.pc = (st.pc + 1) % WORDS

    def _apply_irq(self, s, instr, irq_sets, irq_clears):
        st = self.state[s]
        clear_bit, wait_bit, i = (instr >> 7) & 1, (instr >> 6) & 1, (instr >> 3) & 0x7
        if clear_bit == 1:
            irq_clears.add(i)
        elif wait_bit == 0:
            irq_sets.add(i)  # clear=0, wait=1's set already ran at the first tick edge.
        st.pc = (st.pc + 1) % WORDS

    def _apply_set(self, s, operand, value_writes_s, dir_writes_s, fx):
        st = self.state[s]
        dst, imm = (operand >> 5) & 0x7, operand & 0x1F
        self._dest_write(s, dst, imm, value_writes_s, dir_writes_s, fx, out_group=False)
        st.pc = (st.pc + 1) % WORDS

    # -- output composition --------------------------------------------------

    def _outputs(self, pc, stall, fx, pin_in, chn_in_pin):
        # PMM-MEM-001/PMM-MEM-002 (issue #191): the word each sequencer's own `pc` -- already
        # this edge's post-update value, same as the `pc` entry below -- addresses in its own
        # `programs[s]`, read after this call's `_apply_pmem_write` so a word written this
        # edge shows up here exactly as it would at `instr_sN` sampled alongside `pc_sN` after
        # the edge.
        instr = [self.programs[s][pc[s]] for s in range(N)]
        pin_out = 0
        for idx in range(14):
            raw = self.pin_value[idx]
            port = OUTPUT_PIN_SPACE[idx]
            if port is not None and port[0] == "uio" and self.pin_cfg.OD[port[1]] == 1:
                raw = 0  # SEQ-PIN-007: open drain forces the value, never the direction.
            raw ^= self.pin_cfg.OINV[idx]  # SEQ-PIN-008: after open drain.
            pin_out |= raw << idx
        pin_oe = 0
        for idx in range(8):
            pin_oe |= self.pin_dir[idx] << idx
        return {
            "pc": list(pc), "stall": list(stall), "tx_pop": [int(f.tx_pop) for f in fx],
            "rx_push": [int(f.rx_push) for f in fx], "rx_data": [f.rx_data for f in fx],
            "pin_out": pin_out, "pin_oe": pin_oe, "irq_flags": list(self.irq_flags),
            "maccfg_data": [f.maccfg_data for f in fx],
            "maccfg_we": [int(f.maccfg_we) for f in fx],
            "chn_out": [int(f.chn_out) for f in fx],
            "chn_out_bit": [f.chn_out_bit for f in fx],
            "chn_in": [int(f.chn_in) for f in fx],
            "pin_in": pin_in, "chn_in_pin": list(chn_in_pin),
            "instr": instr,
        }
