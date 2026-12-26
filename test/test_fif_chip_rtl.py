# SPDX-License-Identifier: Apache-2.0
"""cocotb tests of the per-sequencer FIFOs (spec/fif.md, `FIF-*`) as the host and a program see
them, issue #203, through `test/tb_fif_chip.v`: `golem_hst` + `golem_fif` + `golem_seq_array` +
`golem_pmm`. The block-level Statements are proved in `formal/fif.sby`; these are the
Acceptance lines that need the SPI link or a running program.

`trace[e]` holds the values during the cycle that edge `e` ends, so a strobe "at edge `e`" is 1
in `trace[e]` and what it writes is read from `trace[e + 1]`.

Every edge of every test compares the FIFO block's outputs, and `pc`, `stall`, `tx_pop` and
`rx_push`, with `FifModel` and `seq_model.SeqBlock` (`SEQ-EXE-006`'s reference model) run
against each other. The models take only the host link's strobes from the RTL, so the model's
`tx_data` is its own program's reading of the FIFOs (`FIF-MEM-002`). `check_levels` holds the
level arithmetic of `FIF-TXQ-001`, `FIF-RXQ-001` and `FIF-STA-004`/`-005` over each whole trace.
"""

from __future__ import annotations

import random

import cocotb
from cocotb.triggers import Timer

from fif_model import DEPTH, N, FifModel
from hst_model import (
    ATTN_CAUSE,
    IRQ,
    PMEM_PTR,
    RUN,
    RXD,
    SERR,
    SLVL,
    SRST,
    SSTAT,
    TXD,
)
from seq_model import SYNC_INDICES, SeqBlock, SeqConfig
from test_seq_rtl import (
    decode_cfg_wdata,
    encode_cfg_wdata,
    inop,
    irqop,
    jmp,
    movop,
    outop,
    pull,
    push,
    setop,
    wait_,
)

X, Y, NULL_DST = 2, 3, 4      # SEQ-OUT-003
IN_X, IN_Y, IN_NULL = 1, 2, 3  # SEQ-IN-002
MOV_X, MOV_ISR, MOV_OSR = 1, 4, 5
SRC_X, SRC_OSR = 1, 4

PER_SEQ = (
    "pc", "stall", "tx_pop", "rx_push", "rx_data", "tx_data", "tx_empty", "rx_full",
    "tx_level", "rx_level", "fifo_err", "host_rx_data", "parked", "stalled", "stall_cause",
    "host_tx_push", "host_rx_pop", "fifo_err_clr",
)
SHARED = (
    "miso", "run", "srst", "host_tx_data", "irq_host_clr", "pmem_we", "pmem_waddr",
    "pmem_wdata", "pin_out",
)


def be(word):
    """HST-FIO-001: most significant byte first."""
    return [(word >> (24 - 8 * k)) & 0xFF for k in range(4)]


def halt(at):
    return jmp(0, at)


class Chip:
    def __init__(self, dut, seed=1):
        self.dut = dut
        self.rng = random.Random(seed)
        self.csn, self.sck, self.mosi = 1, 0, 0
        self.tick = lambda e: [1] * N
        self.clear_at: set[int] = set()
        self.trace: list[dict | None] = []
        self.fif = FifModel()
        self.seq = SeqBlock()
        self.model_pc = [0] * N
        self.cfg_pending = None
        self.per_seq = {n: [getattr(dut, f"{n}_s{s}") for s in range(N)] for n in PER_SEQ
                        if n != "fifo_err_clr"}
        self.per_seq["fifo_err_clr"] = [getattr(dut, f"fifo_err_clr_s{s}") for s in range(N)]
        self.shared = {n: getattr(dut, n) for n in SHARED}

    @property
    def now(self):
        return len(self.trace)

    async def edge(self, clear=0):
        d, e = self.dut, self.now
        clear = int(clear or e in self.clear_at)
        tick = self.tick(e)
        cfg = self.cfg_pending
        self.cfg_pending = None
        d.clock.value = 0
        d.clear.value = clear
        d.csn.value, d.sck.value, d.mosi.value = self.csn, self.sck, self.mosi
        for s in range(N):
            getattr(d, f"tick_en_s{s}").value = tick[s]
            getattr(d, f"cfg_we_s{s}").value = int(cfg is not None and cfg[0] == s)
            getattr(d, f"cfg_wdata_s{s}").value = cfg[1] if cfg is not None else 0
        await Timer(10, unit="ns")
        if e == 0:  # nothing is defined before the first `clear` edge
            self.trace.append(None)
        else:
            got = {n: [int(h.value) for h in hs] for n, hs in self.per_seq.items()}
            got.update({n: int(h.value) for n, h in self.shared.items()})
            got["clear"], got["tick"] = clear, tick
            self.trace.append(got)
            self._compare(e, got, cfg)
        d.clock.value = 1
        await Timer(10, unit="ns")

    def _compare(self, e, got, cfg):
        clear = got["clear"]
        run = [(got["run"] >> s) & 1 for s in range(N)]
        state = self.fif.outputs(run, [0] * N)
        cfg_write = None
        if cfg is not None:
            s, word = cfg
            def cfg_write(block):
                block.cfg[s] = SeqConfig(**decode_cfg_wdata(word))
        m = self.seq.step(
            clear, run, got["tick"], {i: 0 for i in SYNC_INDICES}, state["tx_data"],
            state["tx_empty"], state["rx_full"], 0, 0, got["irq_host_clr"], cfg_write,
            srst=[(got["srst"] >> s) & 1 for s in range(N)], pmem_waddr=got["pmem_waddr"],
            pmem_we=got["pmem_we"], pmem_wdata=got["pmem_wdata"])
        want = self.fif.outputs(run, m["stall"])
        want["pc"] = self.model_pc
        want["stall"] = m["stall"]
        want["tx_pop"] = [int(v) for v in m["tx_pop"]]
        want["rx_push"] = [int(v) for v in m["rx_push"]]
        if e >= 3:  # SEQ-RST-006
            for name, value in want.items():
                assert got[name] == list(value), (
                    f"edge {e}: {name} = {got[name]}, spec requires {list(value)}")
        self.model_pc = m["pc"]
        self.fif.step(clear, m["tx_pop"], m["rx_push"], m["rx_data"], got["host_tx_push"],
                      got["host_tx_data"], got["host_rx_pop"], got["fifo_err_clr"])

    async def idle(self, n):
        for _ in range(n):
            await self.edge()

    async def reset(self):
        """FIF-RST-003: every check below is anchored on the `clear` edges driven here."""
        for _ in range(3):
            await self.edge(clear=1)
        await self.idle(4)

    # -- the host ---------------------------------------------------------

    async def xfer(self, data):
        """One SPI transfer at HST-FRM-002's minimum of 4 cycles per phase."""
        bits = [(b >> (7 - k)) & 1 for b in data for k in range(8)]
        p = []
        self.csn = 0
        for bit in bits:
            self.sck, self.mosi = 0, bit
            await self.idle(4)
            self.sck = 1
            p.append(self.now)
            await self.idle(4)
        self.csn, self.sck = 1, 0
        await self.idle(4)
        miso = [self.trace[c - 2]["miso"] for c in p]
        return [int("".join(map(str, miso[j:j + 8])), 2) for j in range(8, len(miso) - 7, 8)]

    async def write(self, addr, *data):
        await self.xfer([addr, *data])

    async def read(self, addr, n=1):
        return await self.xfer([0x80 | addr] + [0] * n)

    async def read1(self, addr):
        return (await self.read(addr))[0]

    async def push_words(self, s, *words):
        await self.write(TXD[s], *[b for w in words for b in be(w)])

    async def read_words(self, s, n=1):
        got = await self.read(RXD[s], 4 * n)
        return [int.from_bytes(bytes(got[4 * k:4 * k + 4]), "big") for k in range(n)]

    async def load(self, s, program):
        """HST-PGM-001/002: pointer byte, then the program, high byte first."""
        await self.write(PMEM_PTR, 32 * s, *[b for w in program for b in (w >> 8, w & 0xFF)])

    async def configure(self, s, **fields):
        cfg = {**vars(SeqConfig()), **fields}
        self.cfg_pending = (s, encode_cfg_wdata(cfg))
        await self.edge()

    # -- reading the trace ------------------------------------------------

    def edges(self, name, s, start=1):
        return [e for e in range(start, self.now) if self.trace[e][name][s]]

    def at(self, e, name, s):
        return self.trace[e][name][s]

    def running(self, s, start=1):
        return [e for e in range(start, self.now) if (self.trace[e]["run"] >> s) & 1]

    def check_levels(self):
        """FIF-TXQ-001, FIF-RXQ-001, FIF-STA-004/-005: a level moves only by the admitted
        write and read edges of its own FIFO."""
        for e in range(2, self.now - 1):
            now, nxt = self.trace[e], self.trace[e + 1]
            for s in range(N):
                for level, wr, rd in (("tx_level", "host_tx_push", "tx_pop"),
                                      ("rx_level", "rx_push", "host_rx_pop")):
                    k = now[level][s]
                    want = 0 if now["clear"] else (
                        k + (now[wr][s] and k < DEPTH) - (now[rd][s] and k > 0))
                    assert nxt[level][s] == want, f"edge {e}: {level}[{s}] {k}->{nxt[level][s]}"
                assert now["stalled"][s] == int(now["stall"][s] != 0)   # FIF-STA-002
                assert now["stall_cause"][s] == now["stall"][s]         # FIF-STA-003


async def start(dut, **kw) -> Chip:
    chip = Chip(dut, **kw)
    await chip.reset()
    return chip


ECHO = [pull(block=1), movop(MOV_ISR, 0, SRC_OSR), push(block=1), jmp(0, 0)]


def push_values(values, block=1):
    return [i for v in values
            for i in (setop(X, v), movop(MOV_ISR, 0, SRC_X), push(block=block))]


# -- FIF-MEM ----------------------------------------------------------------


@cocotb.test()
async def test_fif_mem_001_one_sequencers_traffic_leaves_the_others_alone(dut):
    chip = await start(dut)
    words = [0x11111111, 0x22222222, 0x33333333, 0x44444444]
    await chip.load(0, [pull(block=1)] * 4 + [halt(4)])
    await chip.write(RUN, 0x01)
    await chip.push_words(0, *words)
    await chip.idle(20)
    assert [chip.at(e, "tx_data", 0) for e in chip.edges("tx_pop", 0)] == words
    for e in range(1, chip.now):
        for s in range(1, N):
            assert (chip.at(e, "tx_level", s), chip.at(e, "rx_level", s),
                    chip.at(e, "tx_empty", s), chip.at(e, "rx_full", s)) == (0, 0, 1, 0)
    chip.check_levels()


@cocotb.test()
async def test_fif_mem_002_both_directions_keep_order(dut):
    chip = await start(dut)
    words = [0xDEADBEEF, 0x01234567, 0x89ABCDEF, 0x00000001]
    await chip.load(1, ECHO)
    await chip.push_words(1, *words)
    await chip.write(RUN, 0x02)
    await chip.idle(40)
    assert [(await chip.read_words(1))[0] for _ in words] == words

    values = [5, 11, 23, 30]
    await chip.write(RUN, 0x00)
    await chip.write(SRST, 0x02)
    await chip.load(1, push_values(values) + [halt(12)])
    await chip.write(SRST, 0x00)
    await chip.write(RUN, 0x02)
    await chip.idle(40)
    assert [(await chip.read_words(1))[0] for _ in values] == values
    assert await chip.read1(SERR[1]) == 0
    chip.check_levels()


# -- FIF-TXQ, FIF-BLK-001 ----------------------------------------------------


@cocotb.test()
async def test_fif_txq_002_txq_003_blk_001_one_word_releases_a_blocked_pull(dut):
    chip = await start(dut)
    await chip.load(2, [pull(block=1), movop(MOV_ISR, 0, SRC_OSR), push(block=1), halt(3)])
    await chip.write(RUN, 0x04)
    assert await chip.read1(SSTAT[2]) == 0x22  # FIF-STA-002, FIF-STA-003
    await chip.push_words(2, 0x12345678)
    await chip.idle(10)

    (e,) = chip.edges("host_tx_push", 2)
    assert (chip.at(e, "tx_empty", 2), chip.at(e, "tx_data", 2)) == (1, 0)
    for k in [k for k in chip.running(2) if k <= e]:
        assert (chip.at(k, "pc", 2), chip.at(k, "stalled", 2), chip.at(k, "stall", 2)) == (
            0, 1, 0b1000)
    assert (chip.at(e + 1, "tx_empty", 2), chip.at(e + 1, "tx_data", 2)) == (0, 0x12345678)
    assert (chip.at(e + 1, "tx_pop", 2), chip.at(e + 1, "stalled", 2)) == (1, 0)
    assert (chip.at(e + 2, "tx_empty", 2), chip.at(e + 2, "tx_data", 2),
            chip.at(e + 2, "pc", 2)) == (1, 0, 1)
    assert await chip.read_words(2) == [0x12345678]  # OSR took the word
    chip.check_levels()


@cocotb.test()
async def test_fif_blk_001_dividing_tick_applies_at_the_first_tick_after_the_write(dut):
    divisor = 7
    chip = await start(dut)
    chip.tick = lambda e: [int(e % divisor == 0)] * N
    await chip.load(0, [pull(block=1), jmp(0, 0)])
    await chip.write(RUN, 0x01)
    for k in range(divisor):  # the write edge at every phase of the tick
        await chip.idle(30)
        while (chip.now + 4 + 8 * 39) % divisor != k:
            await chip.idle(1)
        since = chip.now
        await chip.push_words(0, 0xA0 + k)
        await chip.idle(2 * divisor)
        (e,) = chip.edges("host_tx_push", 0, since)
        assert e % divisor == k
        first_tick = next(t for t in range(e + 1, chip.now) if t % divisor == 0)
        assert chip.edges("tx_pop", 0, since) == [first_tick]
        for t in range(since, first_tick):
            assert (chip.at(t, "pc", 0), chip.at(t, "stalled", 0)) == (0, 1)
    chip.check_levels()


@cocotb.test()
async def test_fif_blk_001_blocked_autopull_out_drives_the_arriving_word(dut):
    chip = await start(dut)
    await chip.configure(0, OUT_BASE=0, OUT_WIDTH=1, AUTOPULL=1)
    await chip.load(0, [outop(0, 1), halt(1)])
    await chip.write(RUN, 0x01)
    await chip.idle(10)
    await chip.push_words(0, 0x00000001)
    await chip.idle(10)
    (e,) = chip.edges("host_tx_push", 0)
    for k in [k for k in chip.running(0) if k <= e]:
        assert (chip.at(k, "pc", 0), chip.at(k, "stalled", 0)) == (0, 1)
    assert (chip.at(e + 1, "tx_pop", 0), chip.at(e + 1, "stalled", 0)) == (1, 0)
    assert all(chip.trace[k]["pin_out"] & 1 == 0 for k in range(3, e + 2))
    assert chip.trace[e + 2]["pin_out"] & 1 == 1
    chip.check_levels()


# -- FIF-BLK-002, FIF-RXQ -----------------------------------------------------


def check_released_by_pop(chip, s, blocked_pc, since, divisor, word):
    """FIF-BLK-002: held up to the pop edge, applied at the first tick edge at or after e+1."""
    (e,) = chip.edges("host_rx_pop", s, since)
    first_tick = next(t for t in range(e + 1, chip.now) if t % divisor == 0)
    for t in range(since, first_tick):
        assert (chip.at(t, "pc", s), chip.at(t, "stalled", s)) == (blocked_pc, 1), t
    assert (chip.at(e, "rx_full", s), chip.at(e + 1, "rx_full", s)) == (1, 0)  # FIF-RXQ-002
    assert chip.edges("rx_push", s, since) == [first_tick]
    assert chip.at(first_tick, "rx_data", s) == word


@cocotb.test()
@cocotb.parametrize(divisor=[1, 7])
async def test_fif_blk_002_one_read_releases_a_blocked_push(dut, divisor):
    chip = await start(dut)
    chip.tick = lambda e: [int(e % divisor == 0)] * N
    await chip.load(1, push_values([1, 2, 3, 4, 5]) + [halt(15)])
    await chip.write(RUN, 0x02)
    await chip.idle(30 * divisor)
    status, levels = await chip.read(SSTAT[1], 2)
    # off a tick edge the cause reads as tick, not fifo (SEQ-EXE-004)
    assert status in ([0x22] if divisor == 1 else [0x22, 0x06]) and levels == 0x40
    since = chip.now
    assert await chip.read_words(1) == [1]
    await chip.idle(2 * divisor)
    check_released_by_pop(chip, 1, 14, since, divisor, 5)
    assert await chip.read_words(1, 4) == [2, 3, 4, 5]
    chip.check_levels()


@cocotb.test()
@cocotb.parametrize(divisor=[1, 7])
async def test_fif_blk_002_blocked_autopush_in_shifts_its_bits_once(dut, divisor):
    chip = await start(dut)
    chip.tick = lambda e: [int(e % divisor == 0)] * N
    pairs = [(k, k + 16) for k in range(1, 6)]
    words = [(b << 24) | (a << 16) for a, b in pairs]  # SEQ-IN-001, ISR_DIR = 0
    await chip.configure(1, AUTOPUSH=1, PUSH_THRESH=16)
    await chip.load(1, [i for a, b in pairs
                        for i in (setop(X, a), inop(IN_X, 8), setop(X, b), inop(IN_X, 8))]
                    + [halt(20)])
    await chip.write(RUN, 0x02)
    await chip.idle(40 * divisor)
    since = chip.now
    assert await chip.read_words(1) == words[:1]
    await chip.idle(2 * divisor)
    check_released_by_pop(chip, 1, 19, since, divisor, words[4])
    assert await chip.read_words(1, 4) == words[1:]
    chip.check_levels()


@cocotb.test()
async def test_fif_rxq_003_sta_005_bursts_return_the_words_in_order(dut):
    chip = await start(dut)
    values = [9, 27]
    await chip.load(3, push_values(values) + [halt(6)])

    async def fill():
        await chip.write(RUN, 0x00)
        await chip.write(SRST, 0x08)
        await chip.write(SRST, 0x00)
        await chip.write(RUN, 0x08)
        await chip.idle(20)
        assert await chip.read1(SLVL[3]) == 0x20

    await fill()
    since = chip.now
    assert await chip.read_words(3, 2) == values
    assert len(chip.edges("host_rx_pop", 3, since)) == 2
    assert await chip.read1(SLVL[3]) == 0x00  # FIF-STA-005: two fewer
    assert await chip.read1(SERR[3]) == 0

    await fill()
    assert await chip.read_words(3) == values[:1]
    assert await chip.read_words(3) == values[1:]
    assert await chip.read_words(3) == [0]  # FIF-RXQ-003: empty reads zero

    since = chip.now
    await fill()
    e = chip.edges("rx_push", 3, since)[0]
    assert (chip.at(e, "host_rx_data", 3), chip.at(e + 1, "host_rx_data", 3)) == (0, 9)
    chip.check_levels()


@cocotb.test()
async def test_fif_rxq_004_a_host_that_keeps_the_rule_loses_nothing(dut):
    chip = await start(dut, seed=1)
    rng = chip.rng
    top = 31
    await chip.load(0, [setop(X, top), movop(MOV_ISR, 0, SRC_X), push(block=1, delay=17),
                        jmp(2, 1), halt(4)])
    # a word every 20 ticks: faster than the host, about its pace, then far slower
    phases = [1.0] * 1000 + [0.01] * 8000 + [0.07] * 8000
    ticking = [rng.random() < phases[e % len(phases)] for e in range(200_000)]
    burst: set[int] = set()  # tick edges added to put a push just after a capture
    chip.tick = lambda e: [int(ticking[e] or e in burst)] * N
    await chip.write(RUN, 0x01)
    got, reads = [], []
    levels, empty_polls = set(), {"SLVL": 0, "RXAVAIL": 0}
    for attempt in range(400):
        if len(got) == top + 1:
            break
        await chip.idle(rng.randrange(0, 200))
        # FIF-RXQ-004: the host reads the level first, and at most that many words.
        if attempt % 3 == 0:
            # HST-ATN-001: the bit is sticky, so clear it and read what still holds.
            # HST-ATN-002 RXAVAIL: only sequencer 0 pushes, so it speaks for FIFO 0.
            await chip.write(ATTN_CAUSE, 0x01)
            available = await chip.read1(ATTN_CAUSE) & 1
            empty_polls["RXAVAIL"] += not available
        else:
            level = await chip.read1(SLVL[0]) >> 4
            levels.add(level)
            available = rng.randrange(1, level + 1) if level else 0
            empty_polls["SLVL"] += not level
        if available:
            if len(reads) % 3 == 0:  # 24 tick edges from a random point after the capture
                first = chip.now + 4 + 8 * 7 + rng.randrange(1, 40)
                burst.update(range(first, first + 24))
            reads.append((chip.now, available))
            got += await chip.read_words(0, available)
    assert got == list(range(top, -1, -1))
    assert all(chip.at(e, "fifo_err", 0) == 0 for e in range(1, chip.now))

    # the run reached the cases: polls with no word, levels below full, and pushes between a
    # word's capture E and its pop C (HST-FIO-002), which the next read must still deliver
    dut._log.info("empty polls %s, levels %s", empty_polls, sorted(levels))
    assert all(empty_polls.values()), empty_polls
    assert levels >= {0, 1, 2, 3}, levels
    pops, between = [], 0
    for since, words in reads:
        for j in range(words):
            capture = since + 4 + 8 * (32 * j + 7)
            pop = capture + 64
            pops.append(pop)
            assert chip.at(capture, "rx_level", 0) > 0, f"capture of an empty FIFO at {capture}"
            between += sum(chip.at(e, "rx_push", 0) and chip.at(e, "rx_level", 0) < DEPTH
                           for e in range(capture + 1, pop + 1))
    assert chip.edges("host_rx_pop", 0) == pops
    dut._log.info("pushes between a capture and its pop: %d", between)
    assert between > 0, "no push landed between a capture and its pop"
    chip.check_levels()


@cocotb.test()
async def test_fif_rxq_004_reading_an_empty_fifo_loses_the_word_that_arrives(dut):
    chip = await start(dut)
    enable_from = [10**9]
    chip.tick = lambda e: [1, 1, 1, int(e >= enable_from[0])]
    await chip.load(3, push_values([21]) + [halt(3)])
    await chip.write(RUN, 0x08)
    since = chip.now
    capture, pop = since + 4 + 8 * 7, since + 4 + 8 * 15
    enable_from[0] = capture + 8
    assert await chip.read_words(3) == [0]
    (w,) = chip.edges("rx_push", 3, since)
    assert capture < w < pop
    assert chip.edges("host_rx_pop", 3, since) == [pop]
    assert (chip.at(w + 1, "rx_level", 3), chip.at(pop + 1, "rx_level", 3)) == (1, 0)
    assert await chip.read1(SERR[3]) == 0
    chip.check_levels()


# -- FIF-STA ------------------------------------------------------------------


@cocotb.test()
async def test_fif_sta_001_parked_reads_run_through_a_reload(dut):
    chip = await start(dut)
    for s in range(N):
        assert await chip.read1(SSTAT[s]) == 0x01
    await chip.load(0, [irqop(0, 0, 0), halt(1)])
    await chip.write(RUN, 0x01)
    assert await chip.read1(SSTAT[0]) == 0x00  # FIF-STA-002: retiring every tick edge
    assert await chip.read1(IRQ) == 0x01
    await chip.write(RUN, 0x00)
    parked_from = chip.now
    assert await chip.read1(SSTAT[0]) == 0x01
    for _ in range(4):
        await chip.load(0, [setop(Y, chip.rng.randrange(32)) for _ in range(8)])
        await chip.idle(chip.rng.randrange(1, 30))
        assert await chip.read1(SSTAT[0]) == 0x01
    assert all(chip.at(e, "parked", 0) == 1 for e in range(parked_from, chip.now))
    for e in range(1, chip.now):
        assert chip.at(e, "parked", 0) == 1 - (chip.trace[e]["run"] & 1)
    chip.check_levels()


@cocotb.test()
async def test_fif_sta_002_sta_003_status_bytes_for_each_stall_cause(dut):
    chip = await start(dut)
    for s in range(N):
        await chip.load(s, [wait_(1, 0, 0), halt(1)])  # pin 0 is low: blocked for good
    await chip.write(RUN, 0x0F)
    for s in range(N):
        await chip.push_words(s, *range(s + 1))
        # one burst: cause and both levels of one sequencer
        assert await chip.read(SSTAT[s], 2) == [0x12, s + 1]
    chip.tick = lambda e: [0] * N
    assert await chip.read1(SSTAT[0]) == 0x06  # tick
    await chip.write(RUN, 0x00)
    assert await chip.read1(SSTAT[0]) == 0x01  # parked: no stall
    chip.check_levels()


@cocotb.test()
async def test_fif_sta_004_sta_005_slvl_reports_every_level(dut):
    chip = await start(dut)
    for k in range(DEPTH + 1):
        if k:
            await chip.push_words(0, k)
        assert [await chip.read1(SLVL[0]) for _ in range(2)] == [k, k]  # reads change nothing
    await chip.load(1, ECHO)
    await chip.write(RUN, 0x02)
    for k in range(DEPTH + 1):
        if k:
            await chip.push_words(1, k)
            await chip.idle(10)
        assert [await chip.read1(SLVL[1]) for _ in range(2)] == [k << 4, k << 4]
    chip.check_levels()


# -- FIF-ERR ------------------------------------------------------------------


@cocotb.test()
async def test_fif_err_001_the_fifth_write_is_discarded_and_reported(dut):
    chip = await start(dut)
    words = [0x10, 0x20, 0x30, 0x40]
    await chip.load(0, ECHO)
    await chip.push_words(0, *words)
    assert await chip.read1(SERR[0]) == 0
    await chip.push_words(0, 0x50)
    assert await chip.read1(SERR[0]) == 0x01
    assert await chip.read1(SLVL[0]) == DEPTH
    await chip.write(RUN, 0x01)
    await chip.idle(40)
    assert chip.at(chip.edges("tx_pop", 0)[0], "tx_data", 0) == words[0]
    assert await chip.read_words(0, 4) == words
    chip.check_levels()


@cocotb.test()
async def test_fif_err_002_only_a_nonblocking_pull_of_an_empty_fifo_underflows(dut):
    chip = await start(dut)
    # OSR := 13 (osc 0), an `iffull`-style PULL below threshold, a blocking PULL that never ends
    await chip.load(0, [setop(X, 13), movop(MOV_OSR, 0, SRC_X), pull(ifx=1, block=1),
                        pull(block=1), pull(block=1), halt(5)])
    # OSR := 13 >> 2 (osc 2), a non-blocking PULL of the empty FIFO, then show OSR: still 3,
    # and osc still at the threshold, so `jmp !osre` falls through
    await chip.configure(1, PULL_THRESH=2)
    await chip.load(1, [setop(X, 13), movop(MOV_OSR, 0, SRC_X), outop(NULL_DST, 2),
                        pull(block=0), jmp(5, 8), movop(MOV_ISR, 0, SRC_OSR), push(block=1),
                        halt(7), halt(8)])
    await chip.load(2, [pull(block=0), halt(1)])
    await chip.push_words(2, 7)
    await chip.write(RUN, 0x07)
    await chip.idle(100)
    assert await chip.read1(SERR[0]) == 0
    assert await chip.read1(SSTAT[0]) == 0x22
    assert chip.at(chip.now - 1, "pc", 0) == 3  # the `ifempty` PULL was passed
    assert await chip.read1(SERR[1]) == 0x02
    assert await chip.read_words(1) == [3]
    assert await chip.read1(SERR[2]) == 0
    chip.check_levels()


@cocotb.test()
async def test_fif_err_003_only_a_nonblocking_push_of_a_full_fifo_overflows(dut):
    chip = await start(dut)
    program = (push_values([1, 2, 3, 4], block=0)
               + [push(ifx=1, block=1)]           # below threshold: nothing, though full
               + push_values([5], block=0)        # discarded
               + [push(block=1), halt(17)])       # held while full; ISR is 0 by now
    await chip.load(0, program)
    await chip.load(1, push_values([1, 2, 3, 4]) + [push(block=1), halt(13)])
    # `isc` = 8 = PUSH_THRESH: sequencer 2's discarded push zeroes it, so the `iffull` PUSH
    # after it does nothing; sequencer 3 has no discarded push, so the same PUSH blocks
    fill_and_shift = push_values([1, 2, 3, 4]) + [inop(IN_X, 8)]
    for s in (2, 3):
        await chip.configure(s, PUSH_THRESH=8)
    await chip.load(2, fill_and_shift + [push(block=0), push(ifx=1, block=1), halt(15)])
    await chip.load(3, fill_and_shift + [push(ifx=1, block=1), halt(14)])
    await chip.write(RUN, 0x0F)
    await chip.idle(60)
    assert await chip.read(SSTAT[0], 2) == [0x22, 0x40]
    assert await chip.read1(SERR[0]) == 0x04
    assert await chip.read1(SERR[1]) == 0
    assert await chip.read_words(0, 4) == [1, 2, 3, 4]
    assert await chip.read_words(0) == [0]
    assert await chip.read1(SERR[0]) == 0x04
    assert (await chip.read1(SERR[2]), await chip.read1(SSTAT[2])) == (0x04, 0x00)
    assert chip.at(chip.now - 1, "pc", 2) == 15
    assert (await chip.read1(SERR[3]), await chip.read1(SSTAT[3])) == (0, 0x22)
    assert chip.at(chip.now - 1, "pc", 3) == 13
    chip.check_levels()


@cocotb.test()
async def test_fif_err_004_reading_an_empty_rx_fifo_underflows(dut):
    chip = await start(dut)
    await chip.xfer([0x80 | RXD[0]])  # no data byte: no pop
    assert await chip.read1(SERR[0]) == 0
    assert await chip.read_words(0) == [0]
    assert await chip.read1(SERR[0]) == 0x08
    assert await chip.read1(SLVL[0]) == 0
    await chip.write(SERR[0], 0x08)
    await chip.load(0, push_values([6]) + [halt(3)])
    await chip.write(RUN, 0x01)
    await chip.idle(10)
    since = chip.now
    assert await chip.read_words(0, 2) == [6, 0]
    first, second = chip.edges("host_rx_pop", 0, since)
    assert chip.at(second, "fifo_err", 0) == 0 and chip.at(second + 1, "fifo_err", 0) == 0x08
    assert chip.at(first + 1, "fifo_err", 0) == 0
    chip.check_levels()


@cocotb.test()
async def test_fif_err_005_sticky_until_cleared_and_the_set_wins(dut):
    chip = await start(dut)
    ticks: set[int] = set()
    chip.tick = lambda e: [1, int(e in ticks), 1, 1]
    await chip.load(1, [push(block=0)] * 32)  # every tick edge of sequencer 1 is a PUSH
    await chip.write(RUN, 0x02)

    async def tick_once():
        ticks.add(chip.now)
        e = chip.now
        await chip.idle(3)
        return e

    for _ in range(DEPTH):
        await tick_once()
    assert await chip.read1(SERR[1]) == 0
    e = await tick_once()
    assert (chip.at(e, "fifo_err", 1), chip.at(e + 1, "fifo_err", 1)) == (0, 0b0100)
    assert await chip.read1(SERR[1]) == 0x04
    assert await chip.read1(SERR[1]) == 0x04
    await chip.write(SERR[1], 0x08)
    assert await chip.read1(SERR[1]) == 0x04

    async def clear_bit2(with_push):
        commit = chip.now + 4 + 8 * 15
        if with_push:
            ticks.add(commit)
        since = chip.now
        await chip.write(SERR[1], 0x04)
        assert chip.edges("fifo_err_clr", 1, since) == [commit]
        assert bool(chip.at(commit, "rx_push", 1)) == with_push
        return commit

    c = await clear_bit2(with_push=False)
    assert (chip.at(c, "fifo_err", 1), chip.at(c + 1, "fifo_err", 1)) == (0b0100, 0)
    assert await chip.read1(SERR[1]) == 0
    await tick_once()
    c = await clear_bit2(with_push=True)
    assert chip.at(c + 1, "fifo_err", 1) == 0b0100
    c = await clear_bit2(with_push=False)
    assert chip.at(c + 1, "fifo_err", 1) == 0
    chip.check_levels()


# -- FIF-RST --------------------------------------------------------------------


@cocotb.test()
async def test_fif_rst_001_rst_002_clear_empties_every_fifo_and_error(dut):
    chip = await start(dut)
    await chip.load(0, push_values([3, 4], block=0) + [pull(block=1), halt(7)])
    for s in range(N):
        await chip.push_words(s, 1, 2, 3, 4, 5)  # overflow: a sticky bit to reset
        await chip.read_words(s)                 # underflow (nothing runs yet)
    await chip.write(RUN, 0x01)
    await chip.idle(20)
    assert await chip.read1(ATTN_CAUSE) & 0b0100  # FERR standing

    chip.clear_at.add(chip.now)
    await chip.idle(5)
    for s in range(N):
        assert await chip.read1(SERR[s]) == 0
        assert await chip.read1(SLVL[s]) == 0
    assert await chip.read1(ATTN_CAUSE) & 0b0100 == 0
    for s in range(N):
        assert await chip.read_words(s) == [0]
    await chip.load(0, [pull(block=1), halt(1)])
    await chip.write(RUN, 0x01)
    assert await chip.read(SSTAT[0], 2) == [0x22, 0x00]  # the old words are gone
    chip.check_levels()


@cocotb.test()
@cocotb.parametrize(words_before=[0, DEPTH])
async def test_fif_rst_001_rst_002_clear_at_the_write_edge_wins(dut, words_before):
    chip = await start(dut)
    if words_before:
        await chip.push_words(2, *range(words_before))
    commit = chip.now + 4 + 8 * 39  # byte-commit edge of the fourth data byte
    chip.clear_at.add(commit)
    await chip.push_words(2, 0xFFFFFFFF)
    assert chip.at(commit, "host_tx_push", 2) == 1, "the clear missed the write edge"
    assert (chip.at(commit + 1, "tx_level", 2), chip.at(commit + 1, "fifo_err", 2)) == (0, 0)
    assert await chip.read1(SLVL[2]) == 0
    assert await chip.read1(SERR[2]) == 0
    chip.check_levels()


# -- randomised -----------------------------------------------------------------


def random_instr(rng):
    delay = rng.choice([0, 0, 0, 1, 3])
    return rng.choice([
        lambda: pull(ifx=rng.getrandbits(1), block=rng.getrandbits(1), delay=delay),
        lambda: push(ifx=rng.getrandbits(1), block=rng.getrandbits(1), delay=delay),
        lambda: outop(rng.choice([X, Y, NULL_DST]), rng.choice([1, 8, 0]), delay),
        lambda: inop(rng.choice([IN_X, IN_Y, IN_NULL]), rng.choice([1, 8, 0]), delay),
        lambda: setop(rng.choice([X, Y]), rng.randrange(32), delay),
        lambda: movop(MOV_ISR, 0, SRC_OSR, delay),
        lambda: movop(MOV_OSR, 0, SRC_X, delay),
        lambda: movop(MOV_X, 1, SRC_OSR, delay),
    ])()


@cocotb.test()
async def test_fif_txq_001_rxq_001_sta_004_randomised_traffic(dut):
    chip = await start(dut, seed=203)
    rng = chip.rng
    rounds = 6
    for _ in range(rounds):
        chip.tick = lambda e: [1] * N
        chip.clear_at.add(chip.now)
        await chip.idle(5)
        for s in range(N):
            await chip.configure(
                s, AUTOPULL=rng.getrandbits(1), AUTOPUSH=rng.getrandbits(1),
                PULL_THRESH=rng.choice([0, 8, 16]), PUSH_THRESH=rng.choice([0, 8, 16]))
            await chip.load(s, [random_instr(rng) for _ in range(7)] + [jmp(0, 0)])
        rate = rng.choice([1.0, 0.3, 0.03])
        noise = random.Random(rng.getrandbits(32))
        chip.tick = lambda e: [int(noise.random() < rate) for _ in range(N)]
        await chip.write(RUN, 0x0F)
        for _ in range(40):
            s = rng.randrange(N)
            op = rng.randrange(8)
            if op < 3:
                await chip.push_words(s, *[rng.getrandbits(32) for _ in range(rng.randrange(1, 4))])
            elif op < 6:
                await chip.read_words(s, rng.randrange(1, 3))
            elif op == 6:
                await chip.write(SERR[s], rng.getrandbits(4))
            else:
                await chip.read(SSTAT[s], 2)
            await chip.idle(rng.randrange(0, 40))
    chip.check_levels()

    traffic = [chip.trace[e] for e in range(3, chip.now)]
    for name in ("host_tx_push", "tx_pop", "rx_push", "host_rx_pop", "fifo_err_clr"):
        assert sum(any(t[name]) for t in traffic) > 20, f"too little {name}"
    for bit in range(4):
        assert any(err & (1 << bit) for t in traffic for err in t["fifo_err"]), bit
    for level in ("tx_level", "rx_level"):
        assert any(DEPTH in t[level] for t in traffic), f"{level} never full"
