#!/usr/bin/env bash
# Mechanical fence for harness PRs: the stricter rules a `harness/` branch meets before the
# reviewer reads it (reviewer.yaml) and again before a retried merge (orchestrator.yaml).
#
# Usage: fence.sh <pr-number>    (GH_TOKEN and GITHUB_REPOSITORY in the environment)
# Prints one reason per failed rule and exits 1, or exits 0 when every rule holds.
#
# The lane itself (which paths) is checked by the callers, as for every role. These are the
# extra rules, because an approved harness PR changes the instructions every later run obeys:
#  1. Size: at most MAX_LINES changed lines and MAX_FILES files.
#  2. CLAUDE.md's owner blocks, between `<!-- owner:begin -->` and `<!-- owner:end -->`
#     (the lanes, the trust boundary, the weakened-properties rule, secrets), are unchanged.
#  3. The PR body has an `## Evidence` section that cites at least one run, PR or issue. A
#     tripwire only: judging the evidence is the reviewer's harness checklist, item 1.
#  4. The PR is tied to a harness issue: its body closes (Closes/Fixes/Resolves) an open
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
N="$1"; R="$GITHUB_REPOSITORY"
MAX_LINES=150; MAX_FILES=5
fail=()

pr=$(gh api "repos/$R/pulls/$N") || { echo "could not read PR #$N"; exit 1; }
base=$(jq -r .base.sha <<<"$pr"); head=$(jq -r .head.sha <<<"$pr")
body=$(jq -r '.body // ""' <<<"$pr")

files=$(gh api "repos/$R/pulls/$N/files?per_page=100" --paginate --slurp | jq '[.[][]]') || { echo "could not list files"; exit 1; }
nfiles=$(jq length <<<"$files")
nlines=$(jq '[.[] | .additions + .deletions] | add // 0' <<<"$files")
[ "$nfiles" -le "$MAX_FILES" ] || fail+=("changes $nfiles files; a harness PR may change at most $MAX_FILES")
[ "$nlines" -le "$MAX_LINES" ] || fail+=("changes $nlines lines; a harness PR may change at most $MAX_LINES")

if jq -e '.[] | select(.filename == "CLAUDE.md" or .previous_filename == "CLAUDE.md")' <<<"$files" >/dev/null; then
  blocks() {  # the owner blocks of CLAUDE.md at a commit, markers included
    gh api "repos/$R/contents/CLAUDE.md?ref=$1" -H "Accept: application/vnd.github.raw" 2>/dev/null |
      awk '/<!-- owner:begin -->/{on=1} on{print} /<!-- owner:end -->/{on=0}'
  }
  b=$(blocks "$base"); h=$(blocks "$head")
  if [ -z "$b" ]; then fail+=("CLAUDE.md on the base has no owner blocks; refusing to judge a change to it")
  elif [ "$b" != "$h" ]; then fail+=("changes an owner block in CLAUDE.md (between owner:begin and owner:end)"); fi
fi

ev=$(awk '/^## /{on=(tolower($0) ~ /^## +evidence/)} on' <<<"$body")
if ! grep -qE '(#[0-9]+|actions/runs/[0-9]+|\brun [0-9]{6,})' <<<"$ev"; then
  fail+=("the PR body has no '## Evidence' section citing a run, PR or issue")
fi

issue=$(grep -oiE '\b(close[sd]?|fix(e[sd])?|resolve[sd]?):? +#[0-9]+' <<<"$body" | head -n1 | grep -oE '[0-9]+$' || true)
branch=$(jq -r .head.ref <<<"$pr")
if [ -z "$issue" ]; then
  fail+=("the PR body names no harness issue with Closes, Fixes or Resolves #<issue>")
else
  meta=$(gh api "repos/$R/issues/$issue" --jq '"\(.state)|\(.user.login)|\([.labels[].name] | index("harness") != null)|\(.pull_request != null)"' 2>/dev/null || echo "error|||")
  IFS='|' read -r st author labelled ispr <<<"$meta"
  # Who added the `harness` label, every time it was added. One actor, github-actions[bot].
  actors=$(gh api "repos/$R/issues/$issue/timeline?per_page=100" --paginate --slurp 2>/dev/null \
    | jq -r '[.[][] | select(.event == "labeled" and .label.name == "harness") | .actor.login] | unique | join(",")' 2>/dev/null || echo error)
  if [ "$st" != open ] || [ "$author" != "github-actions[bot]" ] || [ "$labelled" != true ] || [ "$ispr" = true ] \
     || [ "$actors" != "github-actions[bot]" ]; then
    fail+=("#$issue is not an open harness issue filed by evals.yaml (state $st, author $author, harness label $labelled, labelled by '${actors}')")
  fi
  case "$branch" in
    "harness/$issue-"*) ;;
    *) fail+=("branch '$branch' is not harness/$issue-<slug>") ;;
  esac
fi

if [ "${#fail[@]}" -gt 0 ]; then printf '%s\n' "${fail[@]}"; exit 1; fi
echo "harness fence: $nfiles files, $nlines lines, owner blocks unchanged, evidence cited"
