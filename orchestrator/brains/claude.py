"""Claude Code planning, review and local transcript accounting."""

import os
import re
import subprocess
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from orchestrator.brains import AgentError, TokenUsage
from orchestrator.claude_usage import DEFAULT_PROJECTS, usage_for_window


class ClaudeBrain:
    name = "claude"

    def __init__(self, root: Path):
        self.root = root
        self.sessions: set[str] = set()

    def plan(self, prompt: str) -> str:
        return self._run(prompt)

    def review(self, prompt: str) -> str:
        return self._run(prompt)

    def _run(self, prompt: str) -> str:
        session_id = str(uuid4())
        self.sessions.add(session_id)
        command = ["claude", "--dangerously-skip-permissions", "-p", prompt, "--session-id", session_id]
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=90,
            cwd=self.root, stdin=subprocess.DEVNULL,
        )
        out = result.stdout.strip()
        if result.returncode != 0:
            raise AgentError(f"claude -p exited {result.returncode}: {result.stderr[:300]}")
        if re.search(
            r"(?im)^\s*(?:error:\s*)?(?:not logged in|invalid api key|authentication (?:error|failed)"
            r"|please run /login|failed to authenticate|API Error: 401)",
            out + "\n" + result.stderr,
        ):
            raise AgentError("Claude authentication failed")
        return out

    def usage(self, start: datetime, end: datetime) -> TokenUsage | None:
        projects = Path(os.environ.get("NAZIR_CLAUDE_PROJECTS", DEFAULT_PROJECTS)).expanduser()
        measured = usage_for_window(start, end, self.sessions, projects)
        if measured is None:
            return None
        return TokenUsage(measured.cache_inclusive_input, measured.output_tokens)
