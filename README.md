# Website Automation Agent (Form Controller Agent)

An intelligent browser-automation agent that navigates to a web page, **finds
the form fields on its own**, and fills them in — no hardcoded selectors or
coordinates. It is a mini, single-task version of tools like
[Browser Use](https://github.com/browser-use/browser-use).

**Target task:** navigate to
`https://ui.shadcn.com/docs/forms/react-hook-form`, identify the *Bug Title*
(name) and *Description* fields, and fill them automatically.

The agent runs a **ReAct loop**: it looks at the page (a screenshot annotated
with numbered boxes over every interactive element), decides on one action via
the LLM, executes it through Playwright, then looks again — repeating until the
form is filled.

---

## How it works (in one picture)

```
observe ───────────────► think ──────────► act ───────────► observe ...
Set-of-Marks screenshot   Gemma picks       Playwright runs   (loop until
+ element list            ONE tool call     the tool          task_complete)
```

The key idea is **Set-of-Marks grounding**: instead of asking the model to
guess pixel coordinates (unreliable), code reads each element's exact bounding
box from the live DOM, draws a numbered box on it, and tells the model the
exact `center=(x,y)`. The model only has to pick an element; the coordinates
fed to `click_on_screen(x, y)` are computed by code. See
[`ARCHITECTURE.md`](ARCHITECTURE.md) for the full rationale.

---

## Requirements

- [conda](https://docs.conda.io/) (Miniconda/Anaconda)
- An **OpenAI compatible** API key — e.g : https://aistudio.google.com/apikey
- Internet access (the target page and the AI endpoint are remote)

---

## Setup

```bash
# 1. Create the environment (name: form-controller)
conda env create -f environment.yml
conda activate form-controller

# 2. Install the Chromium browser binary used by Playwright
playwright install chromium

# 3. Configure credentials
cp .env.example .env
#   then edit .env and set GOOGLE_AI_STUDIO_KEY=...
```

If you already have the `form-controller` env, install the deps directly:

```bash
conda activate form-controller
pip install playwright openai python-dotenv pillow
playwright install chromium
```

---

## Configuration

All settings live in `.env` (loaded by `config.py`):

| Variable               | Default                                                        | Meaning                                  |
|------------------------|---------------------------------------------------------------|------------------------------------------|
| `GOOGLE_AI_STUDIO_KEY` | —                                                             | Your Open AI compatible API key (required) |
| `LLM_BASE_URL`         | `https://generativelanguage.googleapis.com/v1beta/openai/`    | OpenAI-compatible endpoint               |
| `LLM_MODEL`            | `gemma-4-26b-a4b-it`                                           | Model id                                 |
| `MAX_STEPS`            | `12`                                                          | Hard cap on ReAct iterations             |
| `HEADLESS`             | `false`                                                       | `true` = no visible browser window       |
| `TARGET_URL`           | `https://ui.shadcn.com/docs/forms/react-hook-form`            | Page to automate                         |

---

## Running the agent

```bash
conda activate form-controller

# Run the default form-fill task (headed browser — good for a live demo)
python main.py

# Headless (no visible window — good for servers/CI)
python main.py --headless

# Override the task or URL
python main.py --task "Fill the bug title and description, then finish."
python main.py --url https://ui.shadcn.com/docs/forms/react-hook-form

# Limit steps
python main.py --max-steps 8
```

On success you'll see a summary like:

```
================================================================
RUN SUMMARY
================================================================
Model said complete      : True  (Model signalled completion.)
Steps taken              : 5
Bug Title  value         : 'Login button not working on mobile'
Description value        : 'The login button does not respond when tapped on mobile devices.'
Fields filled (verified) : True
Log file                 : logs/run_20260621_195252.jsonl
================================================================
```

Every step also saves an annotated screenshot to `screenshots/step_NN.png`, and
a full structured trace to `logs/run_<timestamp>.jsonl`.

---

## Verifying each layer (phase tests)

The project was built and tested in phases; each test runs standalone:

```bash
python smoke_test.py             # Phase 0: LLM endpoint (text, vision, tools)
python test_phase1_browser.py    # Phase 1: the 7 browser primitives (no LLM)
python test_phase2_grounding.py  # Phase 2: Set-of-Marks annotation
python test_phase3_single_call.py# Phase 3: one grounded LLM tool call
python main.py --headless        # Phase 4: the full agent loop
python test_phase5_errors.py     # Phase 5: error handling & robustness
```

> The phase tests default to a visible browser unless you set `HEADLESS=true`,
> e.g. `HEADLESS=true python test_phase2_grounding.py`.

---

## Project structure

```
Form Controller Agent/
├── config.py                  # loads .env: key, model, base_url, max_steps, ...
├── main.py                    # entry point: runs the target task end-to-end
├── agent/
│   ├── loop.py                # the ReAct orchestration loop
│   ├── memory.py              # conversation history (keeps only the latest image)
│   └── prompts.py             # system prompt + tool JSON schemas
├── llm/
│   └── client.py              # OpenAI-compatible client; native + fallback parsing
├── browser/
│   ├── controller.py          # Playwright lifecycle: open_browser, navigate_to_url
│   ├── tools.py               # take_screenshot, click_on_screen, send_keys, scroll, double_click
│   ├── element_detector.py    # Set-of-Marks: DOM finder + Pillow overlay + lookup
│   └── exceptions.py          # typed browser exceptions
├── utils/
│   └── logger.py              # console + JSON-lines structured logging
├── logs/                      # per-run JSONL traces
├── screenshots/               # per-step annotated screenshots
├── environment.yml            # conda spec
├── .env.example
├── README.md
└── ARCHITECTURE.md
```

---

## The seven required tools

| Tool              | Where                  | What it does                                            |
|-------------------|------------------------|---------------------------------------------------------|
| `open_browser`    | `browser/controller.py`| Launch Chromium, return a ready page                    |
| `navigate_to_url` | `browser/controller.py`| Go to a URL (timeout + retry)                           |
| `take_screenshot` | `browser/tools.py`     | Capture the viewport as PNG bytes                       |
| `click_on_screen` | `browser/tools.py`     | Left-click at pixel `(x, y)`                            |
| `send_keys`       | `browser/tools.py`     | Type text into the focused element                      |
| `scroll`          | `browser/tools.py`     | Scroll by `(dx, dy)` to reveal off-screen elements      |
| `double_click`    | `browser/tools.py`     | Double-click at pixel `(x, y)`                          |

---

## Troubleshooting

- **`GOOGLE_AI_STUDIO_KEY is not set`** — copy `.env.example` to `.env` and add
  your key.
- **`playwright … Executable doesn't exist`** — run `playwright install chromium`.
- **Browser won't show a window** — you're likely on a headless machine; use
  `--headless` (or `HEADLESS=true`). The screenshots in `screenshots/` show what
  the agent saw.
- **Rate-limit (HTTP 429)** — the LLM client retries with exponential backoff;
  on a free-tier key, just re-run if it eventually gives up.
- **Model occasionally returns a text tool call** — handled: the client parses
  both native `tool_calls` and plain-text `func(x=…, y=…)` / JSON forms.
