# small-model-orchestrator

A small local model as a tool-orchestrating judgment layer. This is the
runnable reference for the approach written up in [WRITEUP.md](WRITEUP.md): own
the judgment with a small model you run yourself, rent the capability from tools.

It is a teaching reference, not a framework. One file, ~300 lines, read it top to
bottom and fork it.

## The idea, in three findings

1. **Tool-use is nearly free at 7B.** Picking the right tool with the right
   arguments is already solved at this scale. There is nothing to train.
2. **The ceiling is multi-step persistence, and that is a harness problem.** The
   model emits one tool call per request and then answers; it will not chain a
   plan on its own, and no prompt forces it to. So the harness owns the loop: the
   model supplies judgment per step, the harness supplies the sequencing.
3. **Self-dispatch closes the gap.** The model can write a step *plan* as text
   even though it cannot execute the chain. So the harness has it plan, validates
   the plan, runs each step through the one-call tool loop, and synthesizes. One
   goal in, a sequenced multi-tool run out.

## Run it

Point it at any OpenAI-compatible chat endpoint (Ollama, vLLM, llama.cpp's
server, or a hosted API):

```sh
export ORCH_BASE_URL=http://localhost:11434/v1     # your endpoint
export ORCH_MODEL=qwen2.5:7b-instruct              # your small instruct model
# export ORCH_API_KEY=sk-...                         # only if the endpoint needs one

python orchestrator.py "research how small Tauri apps handle auto-updates and summarize the options"
```

No other dependencies; it uses the Python standard library. Step progress prints
to stderr, the final synthesis to stdout.

## How it works

- `chat()` is one OpenAI-compatible call.
- `run_with_tools()` is the one-call-per-request loop. It dispatches whatever
  tool the model calls, feeds the result back, and repeats up to a cap. Small
  models usually stop after one call; the loop does not depend on chaining.
- `plan_steps()` asks the model for a JSON plan, then `normalize_and_validate()`
  cleans the predictable drift (a small model sometimes emits the synthesis as a
  final step, or omits a field) and **strict-validates**. A malformed plan is
  replaced by a single-step fallback, never run as-is.
- `orchestrate()` runs each step, then a synthesis pass over the collected
  findings. Steps are independent (fan-out plus synthesis); the step runner hides
  the orchestrate entry point from itself so a step cannot recurse into a new run.

## Adding tools

`TOOLS` and `TOOL_SCHEMAS` are a plain registry. Add a function plus its schema,
keep each tool narrow and single-purpose. `fetch_url` is real; `web_search` is a
pluggable stub so you wire in your own provider (Brave, Exa, SerpAPI, a
self-hosted SearxNG).

A note on a write-capable tool (run a shell command, dispatch a coding agent):
this reference ships read-only tools only. A write tool is where the
privacy/capability trade actually happens, because the moment it runs, context
leaves your machine. If you add one, sandbox it and require explicit
allowlisting. Make that choice deliberately; it is not a default here.

## Why a model with a character

A capability-neutral router gives the same plumbing. The reason to put a specific
small model in the judgment seat is that a model tuned to a reasoning doctrine
can refuse a weak request, refuse with a pathway instead of a flat no, and push
back on a bad plan instead of executing it. This repo is that architecture, which
is separable from any particular doctrine and model-agnostic.

## Known limitations

By design, this reference does the smallest thing that demonstrates the pattern.
It does **not** handle:

- retries on a transient HTTP or tool failure (a step that errors is reported as-is),
- async or parallel steps (steps run sequentially),
- state threading between steps (steps are independent; only the synthesis sees
  all findings),
- long-output truncation in the synthesis pass,
- a bundled search provider (`web_search` is a stub you wire up).

Each of these is a deliberate omission, not a gap to paper over. Add them in your
fork if you need them; keep the core loop this small.

## License

MIT. See [LICENSE](LICENSE). Use it, fork it, build on it.

---

Built alongside the [Hammerstein framework](https://github.com/lerugray/hammerstein) and the doctrine-tuned [Hammerstein-7B](https://github.com/lerugray/hammerstein-model) this pattern came out of. A hosted version runs at [hammerstein.ai](https://hammerstein.ai).
