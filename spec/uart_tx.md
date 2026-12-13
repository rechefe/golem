# UART transmitter (`UTX`)

Status: **v1, gate block.** Temporary fixed-function block used to prove the Hardcaml → formal →
GDS flow end to end. It will be replaced by a sequencer program once the sequencer exists.

Transmits one byte as an 8N1 frame (1 start bit, 8 data bits LSB first, 1 stop bit, no parity)
with a programmable bit period.

Checks in this file are written in emet (`emet.md`); `UTX-FRM-002` is the one requirement that
keeps a prose **Acceptance** line, and says below why it must. **Note** paragraphs are
explanatory and never checks, as `README.md` defines them.

This file states no **Proof bound** (`README.md`, "Proof obligations"), so every emet check in it
is discharged by an unbounded proof. `UTX-FRM-002`'s Acceptance line is not a proof obligation
and takes no bound, as that section says. Unbounded is reachable despite `UTX-HSK-003`'s count
reaching 655361 because the three counts over `T` are periodic in it; see the Note under
`UTX-HSK-003`.

## Interface

Module name: `golem_uart_tx`.

| Port      | Dir | Width | Description                                              |
|-----------|-----|-------|----------------------------------------------------------|
| `clock`   | in  | 1     | Rising-edge clock.                                       |
| `clear`   | in  | 1     | Synchronous reset, active high.                          |
| `data`    | in  | 8     | Byte to transmit.                                        |
| `valid`   | in  | 1     | Request to transmit `data`.                              |
| `divisor` | in  | 16    | Bit period minus one, in clock cycles.                   |
| `tx`      | out | 1     | Serial output. Idle high.                                |
| `ready`   | out | 1     | High when the block can accept a byte.                   |

```emet
unit UTX golem_uart_tx {
  clock clock;
  reset clear;

  in  clear   1;
  in  data    8;
  in  valid   1;
  in  divisor 16;
  out tx      1;
  out ready   1;

  // The accept edge, from "Definitions" below.
  let accept = valid && ready && !clear;
}
```

One `in`/`out` line per row of the table above, in the table's order; `clock` is the `clock`
row. The table and this block must agree — a mismatch is a spec bug.

**Definitions**

- *Accept edge*: an edge at which `valid = 1`, `ready = 1` and `clear = 0` are sampled.
- *T*: the bit period in cycles, `T = divisor + 1`, using the `divisor` value sampled at the
  accept edge. `T` ranges from 1 to 65536.
- *Frame bits*: `F[0] = 0` (start), `F[1..8] = data[0..7]` sampled at the accept edge,
  `F[9] = 1` (stop).

## Requirements

### UTX-RST-001 — Reset state

**Statement**: At the first edge after an edge where `clear = 1` was sampled, `tx = 1` and
`ready = 1`. This holds whatever the block was doing, including mid-frame.

```emet
property UTX-RST-001.tx    { at 1 after clear: tx; }
property UTX-RST-001.ready { at 1 after clear: ready; }
```

**Note**: the trigger is the reset itself, and a firing is cancelled when `clear` is still
true at the next edge, so the check lands on the first edge after the *last* edge of a run of
`clear` — which is what the statement means by "the first edge after".

### UTX-IDL-001 — Idle line is high

**Statement**: Whenever `ready = 1`, `tx = 1`.

```emet
property UTX-IDL-001 { invariant ready -> tx; }
```

### UTX-HSK-001 — Single acceptance

**Statement**: A byte is accepted only at an accept edge. `valid` while `ready = 0` has no
effect and is not queued.

```emet
property UTX-HSK-001 {
  stable tx after (ready && !accept && !clear) until accept;
}
```

**Note**: `tx` is pinned to its idle value from every idle edge through the next accept edge
inclusive, so the start bit can first appear one edge after an accept edge and nowhere else.
An unqueued `valid` is the same claim read at the end of a frame: at the edge where `ready`
returns with `valid = 0`, `tx` is pinned high until a real accept edge arrives.

### UTX-HSK-002 — Busy during a frame

**Statement**: For an accept edge k and no `clear`, `ready = 0` at edges k+1 through k+10T.

```emet
property UTX-HSK-002 {
  sample T = divisor + 1;
  hold 10 * T after accept: !ready;
  cover shortest_bit: $t == $n && T == 1;
}
```

### UTX-HSK-003 — Ready after the frame

**Statement**: For an accept edge k and no `clear`, `ready = 1` at edge k+10T+1.

```emet
property UTX-HSK-003 {
  sample T = divisor + 1;
  at 10 * T + 1 after accept: ready;
  cover back_to_back: $t == $n && valid;
}
```

**Note**: the earliest next accept edge is therefore k+10T+1, which leaves exactly one extra
idle-high cycle between back-to-back frames. The firing retires at its check edge, so that
back-to-back accept edge is not an overlap. `cover back_to_back` asks for that trace: `$t ==
$n` is the check edge k+10T+1, where this property asserts `ready`, and `valid` there makes it
an accept edge. It asserts nothing; it is the witness that the retire-at-the-check-edge rule
leaves back-to-back frames reachable.

**Note**: `10 * T + 1` reaches 655361, but no register in the monitor ever holds that number.
The count is periodic in the `sample` `T` and `$t` is used only as `$t == $n`, so it compiles to
the pair encoding of `emet.md`, "Counter encoding": a 4-bit count of whole bit periods and a
counter the width of `T` within one. UTX-HSK-002 is periodic the same way, with `$t` only in its
cover's `$t == $n`; UTX-FRM-001 is the one that carries the `$t <= i * T` chain, which is the
other recognised form. `T = divisor + 1` is at least 1 at every edge, so all three meet the
period obligation that form carries.

### UTX-HSK-004 — Ready holds while idle

**Statement**: Once `ready = 1`, it stays 1 at every following edge up to and including the
next accept edge, unless `clear` intervenes.

```emet
property UTX-HSK-004 {
  stable ready after (ready && !accept && !clear) until accept;
}
```

**Note**: each idle edge re-arms the firing, so `ready` is pinned high from wherever it last
went high through the next accept edge. UTX-RST-001 anchors it at the first edge after a
`clear` edge and UTX-HSK-003 restores it at k+10T+1, where this property re-arms. So from any
edge at which `ready = 1`, every later edge at which no frame is in progress is covered.

**Note**: *from any edge at which `ready = 1`* is the whole of the claim, and this file does
not say that such an edge exists. Every trigger here requires `ready = 1`, directly or through
`accept`; UTX-RST-001 supplies one only at an edge that follows a `clear` edge, and emet has
no `assume` with which to require that a trace contains one (`emet.md`, "Limitations of v0").
A design that held `ready = 0` from edge 1 until the first `clear` would therefore satisfy
every emet property in this file. Until emet can anchor an initial state, that anchor is an
obligation on the harness — begin the trace with `clear` asserted — discharged today by
`formal/uart_tx_props.v` and **not** by anything in this file. Where it should live in the MAS
is issue #22; carrying it forward when that harness retires is issue #23.

### UTX-FRM-001 — Frame waveform

**Statement**: For an accept edge k and no `clear`, at edge k+n for n = 1 .. 10T,
`tx = F[(n-1) div T]`.

```emet
property UTX-FRM-001 {
  sample T = divisor + 1;
  sample F = {1'b1, data, 1'b0};      // F[0] start, F[1..8] data LSB first, F[9] stop
  hold 10 * T after accept:
    tx == ($t <= 1*T ? F[0] :
           $t <= 2*T ? F[1] :
           $t <= 3*T ? F[2] :
           $t <= 4*T ? F[3] :
           $t <= 5*T ? F[4] :
           $t <= 6*T ? F[5] :
           $t <= 7*T ? F[6] :
           $t <= 8*T ? F[7] :
           $t <= 9*T ? F[8] :
                       F[9]);
  cover byte_a5: $t == $n && F == 10'b1_1010_0101_0;
  cover clear_midframe: $t > 4*T && clear;
}
```

**Note**: the division is a comparison chain — bit i applies while `i*T < $t <= (i+1)*T` —
because a divider by a runtime value puts an unbounded proof out of reach.

### UTX-FRM-002 — Inputs latched at acceptance

**Statement**: Changes to `data`, `divisor` or `valid` after the accept edge do not alter the
frame in progress.

**Acceptance**: UTX-FRM-001 and UTX-HSK-002/003 hold with `data`, `divisor` and `valid`
unconstrained after the accept edge.

**This requirement has no emet block, and must not be given one.** It is a prohibition on what
a harness may assume, not a property of a trace: the check is the *absence* of a constraint on
`data`, `divisor` and `valid` after the accept edge. emet has no `assume` (`emet.md`,
"What emet is, and what it is not"), so there is nothing to write, and the `sample`s in
UTX-FRM-001 and UTX-HSK-002/003 are the mechanism by which the properties above already carry
it. A block added here could only restate one of those properties, and would then be a second
normative copy of it.
