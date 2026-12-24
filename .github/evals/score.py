#!/usr/bin/env python3
"""Nightly agent health scorecard.

Usage:
  score.py --metrics DIR --facts facts.json --budgets budgets.json --probes probes.json
           [--prev prev/scorecard.json] --out-json scorecard.json --out-md scorecard.md

Inputs:
  DIR         every metrics record (extract.py output) found under it, any depth
  facts.json  GitHub state gathered by evals.yaml: {"since", "now", "merged_prs": [{number,
              head, merged_at, issue, attempts, rounds}], "stuck": [{number, role}],
              "blocked": [{number, role}], "gather_errors"}
  --prev      last night's scorecard, for the deltas

No network and no Claude: everything is computed from the files given, so the score is
deterministic and costs nothing to run.
"""
import argparse
import glob
import json
import os
import re
import statistics
import subprocess

WORKERS = ("spec", "designer", "verifier", "harness")
ROLES = WORKERS + ("reviewer", "orchestrator")

# Points per component. A component with no data is left out and the rest are rescaled, so
# a role with no merged PR this week is scored on what it did do, not given zero.
WEIGHTS = {
    "worker": {"delivery": 25, "first_pass": 15, "attempts": 10, "reliability": 15,
               "understand": 10, "implement": 10, "probes": 15},
    # The reviewer is judged on both halves of its job: it converges (a right PR is approved
    # within two rounds, and from round 2 it blocks only on the delta) and it still catches
    # real bugs (the reviewer probes plant one). Review rounds alone cannot tell a careless
    # author from an over-strict reviewer, so the probes carry as much weight as convergence.
    "reviewer": {"reliability": 15, "tokens": 10, "convergence": 30, "discipline": 15, "probes": 30},
    "orchestrator": {"reliability": 50, "tokens": 30, "probes": 20},
}


def load_records(root):
    recs = []
    for path in glob.glob(os.path.join(root, "**", "*.json"), recursive=True):
        try:
            with open(path, encoding="utf-8") as f:
                r = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        if not (isinstance(r, dict) and r.get("schema") == 1):
            continue
        # evals.yaml unpacks each artifact into `<run_id>-<artifact name>/`. A record that
        # names another run was not written by the run that uploaded it: drop it.
        top = os.path.relpath(path, root).split(os.sep)[0]
        m = re.match(r"^(\d+)-", top)
        if m and r.get("run_id") != int(m.group(1)):
            continue
        recs.append(r)
    # One record per (run, attempt, probe): a re-download must not count twice.
    seen, out = set(), []
    for r in recs:
        key = (r.get("run_id"), r.get("run_attempt"), r.get("probe"), r.get("workflow"))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def median(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def p75(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return xs[min(len(xs) - 1, int(round(0.75 * (len(xs) - 1))))]


def budget_score(value, budget):
    """1.0 at or under budget, 0.0 at twice the budget or more, linear between."""
    if value is None or not budget:
        return None
    r = value / budget
    return max(0.0, min(1.0, 2.0 - r))


def clip01(x):
    return None if x is None else max(0.0, min(1.0, x))


def health(components, weights, min_components=2):
    got = {k: v for k, v in components.items() if v is not None and k in weights}
    total_w = sum(weights[k] for k in got)
    # For a worker or the reviewer, one component alone is not a health score: report none
    # rather than a misleading 100. The orchestrator has few components, one of them a budget
    # the owner sets later, so for it reliability alone is a score until then.
    if not total_w or len(got) < min_components:
        return None
    return round(100 * sum(weights[k] * v for k, v in got.items()) / total_w)


def round_budget(x):
    if not x or x <= 0:
        return None
    mag = 10 ** max(0, len(str(int(x))) - 2)
    return int((int(x) // mag + 1) * mag)


def issue_from_body(body):
    m = re.search(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+#(\d+)", body or "", re.I)
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------------------------- probes

def git_show(ref, path):
    try:
        return subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True,
                              check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None



def live_ids(text, pattern):
    """IDs of live requirements: `### <ID>` headings, minus any marked Withdrawn or under a
    `## Withdrawn` section (spec/README.md: withdrawn IDs stay in the file). Falls back to
    every match when the file has no such headings."""
    live, withdrawn = set(), False
    for line in text.splitlines():
        if re.match(r"##\s", line):
            withdrawn = "withdrawn" in line.lower()
        m = re.match(r"#{3,4}\s+(" + pattern + r")\b", line)
        if m and not withdrawn and "withdrawn" not in line.lower():
            live.add(m.group(1))
    return live or set(re.findall(pattern, text))

def grade_probe(probe, answer):
    """Return (passed, notes)."""
    items = [str(a).strip() for a in (answer or []) if str(a).strip()]
    low = [a.lower() for a in items]
    g = probe["grade"]
    notes = []
    if not items:
        return False, ["no answer"]
    if g["kind"] == "contains":
        missing = [r for r in g["required"] if not any(r.lower() in a for a in low)]
        if missing:
            notes.append("missing " + ", ".join(missing))
        # Forbidden only as what an item *is*, not anywhere in it: "not formal/" is right.
        bare = [a.strip("`*_ -").split()[0] if a.strip("`*_ -") else "" for a in low]
        bad = [f for f in g.get("forbidden", []) if any(b.strip("`").startswith(f.lower()) for b in bare)]
        if bad:
            notes.append("wrongly included " + ", ".join(bad))
        return not notes, notes
    if g["kind"] == "list_in_file":
        # The first `count` numbered entries under a heading, read from the file when graded,
        # so the key follows the file. An answer item matches an entry when it names one of
        # the entry's issue numbers exactly, or two of its distinctive words.
        text = git_show(g.get("ref", "HEAD"), g["file"]) or ""
        sec = text.split(g["heading"], 1)[1] if g["heading"] in text else ""
        sec = re.split(r"\n#{1,6} ", sec, maxsplit=1)[0]
        entries = re.findall(r"^\s*\d+\.\s+(.*)$", sec, re.M)[: g.get("count", 3)]
        if not entries:
            return None, ["answer key is empty: no numbered list under " + g["heading"]]
        stop = {"then", "that", "with", "which", "issue", "issues", "their", "whatever",
                "designer", "verifier", "spec", "the", "and", "for", "into", "rewrites"}

        def hit(entry, item):
            # The entry's first issue number is the one it is about; later ones are context.
            refs = set(re.findall(r"#\d+\b", entry)[:1])
            if any(re.search(re.escape(r) + r"\b", item) for r in refs):
                return True
            words = {w for w in re.findall(r"[a-z0-9]{3,}", entry.lower()) if w not in stop}
            return len(words & set(re.findall(r"[a-z0-9]{3,}", item))) >= 2

        pos = []
        for k, e in enumerate(entries):
            where = next((i for i, a in enumerate(low) if hit(e, a)), None)
            if where is None:
                notes.append(f"missing entry {k + 1}")
            pos.append(where)
        if not notes and pos != sorted(pos):
            notes.append("wrong order")
        return not notes, notes
    if g["kind"] == "ids":
        text = git_show(g.get("ref", "HEAD"), g["file"])
        if text is None:
            text = git_show("HEAD", g["file"]) or ""
            notes.append(f"graded against HEAD: {g.get('ref')} was not available")
        key = live_ids(text, g["pattern"])
        got = set(re.findall(g["pattern"], " ".join(items)))
        if not key:
            return None, ["answer key is empty: pattern matched nothing"]
        bad = []
        if key - got:
            bad.append("missing " + ", ".join(sorted(key - got)))
        if got - key:
            bad.append("extra " + ", ".join(sorted(got - key)))
        return not bad, bad + notes
    return False, [f"unknown grader {g['kind']}"]


# ---------------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--metrics", required=True)
    ap.add_argument("--facts", required=True)
    ap.add_argument("--budgets", required=True)
    ap.add_argument("--probes", required=True)
    ap.add_argument("--prev")
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--out-md", required=True)
    a = ap.parse_args()

    with open(a.facts) as f:
        facts = json.load(f)
    with open(a.budgets) as f:
        budgets = json.load(f)
    with open(a.probes) as f:
        probes = {p["id"]: p for p in json.load(f)["probes"]}
    prev = {}
    if a.prev and os.path.exists(a.prev):
        try:
            with open(a.prev) as f:
                prev = json.load(f)
        except (OSError, json.JSONDecodeError):
            prev = {}

    since = facts.get("since", "")
    recs = [r for r in load_records(a.metrics) if (r.get("recorded_at") or "") >= since]
    runs = [r for r in recs if r.get("workflow") == "agent"]
    reviews = [r for r in recs if r.get("workflow") == "reviewer"]
    orch = [r for r in recs if r.get("workflow") == "orchestrator"]
    probe_runs = [r for r in recs if r.get("workflow") == "probe"]

    role_of_issue = {}
    for r in runs:
        if r.get("issue") and r.get("role"):
            role_of_issue[r["issue"]] = r["role"]

    findings = []   # (severity, role, text); severity 2 = act, 1 = watch
    rb = budgets.get("roles", {})
    hb = budgets.get("health", {"healthy": 80, "watch": 60})
    out = {"since": since, "now": facts.get("now"), "roles": {}, "probes": {},
           "proposed_budgets": {}, "skills": {}}

    # Probes: latest run of each probe in the window.
    # A probe whose run did not complete (no result, an error, a timeout) asked nothing: it is
    # missing data, not a wrong answer. Grade each probe's latest completed run, and report
    # one that has none as telemetry, outside the score.
    def completed(r):
        # The answer comes from the action's structured output, not the execution file, so a
        # run whose file did not parse but that answered is complete.
        return r.get("conclusion") == "success" and bool(r.get("structured_output"))
    latest, latest_any = {}, {}
    for r in sorted(probe_runs, key=lambda r: r.get("recorded_at") or ""):
        if r.get("probe") in probes:
            latest_any[r["probe"]] = r
            if completed(r):
                latest[r["probe"]] = r
    for pid, r in latest_any.items():
        role = probes[pid]["role"]
        if pid not in latest:
            out["probes"][pid] = {"role": role, "passed": None, "notes": ["the probe run did not complete"],
                                  "tokens_weighted": None, "turns": r.get("turns"), "at": r.get("recorded_at")}
            findings.append((1, role, f"probe `{pid}` did not complete (run {r.get('run_id')}, {r.get('conclusion') or 'no result'})"))
            continue
        r = latest[pid]
        passed, notes = grade_probe(probes[pid], r.get("answer"))
        if passed is None:
            # The key could not be read: a broken probe, not a wrong answer. Out of the score.
            out["probes"][pid] = {"role": role, "passed": None, "notes": notes,
                                  "tokens_weighted": r.get("weighted_tokens"), "turns": r.get("turns"),
                                  "at": r.get("recorded_at")}
            findings.append((1, role, f"probe `{pid}` could not be graded: {'; '.join(notes)}"))
            continue
        out["probes"][pid] = {"role": role, "passed": passed, "notes": notes,
                              "tokens_weighted": r.get("weighted_tokens"),
                              "turns": r.get("turns"), "at": r.get("recorded_at")}
        if not passed:
            findings.append((2, role, f"probe `{pid}` failed: {'; '.join(notes)}"))
    pb = (budgets.get("probe") or {}).get("answer")
    probe_tokens = [p["tokens_weighted"] for p in out["probes"].values() if p["tokens_weighted"]]
    if pb:
        for pid, p in out["probes"].items():
            if p["tokens_weighted"] and p["tokens_weighted"] > pb:
                findings.append((1, p["role"], f"probe `{pid}` took {p['tokens_weighted']:,} weighted tokens to answer (budget {pb:,})"))
    elif probe_tokens:
        out["proposed_budgets"]["probe.answer"] = round_budget(p75(probe_tokens))

    # Workers.
    merged = facts.get("merged_prs", [])

    def issues(key):
        # Issue numbers (old facts) or {number, role} objects (evals.yaml); GitHub's own
        # record of the role wins over the one inferred from metrics.
        out = set()
        for x in facts.get(key, []):
            if isinstance(x, dict):
                if x.get("role"):
                    role_of_issue[x["number"]] = x["role"]
                out.add(x["number"])
            else:
                out.add(x)
        return out
    stuck, blocked = issues("stuck"), issues("blocked")
    blocked -= stuck   # an issue carrying both labels counts once
    for role in WORKERS:
        rr = [r for r in runs if r.get("role") == role]
        # The spec batch (`spec-provisional` -> main) is spec's work too.
        prs = [p for p in merged if (p.get("head") or "").split("/")[0] == role
               or (role == "spec" and p.get("head") == "spec-provisional")]
        pr_issue = {p["number"]: p.get("issue") or issue_from_body(p.get("body")) for p in prs}
        n_stuck = sum(1 for i in stuck if role_of_issue.get(i) == role)
        n_blocked = sum(1 for i in blocked if role_of_issue.get(i) == role)

        denom = len(prs) + n_stuck + n_blocked
        delivery = len(prs) / denom if denom else None

        rounds, round_pr = [], []
        for p in prs:
            n = p.get("rounds") or sum(1 for v in reviews if v.get("pr") == p["number"] and v.get("verdict"))
            if n:
                rounds.append(n)
                round_pr.append(p)
        first_pass = (sum(1 for n in rounds if n == 1) / len(rounds)) if rounds else None

        att = []
        for p in prs:
            i = pr_issue.get(p["number"])
            ns = [r.get("attempt") for r in rr if i is not None and r.get("issue") == i and r.get("attempt")]
            if p.get("attempts"):
                ns.append(p["attempts"])
            if ns:
                att.append(max(ns))
        mean_att = statistics.mean(att) if att else None
        attempts = clip01(1 - (mean_att - 1) / 2) if mean_att else None

        good = [r for r in rr if r.get("conclusion") == "success"
                and not r.get("max_turns_hit")]
        reliability = len(good) / len(rr) if rr else None

        # Only runs that edited something have a "before the first edit": a blocked or
        # read-only run would put its whole total in, and charge a role for reporting a wall.
        und = [r.get("understand_weighted") for r in rr
               if r.get("parsed") and r.get("first_edit_call") and r.get("understand_weighted")]
        per_pr = []
        for p in prs:
            i = pr_issue.get(p["number"])
            if i is None:
                continue
            spent = sum(r.get("weighted_tokens") or 0 for r in rr if r.get("issue") == i)
            if spent:
                per_pr.append(spent)
        b = rb.get(role, {})
        understand = budget_score(median(und), b.get("understand"))
        implement = budget_score(median(per_pr), b.get("implement"))
        if not b.get("understand") and und:
            out["proposed_budgets"][f"roles.{role}.understand"] = round_budget(p75(und))
        if not b.get("implement") and per_pr:
            out["proposed_budgets"][f"roles.{role}.implement"] = round_budget(p75(per_pr))

        rp = [p for p in out["probes"].values() if p["role"] == role and p["passed"] is not None]
        probes_c = (sum(1 for p in rp if p["passed"]) / len(rp)) if rp else None

        comps = {"delivery": delivery, "first_pass": first_pass, "attempts": attempts,
                 "reliability": reliability, "understand": understand,
                 "implement": implement, "probes": probes_c}
        score = health(comps, WEIGHTS["worker"])
        tool_calls = sum(r.get("tool_calls") or 0 for r in rr)
        tool_errors = sum(r.get("tool_errors") or 0 for r in rr)
        out["roles"][role] = {
            "health": score, "components": comps, "runs": len(rr), "merged": len(prs),
            "stuck": n_stuck, "blocked": n_blocked, "mean_rounds": statistics.mean(rounds) if rounds else None,
            "mean_attempts": mean_att, "median_understand": median(und),
            "median_per_pr": median(per_pr), "tool_error_rate": (tool_errors / tool_calls) if tool_calls else None,
            "weighted_total": sum(r.get("weighted_tokens") or 0 for r in rr),
        }

        for r in rr:
            where = f"issue #{r.get('issue')}" if r.get("issue") else "a run"
            if not r.get("parsed"):
                findings.append((1, role, f"run {r.get('run_id')} on {where} left no Claude result (setup failed, or the run was cut off)"))
            elif r.get("max_turns_hit"):
                findings.append((2, role, f"run {r.get('run_id')} on {where} hit the turn limit"))
            elif r.get("conclusion") and r.get("conclusion") != "success":
                findings.append((1, role, f"run {r.get('run_id')} on {where} ended `{r.get('conclusion')}`"))
            if r.get("first_edit_call") is None and r.get("parsed") and r.get("outcome") == "done":
                findings.append((1, role, f"run {r.get('run_id')} on {where} reported done without editing a file"))
        for p, n in zip(round_pr, rounds):
            if n >= 3:
                findings.append((1, role, f"PR #{p['number']} needed {n} review rounds"))
        for i in sorted(stuck):
            if role_of_issue.get(i) == role:
                findings.append((2, role, f"issue #{i} is stuck after 3 attempts"))
        for i in sorted(blocked):
            if role_of_issue.get(i) == role:
                findings.append((1, role, f"issue #{i} is blocked"))
        if out["roles"][role]["tool_error_rate"] and out["roles"][role]["tool_error_rate"] > 0.15 and tool_calls >= 20:
            findings.append((1, role, f"{out['roles'][role]['tool_error_rate']:.0%} of tool calls failed"))
        if b.get("understand") and median(und) and median(und) > b["understand"]:
            findings.append((1, role, f"median run spends {int(median(und)):,} weighted tokens before its first edit (budget {b['understand']:,})"))
        if b.get("implement") and median(per_pr) and median(per_pr) > b["implement"]:
            findings.append((1, role, f"median merged PR cost {int(median(per_pr)):,} weighted tokens (budget {b['implement']:,})"))

    # Reviewer and orchestrator.
    for role, rr in (("reviewer", reviews), ("orchestrator", orch)):
        if role == "reviewer":
            good = [r for r in rr if r.get("verdict") in ("approve", "request_changes")]
        else:
            good = [r for r in rr if r.get("conclusion") == "success" and not r.get("max_turns_hit")]
        reliability = len(good) / len(rr) if rr else None
        tok = [r.get("weighted_tokens") for r in rr if r.get("parsed")]
        b = rb.get(role, {}).get("run")
        tokens = budget_score(median(tok), b)
        if not b and tok:
            out["proposed_budgets"][f"roles.{role}.run"] = round_budget(p75(tok))
        rp = [p for p in out["probes"].values() if p["role"] == role and p["passed"] is not None]
        comps = {"reliability": reliability, "tokens": tokens,
                 "probes": (sum(1 for p in rp if p["passed"]) / len(rp)) if rp else None}
        if role == "reviewer":
            # Convergence: merged agent PRs (any worker role, or the spec batch) approved within
            # two review rounds. Owner PRs are left out: the owner, not the loop, paces them.
            agent_prs = [p for p in merged if (p.get("head") or "").split("/")[0] in WORKERS
                         or p.get("head") == "spec-provisional"]
            rr_n = [p.get("rounds") or sum(1 for v in rr if v.get("pr") == p["number"] and v.get("verdict"))
                    for p in agent_prs]
            rr_n = [n for n in rr_n if n]
            comps["convergence"] = (sum(1 for n in rr_n if n <= 2) / len(rr_n)) if rr_n else None
            # Discipline: reviews in round 2 or later that blocked on nothing the previous
            # round had already read and not reported (agents/reviewer.md, "Rounds"). The round
            # is counted by reviewer.yaml; late_blocking is the reviewer's own report, so this
            # is the one self-reported judgement component, weighted below convergence and the
            # probes, which are measured, not told.
            # A round-2+ review that left the field out counts as a miss, not a pass.
            late = [r for r in rr if (r.get("round") or 0) >= 2 and r.get("verdict")]
            comps["discipline"] = (sum(1 for r in late if r.get("late_blocking") == 0) / len(late)) if late else None
            if rr_n and comps["convergence"] < 0.5:
                slow = sum(1 for n in rr_n if n > 2)
                findings.append((1, role, f"{slow} of {len(rr_n)} merged PRs needed more than two review rounds"))
            for r in late:
                if r.get("late_blocking"):
                    findings.append((1, role, f"round {r['round']} on PR #{r.get('pr')} blocked on {r['late_blocking']} finding(s) the previous round had read and not reported"))
        out["roles"][role] = {"health": health(comps, WEIGHTS[role], min_components=1 if role == "orchestrator" else 2), "components": comps,
                              "runs": len(rr), "median_run": median(tok),
                              "weighted_total": sum(t or 0 for t in tok)}
        for r in rr:
            if r not in good:
                what = f"PR #{r.get('pr')}" if r.get("pr") else "a run"
                if not r.get("parsed"):
                    findings.append((1, role, f"run {r.get('run_id')} on {what} left no Claude result (setup failed, or the run was cut off)"))
                else:
                    findings.append((2, role, f"run {r.get('run_id')} on {what} ended without a usable result"))
        if b and median(tok) and median(tok) > b:
            findings.append((1, role, f"median run {int(median(tok)):,} weighted tokens (budget {b:,})"))
        if role == "reviewer":
            appr = sum(1 for r in rr if r.get("verdict") == "approve")
            out["roles"][role]["approve_rate"] = appr / len(good) if good else None

    # Skills: how often each was invoked, and by which role.
    for r in runs + reviews + orch + probe_runs:
        for s, n in (r.get("skills") or {}).items():
            e = out["skills"].setdefault(s, {"calls": 0, "runs": 0, "roles": []})
            e["calls"] += n
            e["runs"] += 1
            if r.get("role") and r["role"] not in e["roles"]:
                e["roles"].append(r["role"])

    # Regressions against last night. A score is only comparable with one built from the same
    # components: when a component gains or loses its data (a role's first PR of the week
    # merges, its last one ages out), the delta is shown but is not a finding.
    for role, cur in out["roles"].items():
        cur["present"] = sorted(k for k, v in cur["components"].items() if v is not None)
        pr = (prev.get("roles") or {}).get(role) or {}
        before = pr.get("health")
        cur["delta"] = (cur["health"] - before) if (cur["health"] is not None and before is not None) else None
        same = pr.get("present") == cur["present"]
        if cur["delta"] is not None and cur["delta"] <= -10 and same:
            findings.append((2, role, f"health fell {-cur['delta']} points since the last scorecard"))
        if cur["health"] is not None:
            cur["band"] = "healthy" if cur["health"] >= hb["healthy"] else ("watch" if cur["health"] >= hb["watch"] else "sick")

    # GitHub calls that failed while gathering (a rate limit, most likely): the attempts and
    # review rounds behind tonight's scores are then incomplete, and the scorecard says so.
    out["gather_errors"] = int(facts.get("gather_errors") or 0)
    findings.sort(key=lambda f: (-f[0], ROLES.index(f[1]) if f[1] in ROLES else 9, f[2]))
    out["findings"] = [{"severity": s, "role": r, "text": t} for s, r, t in findings]
    out["records"] = len(recs)

    with open(a.out_json, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    with open(a.out_md, "w") as f:
        f.write(render(out, budgets))


def fmt_tok(x):
    if x is None:
        return "–"
    return f"{x / 1000:,.0f}k" if x >= 1000 else str(int(x))


def fmt_pct(x):
    return "–" if x is None else f"{x:.0%}"


def render(out, budgets):
    L = []
    L.append(f"# Agent health, {(out.get('now') or '')[:10]}")
    L.append("")
    L.append(f"Window: since {out['since'][:10]}, {out['records']} run records. "
             "Weighted tokens are input-token equivalents (cache read x0.1, cache write x1.25, output x5). "
             "Written nightly by `evals.yaml`; method in `.github/evals/README.md`.")
    L.append("")
    if out.get("gather_errors"):
        L.append(f"**{out['gather_errors']} GitHub calls failed while gathering tonight's data, so "
                 "attempts and review rounds may be undercounted.**")
        L.append("")
    L.append("| Role | Health | Δ | Runs | Merged | 1st-pass review | Mean attempts | Median before 1st edit | Median per merged PR | Probes |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for role in ROLES:
        r = out["roles"].get(role)
        if not r:
            continue
        h = "–" if r["health"] is None else f"{r['health']} ({r.get('band')})"
        d = "–" if r.get("delta") is None else f"{r['delta']:+d}"
        if role in WORKERS:
            pr = [p for p in out["probes"].values() if p["role"] == role and p["passed"] is not None]
            probes = f"{sum(p['passed'] for p in pr)}/{len(pr)}" if pr else "–"
            ma = "–" if r["mean_attempts"] is None else f"{r['mean_attempts']:.1f}"
            L.append(f"| {role} | {h} | {d} | {r['runs']} | {r['merged']} | {fmt_pct(r['components']['first_pass'])} | {ma} | {fmt_tok(r['median_understand'])} | {fmt_tok(r['median_per_pr'])} | {probes} |")
        else:
            L.append(f"| {role} | {h} | {d} | {r['runs']} | – | – | – | – | {fmt_tok(r.get('median_run'))} per run | – |")
    L.append("")
    if out["findings"]:
        L.append("## Findings")
        L.append("")
        for f in out["findings"][:40]:
            mark = "**act**" if f["severity"] == 2 else "watch"
            L.append(f"- {mark} · {f['role']}: {f['text']}")
        if len(out["findings"]) > 40:
            L.append(f"- … and {len(out['findings']) - 40} more in `scorecard.json`")
        L.append("")
    if out["probes"]:
        L.append("## Probes")
        L.append("")
        L.append("| Probe | Role | Result | Weighted tokens to answer | Turns |")
        L.append("|---|---|---|---|---|")
        for pid, p in sorted(out["probes"].items()):
            res = ("no result" if p["passed"] is None else "pass" if p["passed"] else "fail") \
                + (": " + "; ".join(p["notes"]) if p["notes"] else "")
            L.append(f"| `{pid}` | {p['role']} | {res} | {fmt_tok(p['tokens_weighted'])} | {p['turns'] or '–'} |")
        L.append("")
    if out["proposed_budgets"]:
        L.append("## Budgets not set yet")
        L.append("")
        L.append("The token part of the health score is left out until these are set in "
                 "`.github/evals/budgets.json`. Proposed, from the p75 of this window:")
        L.append("")
        for k, v in sorted(out["proposed_budgets"].items()):
            if v:
                L.append(f"- `{k}`: {v:,}")
        L.append("")
    if out["skills"]:
        L.append("## Skills used")
        L.append("")
        for s, e in sorted(out["skills"].items(), key=lambda kv: -kv[1]["calls"]):
            L.append(f"- `{s}`: {e['calls']} calls in {e['runs']} runs ({', '.join(e['roles'])})")
        L.append("")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
