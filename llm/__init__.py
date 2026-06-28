"""LLM layer: OpenAI-compatible client with native + fallback tool-call parsing."""

from .client import LLMClient, LLMResponse, ToolCall, strip_thought

__all__ = ["LLMClient", "LLMResponse", "ToolCall", "strip_thought"]
