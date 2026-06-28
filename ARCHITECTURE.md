# Architecture & Design Decisions

This document explains how the Website Automation Agent is put together and,
more importantly, *why* the key decisions were made. The headline idea is
**Set-of-Marks grounding** — that's what makes a mid-size model reliable at
clicking the right thing.

---

## 1. The agent as a ReAct loop

The agent is an **observe → think → act** loop (the ReAct pattern):

```
            ┌─────────────────────────────────────────────┐
            │                                             │
            ▼                                             │
   ┌──────────────────┐    ┌──────────────┐    ┌───────────────┐
   │  OBSERVE         │    │  THINK       │    │  ACT          │
   │  Set-of-Marks    │──▶│  Gemma picks │──▶│  Playwright   │──┐
   │  screenshot +    │    │  ONE tool    │    │  runs the tool│  │
   │  element list    │    │  call        │    │               │  │
   └──────────────────┘    └──────────────┘    └───────────────┘  │
            ▲                                                     │
            └─────────────────  result fed back  ─────────────────┘
```

Each iteration the agent takes a fresh screenshot, asks the model for exactly
one tool call, executes it, and feeds the result back. It stops when the model
calls `task_complete`, a step limit is hit, or too many consecutive failures
occur. This matches how real browser agents work and keeps each decision small
and inspectable.

The code maps cleanly onto this:

| Concern              | Module                       |
|----------------------|------------------------------|
| Observe (grounding)  | `browser/element_detector.py`|
| Think (LLM)          | `llm/client.py`              |
| Act (browser tools)  | `browser/tools.py`, `controller.py` |
| Orchestration        | `agent/loop.py`              |
| Memory / context     | `agent/memory.py`            |
| Prompt + tool specs  | `agent/prompts.py`           |
| Logging              | `utils/logger.py`            |

---

## 2. The key decision: Set-of-Marks grounding

The hardest part of any visual web agent is turning *"the model wants to click
the Description field"* into actual pixel coordinates. There are two ways:

### Option A — pure vision grounding (rejected)
Show the model a raw screenshot and ask it to output pixel coordinates
directly. The `click_on_screen(x, y)` tool signature suggests this, but
small/mid-size models are genuinely bad at estimating exact pixels from an
image. Clicks land a few pixels off, miss the field, and the run derails.

### Option B — Set-of-Marks grounding (chosen)
Before every decision:

1. A JS snippet (`_DETECT_JS`) walks the DOM, filters to **visible, interactive
   elements inside the viewport**, and returns each one's exact bounding box and
   a best-effort label (`<label>`, `aria-label`, the shadcn `FormLabel`,
   placeholder, or text).
2. Pillow draws a **numbered colored box** over each element on the screenshot.
3. The model is given the annotated image **plus** a text list:

   ```
   [38] input    name='title'        label='Bug Title'    center=(640,726)
   [39] textarea name='description'  label='Description'  center=(640,852)
   ```

4. The model picks an element and calls `click_on_screen` using the
   `center=(x,y)` **we computed and handed it** — it is not guessing pixels.

The `click_on_screen(x, y)` tool contract is preserved exactly: it is the real
tool the agent calls. The difference is that the `x, y` are
grounded in real DOM geometry, computed by code, not hallucinated by the model.
This is precisely how Browser Use grounds its actions, and it's the project's
strongest "agent intelligence" point: **the model does semantic reasoning
("which field is the description?"); the code does the geometry.**

The numbered boxes in the image and the numbers in the text list reinforce each
other, so the model can cross-check what it sees against what it's told.

---

## 3. The LLM client: native *and* fallback tool calling

The model is `gemma-4-26b-a4b-it` served through Google AI Studio's
OpenAI-compatible endpoint, driven with the `openai` Python SDK.

A real, observed quirk shaped this design. In a single end-to-end run, Gemma
returned the **first few** tool calls as proper native `tool_calls`, then
**switched mid-run** to emitting the call as inline text:

```
<thought>...</thought>click_on_screen(x=640, y=924)
```

So the client normalises **both** paths into one `ToolCall`, and the agent loop
never has to know which was used:

1. **Native path** — if `message.tool_calls` is present, parse it directly.
2. **Fallback path** — otherwise, take the text content, strip Gemma's
   `<thought>...</thought>` reasoning block, and extract the call. The extractor
   handles three shapes:
   - Python-style calls `name(x=640, y=924)` / `name(640, 924)` — parsed with
     `ast` so quoted strings containing commas are handled correctly;
   - fenced or bare **JSON** `{"name": ..., "arguments": {...}}` (and key
     variants like `tool`/`args`/`parameters`);
   - Gemma `<|tool_call|>...</tool_call|>` markers.

This is good practice for any model, and here it was load-bearing: without the
text fallback the agent stalls the moment Gemma stops emitting native calls.

Transient API errors (HTTP 429, timeouts, 5xx) are retried with **exponential
backoff** (2s → 4s → 8s …) so a free-tier key doesn't kill a live demo.

---

## 4. Memory: keep the trace, drop stale images

Vision context balloons if every past screenshot is kept. `ConversationMemory`
keeps the **full text trace** of past steps (thought, action, result) but sends
only **one image** — the current observation. Old screenshots are stale anyway,
since the agent re-observes the page fresh each step. This bounds token cost
while preserving everything the model needs to reason about what it has already
done.

---

## 5. Coordinate fidelity

Two settings guarantee that screenshot pixels equal click coordinates:

- **`device_scale_factor=1`** — one screenshot pixel = one CSS pixel.
- A **fixed `1280×1024` viewport** — the compact target form (title +
  description) is fully visible at load, so clicks land without needing to
  scroll. The `scroll` tool is still implemented and exposed for larger forms
  whose fields start off-screen; the system prompt tells the model to scroll
  when a needed field isn't in the element list.

Screenshots are captured at viewport scope (not full-page), so the coordinates
the model is given always refer to what is actually on screen.

---

## 6. Error handling & robustness

- **Typed exceptions** (`browser/exceptions.py`): `BrowserNotStartedError`,
  `NavigationTimeoutError`, `ElementNotFoundError`, `InteractionError`,
  `ScreenshotError`. Each tool raises a typed error instead of leaking a raw
  Playwright exception.
- **Graceful degradation**: the loop catches tool failures and turns them into
  an `"Error: ..."` *result string* fed back to the model, so one bad action
  becomes a recoverable observation rather than a crash.
- **Navigation retry**: `navigate_to_url` retries with a timeout and waits for
  `domcontentloaded` (+ a hydration settle) rather than full `load`, so heavy
  docs pages stay reliable.
- **Loop guards**: a hard `max_steps` cap and a `max_consecutive_failures`
  abort prevent the agent from flailing forever.
- All of the above is exercised by `test_phase5_errors.py`.

---

## 7. Logging

Every run writes `logs/run_<timestamp>.jsonl` — one JSON object per event
(`run_start`, `navigate`, each `step`, `run_end`, `verification`). Each step
record captures the model's **thought**, the **parsed tool call and its
source** (`native` vs `text-fallback`), the **arguments**, the **result**, and
the model's **raw response**. Logging both the raw output and the parsed call
means that when something goes wrong, you can see exactly what Gemma said before
the parser touched it. Per-step annotated screenshots in `screenshots/` give the
matching visual record.

---

## 8. Design goals and where they are met

| Design goal        | Where it is met                                                                     |
|--------------------|------------------------------------------------------------------------------------|
| Functionality      | The full ReAct loop fills the form end-to-end; objectively verified in `main.py`.   |
| Code quality       | Clean `browser` / `llm` / `agent` / `utils` split; one function per tool; typed errors. |
| Agent intelligence | **Set-of-Marks grounding** (§2): code-computed coordinates, not pixel guessing.     |
| Error handling     | Typed exceptions, graceful tool-error recovery, retries, loop guards (§6).          |
| Documentation      | This file + `README.md` + inline docstrings.                                        |

---

## 9. Things I would extend next

- A `fill_field(x, y, text)` convenience tool (click + type in one step) to cut
  the step count, while keeping the seven primitives underneath.
- DOM-state stop condition: detect that target fields are non-empty and offer to
  stop even if the model forgets to call `task_complete`.
- Self-correction: if a click doesn't change focus to the expected element,
  automatically scroll and retry before asking the model again.
