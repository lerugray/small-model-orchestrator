#!/usr/bin/env python3
"""
orchestrator.py -- a small local model as a tool-orchestrating judgment layer.

Reference implementation of the pattern written up in README.md:

  - the model is a single-step executor: it emits ONE tool call per request,
    then answers. It will not chain a multi-step plan on its own.
  - so a thin HARNESS owns the multi-step loop: it has the model PLAN (planning
    a list of steps is a single generation, which a small model CAN do), gates
    the plan, runs each step through the one-call tool loop, then synthesizes.
  - self-dispatch: one goal in, a sequenced multi-tool run out.

Model-agnostic. Point it at any OpenAI-compatible chat endpoint -- Ollama
(/v1), vLLM, llama.cpp's server, or a hosted API. No credentials, IPs, or
infrastructure assumptions are baked in; everything is read from the
environment.

Usage:
    export ORCH_BASE_URL=http://localhost:11434/v1     # any OpenAI-compatible endpoint
    export ORCH_MODEL=qwen2.5:7b-instruct              # any small instruct model
    # export ORCH_API_KEY=sk-...                        # only if your endpoint needs one
    python orchestrator.py "research how small Tauri apps handle auto-updates and summarize the options"

This is a teaching reference, not a framework. Read it top to bottom; it is
meant to be forked and made yours.
"""
import json
import os
import re
import sys
import urllib.request
import urllib.error

BASE_URL = os.environ.get("ORCH_BASE_URL", "http://localhost:11434/v1").rstrip("/")
MODEL = os.environ.get("ORCH_MODEL", "qwen2.5:7b-instruct")
API_KEY = os.environ.get("ORCH_API_KEY", "")

DEFAULT_MAX_STEPS = 4
HARD_MAX_STEPS = 5
HTTP_TIMEOUT = 120


# --------------------------------------------------------------------------
# Tools: a minimal, pluggable registry. Each entry is an OpenAI-style schema
# plus a Python function. Keep tools narrow and single-purpose.
#
# NOTE on a code/shell tool: this reference ships read-only tools only. A
# write-capable tool (run a shell command, dispatch a coding agent) is where
# the privacy/capability trade actually happens -- the moment it runs, context
# leaves your machine. If you add one, sandbox it and require explicit
# allowlisting. That choice is yours to make deliberately, not a default.
# --------------------------------------------------------------------------

def tool_fetch_url(url: str) -> str:
    """Fetch a URL and return its raw text (truncated). Real, dependency-free."""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return "fetch_url error: a full http(s) URL is required"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "orchestrator-reference/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read(200_000).decode("utf-8", "replace")
        # crude tag strip so the model sees mostly text
        text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", body, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:8000] or "(empty page)"
    except (urllib.error.URLError, ValueError, OSError) as e:
        return f"fetch_url error: {e}"


def tool_web_search(query: str) -> str:
    """
    Pluggable search. This reference does NOT bundle a search provider (they
    need keys and their own terms). Wire in your own (Brave, Exa, SerpAPI, a
    self-hosted SearxNG) here and return a short result list as text. Until you
    do, it returns a clear marker so the harness still runs end to end.
    """
    if not isinstance(query, str) or not query.strip():
        return "web_search error: a non-empty query is required"
    return (
        f"web_search is not wired to a provider in this reference. "
        f"Plug your search API into tool_web_search() to answer: {query!r}. "
        f"(For a runnable demo, give the model a fetch_url step against a known URL instead.)"
    )


TOOLS = {
    "fetch_url": tool_fetch_url,
    "web_search": tool_web_search,
}

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": "Fetch a specific http(s) URL and return its page text. Use when you already have a URL.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string", "description": "Full http(s) URL to fetch."}},
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web for a query and return result snippets. Use to find sources you do not have a URL for.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Search query."}},
                "required": ["query"],
            },
        },
    },
]


# --------------------------------------------------------------------------
# One OpenAI-compatible chat call.
# --------------------------------------------------------------------------

def chat(messages, tools=None, temperature=0.3, max_tokens=1024):
    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if tools:
        payload["tools"] = tools
    headers = {"Content-Type": "application/json"}
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        data = json.loads(r.read())
    return data["choices"][0]["message"]


def _dispatch(tool_call):
    name = tool_call.get("function", {}).get("name", "")
    raw_args = tool_call.get("function", {}).get("arguments", {})
    args = raw_args if isinstance(raw_args, dict) else _safe_json(raw_args, {})
    fn = TOOLS.get(name)
    if not fn:
        return f"ERROR: unknown tool {name!r}"
    try:
        return str(fn(**args))
    except Exception as e:  # noqa: BLE001 -- tool errors must not crash the loop
        return f"ERROR running {name}: {e}"


# --------------------------------------------------------------------------
# The one-call-per-request tool loop. A small model typically emits a single
# tool call and then answers; the loop tolerates more but does not depend on
# the model chaining. `exclude` lets a caller hide tools (e.g. the orchestrate
# step runner hides any "orchestrate" tool to prevent recursion).
# --------------------------------------------------------------------------

def run_with_tools(user, system=None, exclude=(), max_iters=4):
    tools = [t for t in TOOL_SCHEMAS if t["function"]["name"] not in set(exclude)]
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})
    used = []
    for _ in range(max_iters):
        msg = chat(messages, tools=tools, temperature=0.4)
        calls = msg.get("tool_calls") or []
        if not calls:
            return {"content": msg.get("content", ""), "tools": used}
        messages.append({"role": "assistant", "content": msg.get("content", ""), "tool_calls": calls})
        for tc in calls:
            result = _dispatch(tc)
            used.append(tc.get("function", {}).get("name", "?"))
            messages.append({
                "role": "tool",
                "content": result,
                **({"tool_call_id": tc["id"]} if tc.get("id") else {}),
            })
    return {"content": "(tool loop hit its cap without a final answer)", "tools": used}


# --------------------------------------------------------------------------
# Self-dispatch: goal -> plan (model, as text) -> strict validate -> run each
# step through the tool loop -> synthesize.
# --------------------------------------------------------------------------

PLANNER_SYSTEM = (
    "You are a planning module for a multi-step task harness. Given a GOAL, output a JSON "
    "plan that breaks it into 2-4 INDEPENDENT steps; the steps do not depend on each other's "
    "output, because a separate synthesis pass combines them. Each step performs exactly ONE "
    "tool call. Available step tools: web_search, fetch_url. Pick the right tool per step. "
    "Output ONLY valid JSON, no prose, no markdown fences, in exactly this shape: "
    '{"steps":[{"label":"short-name","prompt":"Do exactly ONE <tool> call to <do X>. Then '
    'report the findings and any sources. One tool call only.","max_iter":3}],'
    '"synthesis":{"prompt":"Write the final answer from the findings below. Do NOT call any tools."}}'
)

SYNTH_SYSTEM = (
    "You are a synthesis writer. Combine the findings below into a single clear, factual, "
    "well-organized answer to the goal. Write it directly; do not refuse, do not comment on the "
    "process, do not call tools. If a finding is missing, note it in one line and synthesize "
    "what is available."
)


def _safe_json(text, default=None):
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


def _extract_json(text):
    if not isinstance(text, str):
        return None
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        return None
    return _safe_json(t[a:b + 1])


def normalize_and_validate(content, max_steps):
    """
    Normalize a small model's predictable plan drift (it sometimes emits the
    synthesis as a final STEP, or omits max_iter), then STRICT-validate. Returns
    a {steps, synthesis} plan, or None -- in which case the caller falls back. A
    malformed plan never runs; it is replaced, not tolerated.
    """
    raw = _extract_json(content)
    if not isinstance(raw, dict) or not isinstance(raw.get("steps"), list):
        return None
    steps = raw["steps"]
    synth = raw.get("synthesis") if isinstance(raw.get("synthesis"), dict) else None

    def is_synth(s):
        return isinstance(s, dict) and isinstance(s.get("label"), str) and "synth" in s["label"].lower()

    if synth is None:
        for s in steps:
            if is_synth(s):
                synth = {"prompt": s.get("prompt", "")}
                break
    steps = [s for s in steps if not is_synth(s)]

    clean = []
    for i, s in enumerate(steps):
        if not isinstance(s, dict) or not isinstance(s.get("prompt"), str) or not s["prompt"].strip():
            continue
        mi = s.get("max_iter")
        clean.append({
            "label": (s.get("label") or f"step{i + 1}").strip()[:40],
            "prompt": s["prompt"].strip(),
            "max_iter": mi if isinstance(mi, int) and 1 <= mi <= 5 else 3,
        })
    if not clean:
        return None
    clean = clean[:max_steps]

    synth_prompt = (synth or {}).get("prompt", "")
    if not isinstance(synth_prompt, str) or not synth_prompt.strip():
        synth_prompt = "Write a single clear, well-organized answer from the findings below. Do NOT call any tools."
    return {"steps": clean, "synthesis": {"prompt": synth_prompt.strip()}}


def _fallback_plan(goal):
    return {
        "steps": [{
            "label": "research",
            "prompt": f"Do exactly ONE web_search call to investigate: {goal}\nReport the findings and any sources. One tool call only.",
            "max_iter": 3,
        }],
        "synthesis": {"prompt": "Write a clear answer from the findings below. Do NOT call any tools."},
        "_fallback": True,
    }


def plan_steps(goal, max_steps):
    try:
        msg = chat(
            [{"role": "system", "content": PLANNER_SYSTEM},
             {"role": "user", "content": f"GOAL: {goal}\n\nOutput ONLY the JSON plan."}],
            temperature=0.2, max_tokens=1000,
        )
        plan = normalize_and_validate(msg.get("content", ""), max_steps)
    except (urllib.error.URLError, KeyError, OSError):
        plan = None
    return plan or _fallback_plan(goal)


def orchestrate(goal, max_steps=DEFAULT_MAX_STEPS):
    max_steps = max(1, min(HARD_MAX_STEPS, int(max_steps)))
    plan = plan_steps(goal, max_steps)
    results = []
    for step in plan["steps"]:
        out = run_with_tools(step["prompt"], exclude=("orchestrate",), max_iters=step["max_iter"])
        results.append({"label": step["label"], **out})
        print(f"  [step] {step['label']}: tools={out['tools']} ({len(out['content'])} chars)", file=sys.stderr)

    findings = "\n\n".join(f"### {r['label']}\n{r['content']}" for r in results)
    synth = chat(
        [{"role": "system", "content": SYNTH_SYSTEM},
         {"role": "user", "content": f"{plan['synthesis']['prompt']}\n\nFINDINGS:\n{findings}"}],
        temperature=0.4, max_tokens=1500,
    ).get("content", "")

    header = "[fallback single-step plan]" if plan.get("_fallback") else f"[{len(plan['steps'])}-step plan]"
    return f"{header}\n\n{synth}"


if __name__ == "__main__":
    goal = " ".join(sys.argv[1:]).strip() or "Summarize what this reference orchestrator does and how to run it."
    print(f"[orchestrator] model={MODEL} endpoint={BASE_URL}", file=sys.stderr)
    print(orchestrate(goal))
