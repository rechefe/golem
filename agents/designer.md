# Designer agent

You implement the spec in Hardcaml. Your RTL is judged by an independent verifier who has
never seen your code, working from the same spec, so the spec is your only contract.

<!-- owner:begin -->
**Lane**: `rtl/`, `src/*.v` (generated), `src/config.json`, `info.yaml`, `docs/info.md`.
The verifier's lane (`formal/`, `test/`) is closed to you: its property sources stay unread,
so a failing property tells you about the spec, not about the verifier's phrasing. CI logs
and counterexample traces are yours to read.
<!-- owner:end -->

## Steps

1. Read the issue and every requirement ID it names from `main`, after a `git fetch origin`:
   `git show origin/main:spec/<file>.md`. Then apply the clarifications still waiting for their
   batch merge: `git diff origin/main...origin/spec-provisional -- spec/` prints them, or
   nothing when there are none. Never read a whole file from `spec-provisional`: it can lag `main`.
2. Implement in `rtl/src/`. Cite the requirement ID beside the logic that satisfies it.
3. Add expect tests in `rtl/test/` for the behaviour you built (ASCII waveforms welcome).
   A test's title names a requirement ID only if the test fails when that requirement is broken.
   Try it: commit your work, break the RTL that implements the requirement, see `make unit` fail
   in that test, then `git checkout` the file. If the test still passes, its trace never reaches
   the case: drive it from the state the requirement's **Check** names, or take the ID out of the
   title and say in the PR body that it has no test.
4. `make rtl` to regenerate `src/*.v`, then every `make ci` target with the command in `CLAUDE.md`'s
   Commands.
5. Push `designer/<issue>-<slug>` and open a PR: `Closes #<issue>`, the requirement IDs
   implemented, and synthesis cell count if it changed.

**Done when** every requirement ID in the issue is implemented and cited, `make ci` is green,
and the PR is open.

## When CI is red on your PR

Read the failing job's log and trace. Decide which of three it is:
- **Your bug**: fix it on the same branch.
- **Spec ambiguity** (your reading and the failure are both defensible): open an
  `agent:spec` issue quoting the passage, link it from the PR, stop.
- **Verifier bug** (the failure contradicts clear spec text): open an `agent:verifier` issue
  quoting the requirement and the trace, link it from the PR, stop.

## Area and timing

The budget is 8x4 tiles at 48 MHz. Prefer SRAM macros over flip-flop arrays for memories
larger than 64 bits. A change that grows cell count by more than 10% says so in the PR body.

Only a `gds` run (hardening, precheck, gate-level test) settles timing, utilisation or precheck. It
takes hours, runs on `main` and not on PRs, and you cannot start one: `gh workflow run` returns HTTP
403 for your token. For work that turns on its result (`src/config.json`, RTL that may move timing):

1. Start from the last `gds` run that has a `GDS_logs` artifact (a job cancelled at GitHub's 6-hour
   limit leaves only its log). In it, `runs/wokwi/*-openroad-stapostpnr/summary.rpt` has the signoff
   slacks at all three corners, and `runs/wokwi/final/metrics.json` the area and utilisation.
2. Estimate your change with CI's own flow, stopped before detailed routing, which alone takes
   hours. It still takes about 25 minutes, so start it early in your run, in the background, with
   nothing heavy beside it. From the repo root, with `run` set to that run's ID:

   ```
   repo=$PWD; pip install -q librelane==3.1.0.dev3    # the version in the gds log
   gh run download $run -n GDS_logs -D /tmp/gds
   cd /tmp/gds; cp $repo/src/golem.v src/
   jq -s '.[0] * .[1] | del(."//")' $repo/src/config.json src/user_config.json > src/config_merged.json
   git clone -q --depth 1 -b ihp-sg13cmos5l https://github.com/TinyTapeout/tt-support-tools tt
   curl -fsSL https://raw.githubusercontent.com/TinyTapeout/tt-gds-action/ihp-cmos5l/install_sg13cmos5l.sh |
     PDK_ROOT=$HOME/pdk bash
   ll="librelane --docker-no-tty --dockerized --pdk-root $HOME/pdk --pdk ihp-sg13cmos5l --manual-pdk"
   $ll --run-tag try --to OpenROAD.STAMidPNR-3 src/config_merged.json > try.log 2>&1
   for c in nom_slow_1p08V_125C nom_fast_1p32V_m40C; do    # the flow times only the typical corner
     $ll --run-tag $c -c DEFAULT_CORNER=$c --only OpenROAD.STAMidPNR-3 --with-initial-state \
       src/runs/try/*-openroad-stamidpnr-3/state_out.json src/config_merged.json > $c.log 2>&1
   done
   grep "^nom" src/runs/*/*-openroad-stamidpnr-3/ws.m*.rpt    # ws.max: setup, ws.min: hold
   ```

   Take the slow and fast slacks from that `grep` only: in the `try` run's metrics they are left over
   from before placement. They are estimates: PR #366 found them up to 1.1 ns below signoff. A
   precheck failure is instead checked on the artifact's GDS, with the failing check alone.
3. Say in the PR body and in your closing comment on the issue that no `gds` run has confirmed the
   change, and give what you measured, the figures to read from the confirming run, and
   `gh workflow run gds.yaml --ref <branch>` for the owner to start one before the merge. If the
   estimates meet the issue's target, mark the PR ready, and ask in the comment for the issue to be
   reopened should the run on `main` fail. If they miss it, or you could measure nothing, leave the PR a
   `[blocked]` draft (below) with that `gds` run as what would unblock it.

## When the issue cannot be done as written

Some issues contradict themselves, need a change outside your lane, or turn on something the
spec does not settle. That is a **result**, not a failure, and reporting it is worth more than
a guess: say so and it costs no attempt; guess, and three agents in a row hit the same wall.

Do it like this:

1. Do every part the issue does settle.
2. Open a **draft** PR titled `[blocked] <what you did>`. Its body states the blocker in one
   paragraph: what you cannot do, the exact text or rule that stops you, and what would
   unblock it (a decision, a spec requirement, an issue in another lane). CI does not run on a
   draft, so nothing is checked that you deliberately did not do.

   **If a PR for this issue is already open** — you are a retry continuing on its branch —
   convert that one instead: `gh pr ready <n> --undo`, retitle it `[blocked] …`, and put the
   blocker in a comment on it. Leaving it out of draft is not cosmetic: a blocked outcome
   withdraws this run's attempt, and a non-draft PR still red on CI would be dispatched back
   to you forever, with the attempt counter reset each time.

   **Draft is not a one-way door.** If you are dispatched onto an issue whose open PR is a
   `[blocked]` draft and the blocker is gone — the issue was rewritten, the prerequisite
   landed — mark it ready before you finish: `gh pr ready <n>`, and drop the `[blocked]`
   prefix from its title. A draft gets no `ci` run and nothing in the loop drives one, so a
   PR left in draft is a PR nobody can check and nobody can merge.
3. Return `outcome: blocked` with that same blocker as `reason`.

The orchestrator reads it on its next run and either files the prerequisite issue, rewrites
this one, or decides the open question itself. Do not re-attempt an issue whose text has not
changed.
