"""Central configuration for the Website Automation Agent.

Loads settings from a local ``.env`` file (see ``.env.example``) so that the
API key never has to live in source control. Every other module imports the
``settings`` singleton from here rather than reading the environment directly.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Resolve paths relative to this file so the agent works regardless of the
# directory it is launched from.
BASE_DIR = Path(__file__).resolve().parent
LOGS_DIR = BASE_DIR / "logs"
SCREENSHOTS_DIR = BASE_DIR / "screenshots"

# Load .env sitting next to this file.
load_dotenv(BASE_DIR / ".env")


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Immutable view of all runtime configuration."""

    api_key: str
    base_url: str
    model: str
    max_steps: int
    headless: bool
    target_url: str

    def validate(self) -> None:
        """Fail fast with a clear message if the API key is missing."""
        if not self.api_key or self.api_key == "your-api-key-here":
            raise RuntimeError(
                "GOOGLE_AI_STUDIO_KEY is not set. Copy .env.example to .env "
                "and add your Google AI Studio API key."
            )


settings = Settings(
    api_key=os.getenv("GOOGLE_AI_STUDIO_KEY", ""),
    base_url=os.getenv(
        "LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"
    ),
    model=os.getenv("LLM_MODEL", "gemma-4-26b-a4b-it"),
    max_steps=int(os.getenv("MAX_STEPS", "12")),
    headless=_get_bool("HEADLESS", False),
    target_url=os.getenv(
        "TARGET_URL", "https://ui.shadcn.com/docs/forms/react-hook-form"
    ),
)

# Make sure runtime output directories always exist.
LOGS_DIR.mkdir(exist_ok=True)
SCREENSHOTS_DIR.mkdir(exist_ok=True)
