"""Read token counts from Claude Code JSONL transcripts without retaining prompts."""

import json
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, fields
from datetime import date, datetime
from pathlib import Path

DEFAULT_PROJECTS = Path.home() / ".claude" / "projects"


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    @property
    def cache_inclusive_input(self) -> int:
        return self.input_tokens + self.cache_read_input_tokens + self.cache_creation_input_tokens

    @property
    def total_tokens(self) -> int:
        return self.cache_inclusive_input + self.output_tokens

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(*(getattr(self, f.name) + getattr(other, f.name) for f in fields(self)))


def _events(
    projects: Path, session_ids: set[str] | None = None,
) -> Iterator[tuple[str, datetime, Usage]]:
    # Claude may log several assistant blocks from the same API response.
    responses: dict[tuple[str, str], tuple[datetime, Usage]] = {}
    for path in sorted(projects.rglob("*.jsonl")):
        if session_ids is not None and path.stem not in session_ids:
            continue
        try:
            with path.open(encoding="utf-8", errors="replace") as transcript:
                for line in transcript:
                    try:
                        event = json.loads(line)
                        if event["type"] != "assistant":
                            continue
                        session = event["sessionId"]
                        timestamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                        message = event["message"]
                        raw = message["usage"]
                        counts = [raw[f.name] for f in fields(Usage)]
                        if (not isinstance(session, str) or not session or timestamp.tzinfo is None
                                or any(type(count) is not int or count < 0 for count in counts)):
                            continue
                        if session_ids is not None and session not in session_ids:
                            continue
                        message_id = message.get("id")
                        usage = Usage(*counts)
                        if isinstance(message_id, str) and message_id:
                            key = (session, message_id)
                            previous = responses.get(key)
                            if previous is None or timestamp >= previous[0]:
                                responses[key] = (timestamp, usage)
                        else:
                            yield session, timestamp, usage
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue
        except OSError:
            continue
    for (session, _), (timestamp, usage) in responses.items():
        yield session, timestamp, usage


def usage_by_session_day(projects: Path = DEFAULT_PROJECTS) -> dict[tuple[str, date], Usage]:
    totals: dict[tuple[str, date], Usage] = defaultdict(Usage)
    for session, timestamp, usage in _events(projects):
        totals[session, timestamp.date()] += usage
    return dict(totals)


def usage_for_window(
    start: datetime, end: datetime, session_ids: set[str], projects: Path = DEFAULT_PROJECTS,
) -> Usage | None:
    """Require usable data for each explicitly identified Claude session."""
    if not session_ids:
        return None
    found = set()
    total = Usage()
    for session, timestamp, usage in _events(projects, session_ids):
        if start <= timestamp <= end:
            found.add(session)
            total += usage
    return total if found == session_ids else None
