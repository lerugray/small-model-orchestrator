# What a 7B learns to do when you stop asking it to be smart

Most of the local-model conversation is about closing the gap to the frontier:
a better base, more parameters, a sharper fine-tune. I spent the last stretch on
a different question. Take a small model you fully own, stop trying to make it
clever, and instead make it the part of the system that decides and routes while
renting the actual capability from tools.

## Finding 1: tool-use is nearly free at 7B

The first surprise was that there was nothing to fix. Hammerstein-7B scores 15 of
15 on a mechanical tool-use eval, stable across runs. An earlier "tool-use gap" we
had been chasing turned out to be an artifact of benchmarking the wrong, stale
checkpoint. Once the right model was measured, picking the correct tool with the
correct arguments was already solved. No training spend bought that. At this scale,
emitting a clean tool call is not the hard part.

## Finding 2: the ceiling is multi-step persistence, and that is a harness problem

The real limit sits one level up. The model makes one tool call per request, then
writes its answer. It will not chain a multi-step plan on its own, and no prompt we
tried forced it to. A maximally aggressive "one call is a failure, do all four
steps, do not stop" instruction only sharpened the single step it did take. It
never produced step two.

The mistake would be to read that as a defect to retrain away. It is cheaper and
more honest to treat it as a clean division of labor. The model is a strong
single-step executor. The persistence that a multi-step project needs, the
sequencing, the carrying of state, the knowing-when-done, lives outside the model
in a thin harness. A small step-sequencer drove the model through a full multi-step
research brief: one tool call per named step, results collected, a final synthesis
pass. Each step fired the right tool and returned real substance, and the synthesis
held up to a fact check. The model supplies judgment per step. The harness supplies
the loop.

## Finding 3: self-dispatch closes the gap from prototype to usable

The last piece was letting a single message kick off the whole thing. The model can
generate a step plan as text even though it cannot autonomously execute the chain,
so the harness has it plan, a strict validator gates the plan, each step runs through
the proven one-call loop, and a synthesis pass combines the results. One goal in,
a sequenced multi-tool run out. From a chat client or a phone, "look into X across a
few angles and write it up" now triggers a real multi-step run with no hand-holding.

## Why a doctrine-tuned model and not a neutral router

A capability-neutral router would have given the same plumbing. The reason to put a
specific small model in the judgment seat is that this one has a character. It is
tuned to a reasoning doctrine, so it refuses slop, it refuses with a pathway rather
than a flat no, and it pushes back on a weak plan instead of executing it.
Those are exactly the properties frontier assistants are trained to suppress in the
name of agreeableness. Here they are the point. The orchestrator is not just deciding
which tool to call; it is deciding whether the request deserves the call at all.

## The shape of the bet

Own the judgment, rent the capability. The judgment layer is a small model you run
yourself, cheaply, with its character intact. The capability is rented per use from
cloud tools: web search, deep research, a coding agent, retrieval over your own
notes. You trade a calibrated amount of privacy for capability at the moment a tool
runs, and you keep the part that decides on your own hardware. For a single operator
this inverts the usual cost curve. You are not paying frontier prices to think; you
are paying them only when you actually reach for a capability you do not have locally.

## What this is not

It is not a new agent framework, and it is not a claim that a 7B reasons like a
frontier model. The contribution is narrower and, I think, more useful: a clean
read on where the line actually is at this scale (tool selection: solved; multi-step
persistence: a harness, not a model) and a working pattern for putting a small,
opinionated, owned model in the orchestrator seat.

The doctrine the model is tuned on, and the product built around it, is
hammerstein-ai. This writeup is about the architecture around it, which is separable
and shareable. The harness is model-agnostic; point it at your own small model and
your own accounts.
