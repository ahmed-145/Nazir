"""Codex CLI planning, review and transcript-based usage accounting."""

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

from orchestrator.brains import AgentError, TokenUsage


def _snapshot(record: object) -> TokenUsage | None:
    if not isinstance(record, dict):
        return None
    inputs, outputs = record.get("input_tokens"), record.get("output_tokens")
    if type(inputs) is not int or type(outputs) is not int or inputs < 0 or outputs < 0:
        return None
    return TokenUsage(inputs, outputs)


def _session_usage(
    path: Path, session: str, start: datetime, end: datetime,
) -> TokenUsage | None:
    previous: TokenUsage | None = None
    active: tuple[str, datetime] | None = None
    subtotal = total = TokenUsage(0, 0)
    identified = measured = have_delta = invalid = False
    turns = 0

    try:
        with path.open(encoding="utf-8") as transcript:
            for line in transcript:
                event = json.loads(line)
                payload = event.get("payload", {})
                if event["type"] == "session_meta":
                    identified = payload.get("id") == session
                    if not identified:
                        return None
                if event["type"] != "event_msg":
                    continue
                kind = payload.get("type")
                if kind == "task_started":
                    timestamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                    if active and start <= active[1] <= end:
                        return None  # A selected turn never completed.
                    active = (payload["turn_id"], timestamp)
                    turns += 1
                    subtotal = TokenUsage(0, 0)
                    invalid = have_delta = False
                elif kind == "token_count" and payload.get("info") is not None:
                    info = payload["info"]
                    current = _snapshot(info.get("total_token_usage"))
                    if current is None:
                        invalid = True
                        previous = None
                        continue
                    if active:
                        if previous is None:
                            # A fresh session has a proven zero baseline when the first
                            # cumulative snapshot matches the usage of its first response.
                            if identified and turns == 1 and not invalid and current == _snapshot(
                                info.get("last_token_usage")
                            ):
                                subtotal += current
                                have_delta = True
                            else:
                                invalid = True
                        elif (
                            current.input_tokens < previous.input_tokens
                            or current.output_tokens < previous.output_tokens
                        ):
                            # A resumed process starts a new counter. Require a further
                            # snapshot before using that segment.
                            have_delta = False
                        else:
                            subtotal += TokenUsage(
                                current.input_tokens - previous.input_tokens,
                                current.output_tokens - previous.output_tokens,
                            )
                            have_delta = True
                    previous = current
                elif kind == "task_complete" and active and payload.get("turn_id") == active[0]:
                    timestamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                    if start <= active[1] <= end:
                        if timestamp > end or invalid or not have_delta:
                            return None
                        total += subtotal
                        measured = True
                    if invalid or not have_delta:
                        previous = None
                    active = None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None

    if active and start <= active[1] <= end:
        return None
    return total if identified and measured else None


def usage_for_window(
    start: datetime, end: datetime, sessions: set[str], directory: Path,
) -> TokenUsage | None:
    if not sessions:
        return None
    total = TokenUsage(0, 0)
    for session in sessions:
        paths = list(directory.rglob(f"rollout-*-{session}.jsonl"))
        if len(paths) != 1:
            return None
        measured = _session_usage(paths[0], session, start, end)
        if measured is None:
            return None
        total += measured
    return total


class CodexBrain:
    name = "codex"

    def __init__(self, root: Path):
        self.root = root
        self.sessions: set[str] = set()
        self.missing_session = False

    def plan(self, prompt: str) -> str:
        return self._run(prompt)

    def review(self, prompt: str) -> str:
        return self._run(prompt)

    def _run(self, prompt: str) -> str:
        previously_missing = self.missing_session
        self.missing_session = True
        result = subprocess.run(
            ["codex", "exec", "--json", "--sandbox", "read-only", "-"],
            input=prompt, capture_output=True, text=True, timeout=120, cwd=self.root,
        )
        if result.returncode:
            raise AgentError(f"codex exec exited {result.returncode}: {result.stderr[-300:]}")
        session = None
        answer = ""
        completed = False
        for line in result.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "thread.started":
                session = event.get("thread_id")
            elif event.get("type") == "item.completed":
                item = event.get("item")
                if isinstance(item, dict) and item.get("type") == "agent_message":
                    answer = item.get("text") or ""
            elif event.get("type") == "turn.completed":
                completed = True
        if not completed or not isinstance(answer, str) or not answer.strip():
            raise AgentError("codex exec returned no completed answer")
        if isinstance(session, str) and session and all(c in "0123456789abcdef-" for c in session):
            self.sessions.add(session)
            self.missing_session = previously_missing
        return answer.strip()

    def usage(self, start: datetime, end: datetime) -> TokenUsage | None:
        if self.missing_session:
            return None
        home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()
        return usage_for_window(start, end, self.sessions, home / "sessions")
