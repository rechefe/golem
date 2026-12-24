# Nightly evals

Measures how well the agents and their harness (`CLAUDE.md`, `agents/`, skills) are working,
so a change to the harness can be judged by what it did rather than by how it reads.
The scoring code is under `.github/`, outside every agent lane, so no agent can change how
records are scored. The records themselves are another matter: a worker agent runs with
`Bash` on the same runner that later writes its metrics, so it could overwrite or delete its
own record. `score.py` drops any record that names a run other than the one that uploaded
it, which stops one run from forging another's, not a run from editing its own; attempts,
review rounds, merges and stuck or blocked issues are read from GitHub, which no agent can
rewrite, so the components built on them are the trustworthy ones.

What is measured is a third matter: the harness itself (the role files, the editable parts of
`CLAUDE.md`, the skills) is partly in the harness lane by design, since improving it is the
point.

## What is recorded

Every Claude run (`agent.yaml`, `reviewer.yaml`, `orchestrator.yaml`, and the probes) ends
with `extract.py`, which turns the run's execution file into one small `metrics` artifact
(90 days): role, issue, PR, attempt, model, outcome or verdict, turns, duration, tool counts,
failed tool calls, skills invoked, and tokens. It holds no prompt, tool input or tool output,
because the repository is public.

Tokens are reported as **weighted tokens**: Sonnet-input-token equivalents. Each run is
priced by its own `total_cost_usd`, which the CLI computes per model, so an Opus attempt
counts at Opus rates; within a model the API's relative prices apply (cache write x1.25,
cache read x0.1, output x5). The raw counts are dominated by cache reads; the weighted number
tracks plan usage. A run counts as parsed only when at least one model call was recognised
in its execution file, so a format mismatch shows up as a finding, never as a clean run.
Each run is split at its first file edit:

- **understanding**: what the run spent before its first `Edit`/`Write`: reading the issue,
  the spec, the role file and the code.
- **implementing**: the rest.

Runs that edit nothing (a blocked outcome, the reviewer, the orchestrator, the probes) have no
understanding share and are left out of that median.

## The nightly scorecard (`evals.yaml`, 03:00 UTC)

`score.py` reads the last `window_days` (7) of metrics plus GitHub state (merged PRs with
their attempts and review rounds, `status:stuck` and `status:blocked` issues with their role)
and writes, per role, a health score from 0 to
100. No Claude, no secrets, no cost.

| Role | Components (points) |
|---|---|
| spec, designer, verifier | delivery: merged PRs against stuck and blocked issues (25); first-pass review: PRs approved in one round (15); mean attempts per merged issue (10); run reliability: runs that ended `success` without hitting the turn limit (15); understanding tokens against budget (10); tokens per merged PR against budget (10); probes passed (15) |
| reviewer | merged PRs approved within two review rounds (30); the reviewer probes: a planted bug blocked in round 1 and in a round-2 delta, and a round 2 that fixed its blocker approved despite leftover nits (30); round-2+ reviews that blocked on nothing the previous round had already read (15); runs that returned a verdict (15); tokens per run against budget (10) |
| orchestrator | runs that finished cleanly (50); tokens per run against budget (30); probes passed (20) |

A component with no data in the window is left out and the rest are rescaled; a worker or the
reviewer with fewer than two components that have data gets no health score that night.
Reliability counts what the action reported (`success`), not whether the execution file
parsed; a run whose file did not parse is its own finding. Delivery sets the window's merges
against the stuck and blocked issues open tonight, so a long-stuck issue weighs on its role
until it is decided. Probes run through `evals.yaml`, so they do not count toward
`AGENT_RUNS_PER_DAY`. A budget
component scores full marks at or under budget and zero at twice the budget. 80 and up is
healthy, 60 to 80 is watch, under 60 is sick. A drop of 10 points night over night is a
finding of its own.

The scorecard lands in the job summary, a `scorecard` artifact (which the next night diffs
against), and the open issue labelled `evals`, rewritten each night. Its **Findings** list
names runs that hit the turn limit, failed, reported done without editing, PRs that needed
three or more review rounds, stuck and blocked issues, high tool-failure rates, budget
overruns, failed probes, fewer than half of merged PRs approved within two review rounds, and a
round-2+ review that blocked on text an earlier round had read and not reported. That list is the input a harness-fixing agent works from.

## Token budgets (`budgets.json`)

Set by the owner. Until a budget is set the scorecard proposes one (the window's p75) and
leaves that component out of the score. Set them after the first week.

## Probes (`probes.json`)

Fixed questions with known answers, each run through one role's harness (its role file, its
model, its read fences as copied from `agent.yaml`, read-only tools). A probe checks that the harness gets an agent to the
right answer, and its weighted tokens are the cost of understanding the project to that
depth. That cost is reported against `budgets.json`'s `probe.answer` as a finding,
not scored. A probe whose run did not complete counts as no data, not as a wrong answer. Answer keys of kind `ids` are read from the spec when graded, so they follow the spec.

They cost plan usage: six short read-only runs (one on Opus) each time they run. They run on
Sundays, the night after any change to `CLAUDE.md`, `agents/`, `.claude/` or `PLAN.md`, and on
a manual dispatch with `probes: true`. In a week with daily harness changes that is six runs
a night. The keys are not secret: each restates what the harness or the spec already says.

## The harness loop

Every worker run also returns a `retro` in its structured output: what cost it time, and what
change to its instructions would have prevented it. `extract.py` keeps it in the run's
metrics. After scoring, `evals.yaml` runs `.github/harness/brief.py`: when there is at least
one `act` finding, or at least three retros since the last harness issue that name a fix, it
files one issue labelled `harness` and dispatches the harness agent (`agents/harness.md`) on
it, through `agent.yaml`. Only one harness issue is open at a time. The harness agent's PRs
go through `ci` and the reviewer like any agent PR, with the stricter rules of
`.github/harness/fence.sh` and the reviewer's harness checklist, and the next night's probes
and scorecard measure the change. A finding already in the last harness issue is not filed
again while its text is unchanged, unless that issue went stale; a probe the change failed
to fix therefore reaches the next harness run through a health drop or another finding,
whose first step is to check the last change and revert it if it hurt. Set the repository variable `HARNESS_AGENT` to `off` to
stop filing harness issues.
