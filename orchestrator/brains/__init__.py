"""Planning and review backends and their comparable token accounting."""

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from dotenv import dotenv_values


class AgentError(Exception):
    """A planning or review command failed."""


@dataclass(frozen=True)
class TokenUsage:
    """Input includes cached context. Output uses the backend’s reported output count."""

    input_tokens: int
    output_tokens: int

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens)


class Brain(Protocol):
    name: str

    def plan(self, prompt: str) -> str: ...
    def review(self, prompt: str) -> str: ...
    def usage(self, start: datetime, end: datetime) -> TokenUsage | None: ...


def configured_brain(root: Path) -> str:
    value = os.environ.get("NAZIR_BRAIN")
    if value is None:
        config = dotenv_values(root / ".env", interpolate=False)
        value = config.get("NAZIR_BRAIN") if "NAZIR_BRAIN" in config else "claude"
    if value not in ("claude", "codex"):
        raise ValueError(f"Unknown NAZIR_BRAIN {value!r}. Choose claude or codex.")
    return value


def make_brain(root: Path, name: str) -> Brain:
    if name == "claude":
        from orchestrator.brains.claude import ClaudeBrain
        return ClaudeBrain(root)
    if name == "codex":
        from orchestrator.brains.codex import CodexBrain
        return CodexBrain(root)
    raise ValueError(f"Unknown NAZIR_BRAIN {name!r}. Choose claude or codex.")
