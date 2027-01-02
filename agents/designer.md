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
403 for your token. When the issue's acceptance is a figure from that run, or you change
`src/config.json` (any other change needs only the cell count above):

1. **Baseline.** Take the last `gds` run on `main` that has a `GDS_logs` artifact (a job cancelled at
   GitHub's 6-hour limit leaves only its log). In it, `runs/wokwi/*-openroad-stapostpnr/summary.rpt` has
   the signoff slacks at all three corners, and `runs/wokwi/final/metrics.json` the area and utilisation.
2. **Time.** The estimate has to end by minute 45, for the last push at 50, so it runs beside the local
   CI command of `CLAUDE.md`. That pair was measured together, and is the one exception to "nothing
   heavy beside it". On 4 cores part A below takes 4 minutes, part B 29 beside the CI command and 20
   alone, and the CI command 27 beside part B.
   - **Only `src/config.json` changes**: start the CI command and part A at the beginning of your run.
     No `make` target reads that file, so it is the one file you may edit while the command runs.
     Start part B as soon as the change is written, by minute 20 at the latest.
   - **`src/golem.v` changes too**: run part A while you write the RTL. When `make rtl` has regenerated
     the file, start the CI command and part B together, by minute 15 at the latest. Most RTL
     changes will not be ready by then.
   - Past that minute, run only the CI command and hand over as not measured (step 5). If the CI
     command is red and the fix changes `src/golem.v`, the estimate no longer counts.
3. **Estimate** with CI's own flow, stopped before detailed routing, which alone takes hours. Issue each
   part from the repo root, in its own Bash call with `run_in_background: true`. Part A, with `run` set
   to the baseline run's ID:

   ```
   pip install -q librelane==3.1.0.dev3    # it and the two commits below: as in the gds log
   gh run download $run -n GDS_logs -D /tmp/gds; cd /tmp/gds
   git clone -q https://github.com/TinyTapeout/tt-support-tools tt
   git -C tt checkout -q d66cf179e7bc4d296362ab7e2e3b344dc3c4f665
   curl -fsSL https://raw.githubusercontent.com/TinyTapeout/tt-gds-action/3412659307918422f3f0727917cf9b499aaca588/install_sg13cmos5l.sh |
     PDK_ROOT=$HOME/pdk bash
   cat > lib.sh <<'EOF'
   ll="librelane --docker-no-tty --dockerized --pdk-root $HOME/pdk --pdk ihp-sg13cmos5l --manual-pdk"
   sta() {    # tag, state, config: the flow itself times only the typical corner at this step
     for c in nom_slow_1p08V_125C nom_fast_1p32V_m40C; do
       $ll --run-tag $1-$c -c DEFAULT_CORNER=$c --only OpenROAD.STAMidPNR-3 --with-initial-state $2 $3
     done
   }
   EOF
   . ./lib.sh
   sed "s|\"/[^\"]*/runs/wokwi/|\"$PWD/runs/wokwi/|" runs/wokwi/*-openroad-stamidpnr-3/state_out.json > src/base.json
   sta base src/base.json src/config_merged.json > base.log 2>&1; echo "part A done"
   ```

   Part B, once part A is done; a second try takes a new `t`:

   ```
   t=try1; cp src/golem.v src/config.json /tmp/gds/src/; cd /tmp/gds; . ./lib.sh
   jq -s '.[0] * .[1] | del(."//")' src/config.json src/user_config.json > src/$t.json
   $ll --run-tag $t --to OpenROAD.STAMidPNR-3 src/$t.json > $t.log 2>&1
   sta $t src/runs/$t/*-openroad-stamidpnr-3/state_out.json src/$t.json >> $t.log 2>&1
   grep "^nom" {runs/wokwi,src/runs/*}/*-openroad-stamidpnr-3/ws.m*.rpt    # ws.max: setup, ws.min: hold
   ```

   `runs/wokwi` and `base-*` are the baseline's estimates, `$t` and `$t-*` your change's. Use only this
   `grep`: the slow and fast slacks in the metrics of `$t` are left over from before placement. A change
   to `info.yaml` is not in the estimate. If `GRT-0115` appears in `$t.log`, global routing is congested:
   the timing repair after it then took over 50 minutes instead of 12, so stop and hand that over as a
   miss, or try a fix if it is not yet minute 20. A precheck failure is instead checked on the
   artifact's GDS, with the failing check alone.
4. **Judge** each corner against the baseline, not against 0 alone: the estimate is off in both
   directions. On the two runs compared with their signoff, setup was estimated 0.5 to 3.5 ns too
   low, and hold anywhere from 0.48 ns too low to 0.05 ns too high, when the whole signoff hold slack at
   the fast corner was 0.09 ns. Between the two designs the estimates differed by more than signoff did.
   So for a target of no negative slack, a corner **meets** it when either holds, and is a miss otherwise:
   - your estimate is at least 0 for setup, or at least 0.05 ns for hold;
   - your estimate, minus the baseline's estimate, plus the baseline's signoff slack, is at least 0.
5. **Hand over.** Say in the PR body and in your closing comment on the issue that no `gds` run has
   confirmed the change, with the baseline's signoff, both estimates, and the figures to read from the
   confirming run, which is the next one on `main` after the merge.
   - Every corner meets the target: mark the PR ready. Ask in the comment for the issue to be reopened
     if one of those figures misses, since a green `gds` run only warns about some of them.
   - A miss, or nothing measured: leave the PR a `[blocked]` draft (below). Its blocker is a decision
     the orchestrator can take now, never a `gds` run to wait for: merge and let the run on `main`
     judge, run again only to measure (if nothing was measured: a run that starts both parts at once
     has the time), tune further (say what you would try next), or split the issue. Say which you
     recommend and why. That the owner can start a `gds` run on the branch is an extra, not a condition.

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
