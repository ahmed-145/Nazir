import json
import sqlite3
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock

import pytest

from dashboard.data import delegation_ratio
from orchestrator import agents, gemini_runner, metrics
from orchestrator.claude_usage import Usage, usage_by_session_day, usage_for_window

FIXTURE = Path(__file__).with_name("fixtures") / "claude"
STATS = {"models": {"fixture": {"tokens": {"input": 10, "candidates": 2, "total": 12}}}}


def test_transcript_parser_groups_by_session_day_and_deduplicates():
    assert usage_by_session_day(FIXTURE) == {
        ("first", date(2026, 5, 31)): Usage(3, 4, 5, 7),
        ("first", date(2026, 6, 1)): Usage(6, 2, 3, 0),
    }
    start = datetime(2026, 5, 31, tzinfo=timezone.utc)
    end = datetime(2026, 6, 1, tzinfo=timezone.utc)
    assert usage_for_window(start, end, {"first"}, FIXTURE) == Usage(3, 4, 5, 7)
    assert usage_for_window(start, end, {"first", "empty"}, FIXTURE) is None


def test_pipeline_pairs_usage_once_across_retries(monkeypatch, tmp_path):
    monkeypatch.setenv("NAZIR_CLAUDE_PROJECTS", str(tmp_path))
    plan = json.dumps({
        "steps": ["fix"], "acceptance_criteria": [],
        "files_to_modify": [], "estimated_complexity": "low",
    })
    responses = iter([(plan, Usage(3, 1, 5, 0)), ('{"decision":"APPROVED"}', Usage(0, 3, 0, 7))])

    def claude(command, **kwargs):
        assert command[0] == "claude"
        session_id = command[command.index("--session-id") + 1]
        reply, usage = next(responses)
        event = {
            "type": "assistant", "sessionId": session_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "message": {"usage": asdict(usage)},
        }
        (tmp_path / f"{session_id}.jsonl").write_text(json.dumps(event) + "\n")
        return CompletedProcess(command, 0, reply, "")

    monkeypatch.setattr(agents.subprocess, "run", claude)
    monkeypatch.setattr(agents, "_git_diff_head", lambda: "nonempty diff")
    tester = Mock()
    tester.return_value.run.side_effect = [
        agents.AgentResult("tester", False, "", {"returncode": 1}),
        agents.AgentResult("tester", False, "", {"returncode": 1}),
        agents.AgentResult("tester", True, "", {"returncode": 0}),
    ]

    def delegate(prompt, *, task_name, pipeline_id, brain):
        return "updated", 12, metrics.record(STATS, task_name=task_name, pipeline_id=pipeline_id, brain=brain)

    monkeypatch.setattr(gemini_runner, "run_gemini_with_usage", delegate)
    metrics.record(STATS)
    result = agents.SubagentOrchestrator(tester_cls=tester).run_pipeline("fix", dry_run=True)

    assert result.success
    report = metrics.cost_report("all")
    assert report["gemini_tokens"] == 36
    assert report["claude_tokens"] == 19
    assert report["paired_gemini_tokens"] == 24
    assert report["delegation_ratio"] == pytest.approx(24 / 43)
    assert delegation_ratio() == (19, 24, pytest.approx(2400 / 43))
    assert "Delegation ratio: 55.8%" in metrics.format_report(report)


def test_migration_preserves_legacy_row(metrics_db):
    metrics.record(STATS)
    with sqlite3.connect(metrics_db) as conn:
        for name in (
            "pipeline_id", "claude_input_tokens", "claude_output_tokens",
            "claude_cache_read_tokens", "claude_cache_creation_tokens", "claude_measured_at",
            "brain", "brain_input_tokens", "brain_output_tokens", "brain_measured_at", "gemini_usage_measured",
        ):
            conn.execute(f"ALTER TABLE delegations DROP COLUMN {name}")

    report = metrics.cost_report("all")
    assert report["gemini_tokens"] == 12
    assert report["claude_tokens"] is None
    assert report["delegation_ratio"] is None
    with sqlite3.connect(metrics_db) as conn:
        assert conn.execute(
            "SELECT claude_input_tokens, claude_output_tokens, claude_measured_at FROM delegations"
        ).fetchone() == (0, 0, None)


def test_migration_retains_normalized_claude_measurement(metrics_db):
    metrics.record(STATS, pipeline_id="original")
    with sqlite3.connect(metrics_db) as conn:
        conn.execute("""
            UPDATE delegations SET claude_input_tokens = 5, claude_output_tokens = 3,
                claude_cache_read_tokens = 7, claude_cache_creation_tokens = 2, claude_measured_at = timestamp
        """)
        for name in (
            "brain", "brain_input_tokens", "brain_output_tokens", "brain_measured_at", "gemini_usage_measured",
        ):
            conn.execute(f"ALTER TABLE delegations DROP COLUMN {name}")

    claude = metrics.cost_report("all")["by_brain"]["claude"]
    assert claude["brain_input_tokens"] == 14
    assert claude["brain_output_tokens"] == 3
    assert claude["delegation_ratio"] == pytest.approx(12 / 29)
