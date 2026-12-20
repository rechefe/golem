#!/usr/bin/env bash
# Mechanical fence for harness PRs: the stricter rules a `harness/` branch meets before the
# reviewer reads it (reviewer.yaml) and again before a retried merge (orchestrator.yaml).
#
# Usage: fence.sh <pr-number>       (GH_TOKEN and GITHUB_REPOSITORY in the environment)
#        fence.sh --issue <number>  rule 4's issue check alone, for evals.yaml before it
#                                   dispatches the harness agent on an issue
# Prints one reason per failed rule and exits 1, or exits 0 when every rule holds.
#
# The lane itself (which paths) is checked by the callers, as for every role. These are the
# extra rules, because an approved harness PR changes the instructions every later run obeys:
#  1. Size: at most MAX_LINES changed lines and MAX_FILES files.
#  2. Owner blocks, between `<!-- owner:begin -->` and `<!-- owner:end -->`, and the heading
#     above each, are unchanged
#     in every changed file that has them at the merge base (CLAUDE.md's role pointer, lanes,
#     spec rule, working rules, trust boundary and secrets; agents/orchestrator.md's harness
#     carve-out; the spec, designer and verifier role files' Lane line). Text inserted between a heading and its block is not fenced here: the
#     reviewer reads every edited file whole (agents/reviewer.md, harness checklist).
#     A file that cannot be fetched at either commit fails the check.
#  3. The PR body has an `## Evidence` section that cites at least one run, PR or issue. A
#     tripwire only: judging the evidence is the reviewer's harness checklist, item 1.
#  4. The PR is tied to a harness issue: its body says `Closes #<n>` for an open
#     issue that `evals.yaml` filed as a harness issue, and its branch is
#     `harness/<that issue>-...`. "Filed as a harness issue" is read from what no agent can
#     forge: the issue's author is github-actions[bot] and every event that added its
#     `harness` label was made by github-actions[bot]. Labels themselves are agent-writable
#     (claude[bot] can label issues), so the label alone proves nothing; who added it does.
#     Limit, stated plainly: this ties the PR to an open harness issue, not to the run
#     dispatched on it. A worker run that read the live harness issue's number could still
#     push `harness/<n>-...` while it is open (at most three days). The reviewer's harness
#     checklist is what stands behind that, as the reviewer's lane check does for the other
#     prefixes (PLAN.md, "Lanes").
set -uo pipefail
R="$GITHUB_REPOSITORY"
MAX_LINES=150; MAX_FILES=5
fail=()

# Rule 4's issue half: an open issue that evals.yaml filed as a harness issue. Labels are
# agent-writable, so only the author and the actor of every `harness` label event count.
issue_check() {
  local issue="$1" meta st author labelled ispr actors
  meta=$(gh api "repos/$R/issues/$issue" --jq '"\(.state)|\(.user.login)|\([.labels[].name] | index("harness") != null)|\(.pull_request != null)"' 2>/dev/null || echo "error|||")
  IFS='|' read -r st author labelled ispr <<<"$meta"
  actors=$(gh api "repos/$R/issues/$issue/timeline?per_page=100" --paginate --slurp 2>/dev/null \
    | jq -r '[.[][] | select(.event == "labeled" and .label.name == "harness") | .actor.login] | unique | join(",")' 2>/dev/null || echo error)
  if [ "$st" != open ] || [ "$author" != "github-actions[bot]" ] || [ "$labelled" != true ] || [ "$ispr" = true ] \
     || [ "$actors" != "github-actions[bot]" ]; then
    echo "#$issue is not an open harness issue filed by evals.yaml (state $st, author $author, harness label $labelled, labelled by '${actors}')"
    return 1
  fi
}
if [ "${1:-}" = --issue ]; then issue_check "$2"; exit; fi
N="$1"

pr=$(gh api "repos/$R/pulls/$N") || { echo "could not read PR #$N"; exit 1; }
base=$(jq -r .base.sha <<<"$pr"); head=$(jq -r .head.sha <<<"$pr")
body=$(jq -r '.body // ""' <<<"$pr"); branch=$(jq -r .head.ref <<<"$pr")

files=$(gh api "repos/$R/pulls/$N/files?per_page=100" --paginate --slurp | jq '[.[][]]') || { echo "could not list files"; exit 1; }
nfiles=$(jq length <<<"$files")
nlines=$(jq '[.[] | .additions + .deletions] | add // 0' <<<"$files")
[ "$nfiles" -le "$MAX_FILES" ] || fail+=("changes $nfiles files; a harness PR may change at most $MAX_FILES")
[ "$nlines" -le "$MAX_LINES" ] || fail+=("changes $nlines lines; a harness PR may change at most $MAX_LINES")

# Rule 2, against the merge base rather than the base branch's tip: an owner edit to main
# after the branch point is not this PR's change.
mb=$(gh api "repos/$R/compare/$base...$head" --jq .merge_base_commit.sha 2>/dev/null) || mb=""
[ -n "$mb" ] || { fail+=("could not find the merge base"); mb=$base; }
blocks() {  # the owner blocks of a file at a commit, markers included, each with the heading above it
  # A file absent at that commit (added or deleted by the PR) has no blocks; any other
  # failure to fetch it fails, so a 502 cannot read as "no blocks".
  local raw errf; errf=$(mktemp)
  if ! raw=$(gh api "repos/$R/contents/$2?ref=$1" -H "Accept: application/vnd.github.raw" 2>"$errf"); then
    grep -q "HTTP 404" "$errf" || { rm -f "$errf"; return 1; }
    raw=""
  fi
  rm -f "$errf"
  awk '/^#+ /{h=$0} /^<!-- owner:begin -->$/{on=1; print "[under] " h} on{print} /^<!-- owner:end -->$/{on=0}' <<<"$raw"
}
while IFS= read -r f; do
  [ -n "$f" ] || continue
  if ! b=$(blocks "$mb" "$f") || ! h=$(blocks "$head" "$f"); then
    fail+=("could not read $f to check its owner blocks"); continue
  fi
  if [ "$f" = CLAUDE.md ] && [ -z "$b" ]; then fail+=("CLAUDE.md at the merge base has no owner blocks; refusing to judge a change to it")
  elif [ "$b" != "$h" ]; then fail+=("changes an owner block in $f (between owner:begin and owner:end)"); fi
done < <(jq -r '.[] | .filename, (.previous_filename // empty)' <<<"$files" | sort -u)

# Rule 3.
# The PR's own `Closes #<n>` does not count as evidence.
ev=$(awk '/^## /{on=(tolower($0) ~ /^## +evidence/); next} on' <<<"$body" | sed -E 's/\b[Cc]loses #[0-9]+//g')
if ! grep -qE '(#[0-9]+|actions/runs/[0-9]+|\brun [0-9]{6,})' <<<"$ev"; then
  fail+=("the PR body has no '## Evidence' section citing a run, PR or issue")
fi

# Rule 4.
# `Closes` only: the rework loop (reviewer.yaml, rework.yaml) finds the issue by that word, and
# a PR it cannot trace back could never be sent back to the agent.
issue=$(grep -oiE '\bcloses #[0-9]+' <<<"$body" | head -n1 | grep -oE '[0-9]+$' || true)
if [ -z "$issue" ]; then
  fail+=("the PR body has no 'Closes #<issue>' line naming its harness issue")
else
  why=$(issue_check "$issue") || fail+=("$why")
  case "$branch" in
    "harness/$issue-"*) ;;
    *) fail+=("branch '$branch' is not harness/$issue-<slug>") ;;
  esac
fi

if [ "${#fail[@]}" -gt 0 ]; then printf '%s\n' "${fail[@]}"; exit 1; fi
echo "harness fence: $nfiles files, $nlines lines, owner blocks unchanged, evidence cited"
