"""Conversation memory for the ReAct loop.

Vision-agent context can blow up fast if every past screenshot is kept. The
strategy here: keep the full *textual* trace of past steps (thought, action,
result) but only ever send ONE image — the current observation. Stale
screenshots add tokens without adding signal, since the agent re-observes the
page fresh each step.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Step:
    """A single recorded decide→act cycle."""

    thought: str
    action: str  # e.g. "click_on_screen(x=640, y=726)"
    result: str


class ConversationMemory:
    """Builds the per-step message payload from the task + step history."""

    def __init__(self, system_prompt: str, task: str, max_history: int = 10) -> None:
        self.system_prompt = system_prompt
        self.task = task
        self.max_history = max_history
        self.steps: list[Step] = []

    def record(self, thought: str, action: str, result: str) -> None:
        self.steps.append(Step(thought=thought.strip(), action=action, result=result))

    def build_messages(self, observation_text: str, image_data_url: str) -> list[dict]:
        """Assemble messages: system + task + text history + current image obs."""
        messages: list[dict] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": f"TASK: {self.task}"},
        ]

        # Replay recent steps as a compact text transcript (no old images).
        for s in self.steps[-self.max_history :]:
            assistant_text = s.action if not s.thought else f"{s.thought}\nAction: {s.action}"
            messages.append({"role": "assistant", "content": assistant_text})
            messages.append({"role": "user", "content": f"Result: {s.result}"})

        # The only image we ever send: the current annotated viewport.
        messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Current page observation (interactive elements):\n"
                            f"{observation_text}\n\n"
                            "Decide and call the single next tool. When every "
                            "required field is filled, call task_complete."
                        ),
                    },
                    {"type": "image_url", "image_url": {"url": image_data_url}},
                ],
            }
        )
        return messages
