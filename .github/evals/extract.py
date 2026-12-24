#!/usr/bin/env python3
"""Turn one Claude run's execution file into a small metrics record.

Usage: extract.py <execution_file> <out.json>

Context comes from the environment (all optional):
  EVAL_WORKFLOW  agent | reviewer | orchestrator | probe
  EVAL_ROLE      spec | designer | verifier | reviewer | orchestrator
  EVAL_ISSUE, EVAL_PR, EVAL_ATTEMPT, EVAL_MODEL
  EVAL_CONCLUSION  the action's `conclusion` output
  EVAL_RESULT      the action's `structured_output` (JSON)
  EVAL_ROUND       reviewer only: the review round, counted by reviewer.yaml
  EVAL_PROBE       probe id, for probe runs
  GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, GITHUB_REPOSITORY

The record holds counts and numbers only: no prompt, no tool output, and of tool inputs only
the name of a skill invoked, so it is safe to upload as an artifact on this public repository. The one free-text field is a
reviewer's `summary`, which it already posts on the PR, and a probe's answer, which is
graded later, and a worker's `retro` (two sentences about its instructions), which the
harness agent reads. `show_full_output` stays off for the same reason.

Never fails the job: a missing or unreadable file yields a record with `"parsed": false`.
"""
import json
import os
import re
import sys
import time

# Tools whose first call marks the end of "understanding" and the start of "implementing".
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

# Weighted tokens are Sonnet-input-token equivalents, so runs on different models compare.
# Within one model the API's relative prices apply (cache write 1.25x, cache read 0.1x,
# output 5x of its input price). Across models the run's own `total_cost_usd`, which the CLI
# prices per model, sets the scale: weighted = cost / Sonnet's input price. Only when a run
# reports no cost does MODEL_FACTOR stand in, keyed on the model alias the workflow chose.
WEIGHTS = {"input": 1.0, "cache_creation": 1.25, "cache_read": 0.1, "output": 5.0}
SONNET_INPUT_USD = 3e-6   # USD per input token, Sonnet 4.x list price (checked 2026-12)
# Fallback input-price ratios against Sonnet, same date: Opus 4.5+ $5/M, Haiku 4.5 $1/M.
# Check the scorecard's weight_basis: "model" on every run means the CLI reports no cost.
MODEL_FACTOR = {"sonnet": 1.0, "opus": 5 / 3, "haiku": 1 / 3}


def load_events(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    text = text.strip()
    if not text:
        return []
    if text.startswith("["):
        data = json.loads(text)
        return [e for e in data if isinstance(e, dict)]
    events = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(e, dict):
            events.append(e)
    return events


def usage_of(u):
    u = u or {}
    return {
        "input": int(u.get("input_tokens") or 0),
        "cache_creation": int(u.get("cache_creation_input_tokens") or 0),
        "cache_read": int(u.get("cache_read_input_tokens") or 0),
        "output": int(u.get("output_tokens") or 0),
    }


def weighted(t):
    return round(sum(t[k] * WEIGHTS[k] for k in WEIGHTS))


def add(a, b):
    return {k: a[k] + b[k] for k in a}


def zero():
    return {k: 0 for k in WEIGHTS}


def analyse(events, model=None):
    # The stream repeats an assistant message once per content block, with the same id and
    # usage; count each id once, keeping the largest output count seen.
    calls = {}          # message id -> usage
    order = []          # message ids in first-seen order
    first_edit_id = None
    tools, skills = {}, {}
    tool_errors = 0
    result = None
    for e in events:
        t = e.get("type")
        if t == "assistant":
            msg = e.get("message") or {}
            mid = msg.get("id") or f"anon-{len(order)}"
            u = usage_of(msg.get("usage"))
            if mid not in calls:
                calls[mid] = u
                order.append(mid)
            else:
                calls[mid]["output"] = max(calls[mid]["output"], u["output"])
            for block in msg.get("content") or []:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                name = block.get("name") or "?"
                tools[name] = tools.get(name, 0) + 1
                if name == "Skill":
                    sk = (block.get("input") or {}).get("skill") or (block.get("input") or {}).get("name") or "?"
                    skills[str(sk)[:80]] = skills.get(str(sk)[:80], 0) + 1
                if name in EDIT_TOOLS and first_edit_id is None:
                    first_edit_id = mid
        elif t == "user":
            msg = e.get("message") or {}
            content = msg.get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error"):
                        tool_errors += 1
        elif t == "result":
            result = e

    total, understand = zero(), zero()
    seen_edit = False
    for mid in order:
        if mid == first_edit_id:
            seen_edit = True
        total = add(total, calls[mid])
        if not seen_edit:
            understand = add(understand, calls[mid])
    first_edit_call = order.index(first_edit_id) + 1 if first_edit_id else None

    out = {
        "parsed": len(order) > 0,
        "api_calls": len(order),
        "tools": dict(sorted(tools.items())),
        "skills": dict(sorted(skills.items())),
        "tool_calls": sum(tools.values()),
        "tool_errors": tool_errors,
        "first_edit_call": first_edit_call,
        "tokens": total,
        "weighted_tokens": weighted(total),
        "understand_tokens": understand,
        "understand_weighted": weighted(understand),
    }
    within = out["weighted_tokens"]   # this model's input-token equivalents, per-call sum
    if result:
        ru = usage_of(result.get("usage"))
        if sum(ru.values()) > 0:
            # The result's totals are authoritative; the per-call sum is only for the split.
            out["tokens"] = ru
            within = weighted(ru)
        out["parsed"] = out["parsed"] or sum(ru.values()) > 0
        out["result_subtype"] = result.get("subtype")
        out["max_turns_hit"] = result.get("subtype") == "error_max_turns"
        out["is_error"] = bool(result.get("is_error"))
        out["turns"] = result.get("num_turns")
        out["duration_ms"] = result.get("duration_ms")
        out["cost_usd"] = result.get("total_cost_usd")
    # Scale to Sonnet-input equivalents: by the run's own cost when it reports one, else by
    # the model alias. The understanding share keeps its within-model proportion.
    cost = out.get("cost_usd") or 0
    if cost > 0:
        total = round(cost / SONNET_INPUT_USD)
        out["weight_basis"] = "cost"
    else:
        factor = MODEL_FACTOR.get((model or "").lower())
        total = round(within * (factor or 1.0))
        out["weight_basis"] = "model" if factor else "unscaled"
    share = (out["understand_weighted"] / out["weighted_tokens"]) if out["weighted_tokens"] else 0
    out["weighted_tokens"] = total
    out["understand_weighted"] = round(total * share)
    out["implement_weighted"] = max(0, total - out["understand_weighted"])
    return out


def num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else ""
    dest = sys.argv[2] if len(sys.argv) > 2 else "metrics.json"
    env = os.environ.get
    rec = {
        "schema": 1,
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "workflow": env("EVAL_WORKFLOW") or None,
        "role": env("EVAL_ROLE") or None,
        "issue": num(env("EVAL_ISSUE")),
        "pr": num(env("EVAL_PR")),
        "attempt": num(env("EVAL_ATTEMPT")),
        "model": env("EVAL_MODEL") or None,
        "conclusion": env("EVAL_CONCLUSION") or None,
        "probe": env("EVAL_PROBE") or None,
        "run_id": num(env("GITHUB_RUN_ID")),
        "run_attempt": num(env("GITHUB_RUN_ATTEMPT")),
    }
    raw = env("EVAL_RESULT") or ""
    try:
        res = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        res = {}
    if isinstance(res, dict):
        rec["outcome"] = res.get("outcome")
        if rec["pr"] is None:
            m = re.search(r"(\d+)\s*$", str(res.get("pr") or ""))
            rec["pr"] = int(m.group(1)) if m else None
        rec["verdict"] = res.get("verdict")
        rec["blocking"] = res.get("blocking")
        if rec["workflow"] == "reviewer":
            rec["summary"] = (res.get("summary") or "")[:2000]
            # For the reviewer's own score: which round, how many blockers were on text the
            # previous round had already read, and how many findings it moved to follow-ups.
            # The round comes from the workflow, which counts it; late_blocking is the
            # reviewer's own report about its work, so the score treats it as a claim.
            rec["round"] = num(env("EVAL_ROUND"))
            rec["late_blocking"] = res.get("late_blocking") if isinstance(res.get("late_blocking"), int) else None
            fu = res.get("follow_ups")
            rec["follow_ups"] = len(fu) if isinstance(fu, list) else None
        if rec["workflow"] == "probe":
            rec["answer"] = res.get("answer")
        retro = res.get("retro")
        if isinstance(retro, dict):
            # The run's own retro, for the harness agent: two short free-text fields the
            # agent writes about its instructions, no tool output.
            rec["retro"] = {k: str(retro.get(k) or "")[:600] for k in ("friction", "harness_fix")}
    rec["structured_output"] = bool(raw)
    try:
        rec["parsed"] = False   # true only once at least one model call was recognised
        if path and os.path.exists(path):
            rec.update(analyse(load_events(path), rec["model"]))
    except Exception as exc:  # never fail the caller's job over telemetry
        rec["parsed"] = False
        rec["parse_error"] = type(exc).__name__
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, sort_keys=True)
    print(json.dumps({k: rec.get(k) for k in ("workflow", "role", "weighted_tokens", "understand_weighted", "turns", "parsed")}))


if __name__ == "__main__":
    main()
