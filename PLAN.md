# Golem — project plan

Golem is our entry to the [Jane Street protocol emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/):
a reprogrammable protocol-emulator ASIC on IHP 130nm CMOS5L via Tiny Tapeout, 6x4 tiles
(1289 x 711 um). Submission deadline: **2027-01-18**.

This file records decisions. Agents treat it as settled; changing it is the owner's call.

## Thesis

PIO-style state machines are precise but weak at bit-level stream work (CRC, bit stuffing,
NRZI, Manchester); PRU-style cores are flexible but spend a whole CPU per few pins. Golem
splits the problem:

- **PHY sequencers**: tiny cycle-exact cores that read/write pins, count cycles and branch on
  received data. Their ISA is *workload-driven*: UART, SPI, I2C, SWD and USB-LS are first
  written as pseudo-assembly, and the ISA is the minimum those programs need.
- **MAC-assist units**: configurable LFSR/CRC, bit stuff/unstuff and line coders chained behind
  the sequencers.
- **Deadline split**: anything with a response deadline under ~10 us (ACK/NAK, handshakes,
  CRC checks, framing) runs on chip. Buffering, enumeration and the user API run on the host
  (the RP2040 on the Tiny Tapeout demo board), talking to Golem over **SPI**. The host SDK is
  co-simulated against the RTL.
- Sequencer count and FIFO depth are parameters, so 8x4 tiles (if it arrives) is a config change.

## Protocol tiers

| Tier   | Protocols                  |
|--------|----------------------------|
| Must   | UART, SPI, I2C, JTAG/SWD   |
| Should | USB low-speed (flagship)   |
| Could  | 10BASE-T (external AFE)    |

## Design and verification method

- **RTL**: Hardcaml (OCaml), emitted to Verilog in `src/`. Fallback to SystemVerilog if the
  Hardcaml gate fails.
- **Spec (MAS)**: structured Markdown in `spec/`, every requirement carries an ID
  (e.g. `UTX-FRM-001`), plus an executable OCaml reference model.
- **emet**: a small property language (5-8 pattern types) embedded in the MAS. It compiles to
  Verilog monitors for SymbiYosys and to simulation checkers, so one property serves formal
  and sim. Until emet exists, properties are hand-written Verilog monitors in `formal/`.
- **Traceability matrix**, generated: requirement ID → properties/tests → mutation-kill status
  (Yosys `mcy`).

### Definition of done (per block)

1. Every requirement ID in the block's spec is covered by at least one property or test. A
   trace-anchor requirement (one that states which traces a harness may present, such as a
   reset sequence, or the absence of an assumption on named ports) has no property of its own:
   it is covered by the harness assumption, stimulus or absence of an assumption that
   discharges it, which cites the requirement ID in a comment in `test/` or `formal/`, as
   `CLAUDE.md` asks of every check.
2. Properties are proven unbounded, or to a stated depth justified in the spec.
3. Mutation-kill rate >= 95%; every surviving mutant is explained.
4. The reviewer agent has grilled it and passed it.
5. CI is green through GDS.

## Agents

| Agent        | Model                                  | Writes to                              |
|--------------|----------------------------------------|----------------------------------------|
| spec         | Opus                                   | `spec/` (via `spec-provisional`)       |
| designer     | Sonnet; Opus after 2 red CI runs       | `rtl/`, `src/` (generated)             |
| verifier     | Sonnet; Opus after 2 red CI runs       | `formal/`, `test/`                     |
| reviewer     | Opus                                   | PR reviews only                        |
| orchestrator | Sonnet                                 | issues and labels only                 |
| harness      | Opus                                   | `CLAUDE.md` and the spec, designer, verifier and orchestrator role files and `agents/README.md` (outside owner blocks), `.claude/skills/` |

Designer and verifier work from the same spec in separate runs and never read each other's
lane. Mismatches become spec clarifications. Role instructions live in `agents/`.

### No owner gates (since 2026-12-13)

The project runs fully autonomously; nothing waits for the owner.

- Every PR by the agent app, behaviour-changing spec PRs and the spec batch included, merges
  when `ci` is green and the reviewer approves (`reviewer.yaml`). A human's PR is reviewed the
  same way and then waits for a human to merge it.
- An issue stuck after 3 failed attempts, a blocked issue, and any open design question are
  decided by the orchestrator, which records each one in a `Decision:` comment.
- Weakened or deleted properties: listed in the weekly digest.
- An agent PR may change only one role's lane, chosen by its branch prefix (`spec/`,
  `designer/`, `verifier/`, and `harness/` below), an allowlist taken from `CLAUDE.md` ("Lanes"): spec `spec/` and `formal/emet/generated/`;
  designer `rtl/`, `src/*.v`, `src/config.json`, `info.yaml`, `docs/info.md`; verifier
  `formal/`, `test/`; plus `.gitignore` for every role. `reviewer.yaml` refuses a PR with any
  other path (renames included), so the `Makefile` that defines the required checks and
  everything else at the repo root stay out of their reach, and the agents' own rules are
  open only to the harness lane, under the rules below. The prefix
  is the agent's own choice, so the fence does not prove a designer PR came from a designer
  run; keeping designer and verifier apart rests on `agent.yaml`'s read fences and on the
  reviewer's lane check.
- **Review converges (since 2026-12-24, owner's choice).** Up to then a block took five to seven
  review rounds, mostly because each round re-read the whole diff and blocked on the next thing
  it noticed. From round 2 the reviewer blocks only on its previous round's unfixed findings and
  on what changed since; anything else it notices, a real defect included, becomes a follow-up
  that the orchestrator files as an issue, and hygiene never blocks (`agents/reviewer.md`,
  "Rounds"). One exception, the owner's: a real bug in RTL behaviour blocks in every round, so
  it never reaches the chip. Speed over polish while the submission is close; a defect is moved, not dropped.
  The nightly evals score the reviewer on both halves: convergence, and probes that plant a bug.
- **Harness lane (since 2026-12-19, owner's choice).** One agent may change the other agents'
  instructions: the harness agent (`agents/harness.md`), on `harness/` branches. Its lane is
  `CLAUDE.md` and the role files except `reviewer.md` and its own, each outside its
  `<!-- owner:begin -->` blocks (in `CLAUDE.md` the role pointer, the lanes, the spec rule, the
  working rules, the trust boundary and secrets; in `agents/orchestrator.md` its harness carve-out; in the spec, designer and verifier
  role files their **Lane** line), and
  `.claude/skills/`. Before review, `reviewer.yaml` refuses a harness PR over 5 files or 150
  lines, one that touches an owner block, or one with no `## Evidence` section; the reviewer
  then applies a harness checklist (recurring evidence, cause, nothing loosened). An approved
  harness PR merges like any agent PR. `evals.yaml` files its issue from the nightly
  scorecard and the agents' retros, one open at a time; repository variable
  `HARNESS_AGENT=off` stops it. `PLAN.md`, `.github/`, the `Makefile` and the reviewer stay
  the owner's. Since a branch prefix is the agent's own choice, the fence also ties a harness
  PR to a harness issue: it must close an open issue that `evals.yaml` filed as one (author
  `github-actions[bot]`, and every `harness` label event by `github-actions[bot]`, neither of
  which an agent can forge), from the branch `harness/<that issue>-...`. That narrows, but
  does not close, the gap the other prefixes have: a worker run that read an open harness
  issue's number could still use it while it is open, and the reviewer's harness checklist
  stands behind that. Skills under `.claude/skills/` can be run only by worker runs; the
  reviewer, the orchestrator and the probes never get the `Skill` tool, and the reviewer
  reads every skill PR as instructions to itself. A harness run counts toward
  `AGENT_RUNS_PER_DAY` like any agent run: one harness issue at a time, each up to three Opus
  agent runs and their Opus reviews, and a night that finds nothing worth changing still
  costs one run.

### Budget

Half of a $100 Max plan's weekly usage; the orchestrator paces to ~1/7 of that per day.
`AGENT_RUNS_PER_DAY` counts `agent.yaml` runs only. Outside it are the Sonnet orchestrator
(scheduled every three hours, but it runs only when there is work for it) and the Opus
reviews (at most three queued for one commit, `rework.yaml`'s first one included). The owner checks the week's usage
and lowers the schedule if these push it past half.
CI runs on free GitHub-hosted runners (public repo).

## Focus (set by the owner on 2026-12-24)

The milestone dates below have passed with only the UART TX built; the table is history, and
the goal below replaces its 2027-01-18 row (no 10BASE-T attempt). Goal
for the 2027-01-18 submission: a working chip. The host loads a program over SPI, a
sequencer runs it, and UART, SPI and I2C programs pass in a whole-chip cocotb simulation,
with GDS and precheck green. The orchestrator dispatches in this order before anything else:

1. The sequencer's reference model: #161 reworks `seq_model.py`, and the model and its tests
   land on `main`. The core itself merged in #163.
2. #11: program memory and its load path (`PMM-*`).
3. The host SPI link (`HST-*`): the spec (#165, which continues the closed #9 and #148),
   then its designer and verifier issues.
4. #12: the data path, only as much as the three programs need.
5. An assembler for `spec/seq.md`'s instruction set (citing `SEQ-ENC-*`), in `test/asm/`
   (verifier lane), and the UART, SPI and I2C programs, citing the `SEQ-*` requirements they
   exercise. The workload study on branch `spec/3-workload-study` is reference input for the
   programs, not a spec source.
6. Whole-chip cocotb tests that load and run each program through the host SPI link.

Cut until a working chip exists: #13 (MAC-assist units, so USB and Ethernet), programs for
JTAG, SWD, PS/2 and CAN, emet notation polish, the traceability matrix, `mcy` mutation
scores, and citation or wording issues. They run only when a role has nothing from the list
above ready. Until then a block is done by the Definition of done below without item 3 (the
mutation-kill rate); that and the traceability matrix come back for the Submission package
once the chip works. A PR for a Focus block keeps to one block and the fewest files it needs, so it
can be reviewed in one round.

## Milestones

`main` always holds a submittable GDS.

| Date       | Milestone                                                  |
|------------|------------------------------------------------------------|
| 2026-09-26 | Hardcaml gate: UART TX in Hardcaml, proven, hardened in CI |
| 2026-10-10 | MAS v1 and emet frozen                                     |
| 2026-10-24 | Must tier done                                             |
| 2026-11-07 | USB low-speed                                              |
| 2026-11-21 | Submittable v1, draft writeup                              |
| 2027-01-18 | 10BASE-T attempt, 8x4 if offered, polish, submit           |

## FPGA

Nexys Video (Artix-7 200T), run manually by the owner at home; never wired to CI. Protocol
pins on Pmod headers; the FPGA clock matches the ASIC target.

## Submission package

The chip; the MAS and emet; the traceability matrix with mutation scores; the agent
development log with reviewer transcripts; a video of the FPGA running a protocol written
after the spec freeze.
