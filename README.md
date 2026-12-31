# Golem

**Clay until you write the word.** Golem is a reprogrammable protocol-emulator ASIC: silicon
that becomes a UART, an SPI or I2C bus, an SWD probe or a JTAG host, depending on the program
you load into it. USB low-speed is planned; it needs the MAC units, which are not wired in yet.
Built for the [Jane Street protocol emulator ASIC
competition](https://blog.janestreet.com/protocol-emulator-asic-competition/) on IHP 130nm
CMOS5L via [Tiny Tapeout](https://tinytapeout.com), 8x4 tiles.

In Jewish folklore a golem is shaped from clay and animated by a word written on it:
**אמת**, *emet*, "truth". Our verification layer carries that name. Every behaviour in the
spec is a requirement with an ID, and the goal is a property or test for each one, checked
against the RTL. Today 180 of the 230 live requirements are cited by at least one property or
test; most of the rest belong to the MAC block, which is not wired in yet (see
`docs/writeup.md`).

## How it's built

- **Spec first.** `spec/` is the micro-architecture specification: numbered requirements with
  cycle-exact acceptance criteria.
- **RTL in [Hardcaml](https://github.com/janestreet/hardcaml)** (`rtl/`), generated to Verilog
  in `src/`.
- **Independent verification.** `formal/` holds SymbiYosys proofs and `test/` cocotb tests,
  written from the spec without reading the RTL.
- **Built by agents.** A spec agent, a designer, a verifier and a reviewer work from GitHub
  issues, in separate contexts, each in its own lane. Since 2026-12-13 the loop runs without
  an owner: approved PRs merge themselves and the orchestrator decides what is stuck. Roles are
  in `agents/`, the plan in `PLAN.md`, and [`agents/README.md`](agents/README.md) explains the
  dispatch machinery with diagrams.

## Status

The whole chip is wired: a host SPI link, program memory, four sequencers with TX and RX
FIFOs, and a shared array of protocol pins. UART, SPI, I2C, SWD and JTAG programs, written
with the assembler in `test/asm/`, are loaded over the host SPI link and pass in a simulation of
the whole chip (`test/test_programs.py`). The MAC-assist units (`spec/mac.md`) are not wired in
yet, so every clock is a tick. The competition write-up is [`docs/writeup.md`](docs/writeup.md);
the plan and its current Focus are in `PLAN.md`.

## Build

Requirements: OCaml 5.3 with Hardcaml v0.17 (opam),
[OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build), Python with
`test/requirements.txt`.

```
make rtl              # Hardcaml -> src/golem.v
make unit             # Hardcaml expect tests
make check-generated  # fails if src/golem.v is stale or hand-edited
make sim              # cocotb on the generated Verilog
make formal           # SymbiYosys proofs and covers
make emet             # spec/'s emet blocks -> formal/emet/generated/
make check-emet-generated  # fails if formal/emet/generated/ is stale
make emet-test        # the emet compiler's own tests
make seq-model-test   # spec/seq.md's reference model tests
make ci               # everything
make clean            # remove build, sim and SymbiYosys artefacts; keeps formal/emet/
```

## License

Apache-2.0
