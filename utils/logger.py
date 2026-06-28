"""Structured logging: human-readable console + machine-readable JSON lines.

Every agent run gets a ``logs/run_<timestamp>.jsonl`` file with one JSON object
per step (timestamp, step number, the model's thought, the parsed tool call,
its arguments, and the result). That trace is the single best artifact to show
"here is exactly what the agent decided and did" when something goes wrong or
during a demo.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


def _console_logger() -> logging.Logger:
    logger = logging.getLogger("web-agent")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S")
        )
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


class RunLogger:
    """Console logger + a per-run JSON-lines event file."""

    def __init__(self, log_dir: Path, run_id: Optional[str] = None) -> None:
        self.run_id = run_id or datetime.now().strftime("%Y%m%d_%H%M%S")
        log_dir.mkdir(parents=True, exist_ok=True)
        self.path = log_dir / f"run_{self.run_id}.jsonl"
        self.console = _console_logger()
        self._fh = self.path.open("a", encoding="utf-8")

    # -- JSON-lines event stream --------------------------------------------
    def event(self, event_type: str, **fields: Any) -> None:
        """Append one structured JSON record to the run file."""
        record = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "run_id": self.run_id,
            "event": event_type,
            **fields,
        }
        self._fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        self._fh.flush()

    def log_step(
        self,
        step: int,
        thought: str,
        tool: Optional[str],
        arguments: Optional[dict],
        result: str,
        source: Optional[str] = None,
        raw_response: Optional[str] = None,
    ) -> None:
        """Record a full decide→act cycle (both raw model output and parsed call)."""
        self.event(
            "step",
            step=step,
            thought=thought,
            tool=tool,
            arguments=arguments,
            tool_call_source=source,
            result=result,
            raw_response=raw_response,
        )

    # -- console helpers -----------------------------------------------------
    def info(self, msg: str) -> None:
        self.console.info(msg)

    def warning(self, msg: str) -> None:
        self.console.warning(msg)

    def error(self, msg: str) -> None:
        self.console.error(msg)

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:  # noqa: BLE001
            pass
