import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from subprocess import CompletedProcess, run
from unittest.mock import Mock
from uuid import uuid4

import pytest

from orchestrator import agents, gemini_runner, metrics
from orchestrator.brains import AgentError, TokenUsage, configured_brain
from orchestrator.brains.codex import CodexBrain, usage_for_window

FIXTURE = Path(__file__).with_name("fixtures") / "codex"
STATS = {"models": {"fixture": {"tokens": {"input": 10, "candidates": 2, "total": 12}}}}


def at(minute):
    return datetime(2026, 5, 31, 0, minute, tzinfo=timezone.utc)


def test_codex_deltas_and_cache_inclusive_input():
    assert usage_for_window(at(0), at(1), {"fixture"}, FIXTURE) == TokenUsage(50, 9)
    assert usage_for_window(at(2), at(3), {"fixture"}, FIXTURE) == TokenUsage(10, 3)
    assert usage_for_window(at(0), at(3), {"fixture"}, FIXTURE) == TokenUsage(60, 12)
    assert usage_for_window(at(4), at(5), {"fixture"}, FIXTURE) is None
    assert usage_for_window(at(0), at(0), {"fixture"}, FIXTURE) is None
    assert usage_for_window(at(0), at(5), {"missing"}, FIXTURE) is None


@pytest.mark.parametrize("missing", ["baseline", "completion", "post-reset"])
def test_codex_requires_verified_boundaries(tmp_path, missing):
    original = next(FIXTURE.glob("*.jsonl"))
    records = original.read_text().splitlines()
    if missing == "baseline":
        # A first snapshot larger than its last-response count does not prove a zero baseline.
        records[2] = records[2].replace('"input_tokens":30', '"input_tokens":40', 1)
        end = at(1)
    elif missing == "completion":
        records = records[:4]
        end = at(1)
    else:
        records.pop(7)
        end = at(3)
    (tmp_path / original.name).write_text("\n".join(records) + "\n")
    assert usage_for_window(at(0), end, {"fixture"}, tmp_path) is None


def test_brain_selection_reads_dotenv_and_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("NAZIR_BRAIN", raising=False)
    assert configured_brain(tmp_path) == "claude"
    (tmp_path / ".env").write_text("NAZIR_BRAIN=codex\n")
    assert configured_brain(tmp_path) == "codex"
    monkeypatch.setenv("NAZIR_BRAIN", "claude")
    assert configured_brain(tmp_path) == "claude"


def test_unknown_brain_exits_nonzero_on_server_startup():
    result = run(
        [sys.executable, "-m", "mcp_server.server"], capture_output=True, text=True, timeout=10,
        env={**os.environ, "NAZIR_BRAIN": "typo"},
    )
    assert result.returncode != 0
    assert "Unknown NAZIR_BRAIN 'typo'" in result.stderr


@pytest.mark.parametrize("measurable", [True, False])
def test_codex_pipeline_reports_brain_usage(monkeypatch, tmp_path, measurable):
    monkeypatch.setenv("NAZIR_BRAIN", "codex")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    transcripts = tmp_path / "sessions"
    transcripts.mkdir()
    monkeypatch.setattr(agents, "_git_diff_head", lambda: "nonempty diff")
    plan = json.dumps({
        "steps": ["fix"], "acceptance_criteria": [], "files_to_modify": [], "estimated_complexity": "low",
    })
    answers = iter([plan, '{"decision":"APPROVED"}'])

    def codex(command, *, input, **kwargs):
        assert command == ["codex", "exec", "--json", "--sandbox", "read-only", "-"]
        assert "fix" in input
        session = str(uuid4())
        snapshots = {"input_tokens": 7, "output_tokens": 3, "cached_input_tokens": 4}
        records = [
            {"type": "session_meta", "payload": {"id": session}},
            {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "turn"}},
            {"type": "event_msg", "payload": {"type": "token_count", "info": {
                "last_token_usage": snapshots, "total_token_usage": snapshots,
            }}},
            {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "turn"}},
        ]
        if not measurable:
            records.pop()
        for record in records:
            record["timestamp"] = datetime.now(timezone.utc).isoformat()
        (transcripts / f"rollout-fixture-{session}.jsonl").write_text(
            "".join(json.dumps(event) + "\n" for event in records)
        )
        events = [
            {"type": "thread.started", "thread_id": session},
            {"type": "item.completed", "item": {"type": "agent_message", "text": next(answers)}},
            {"type": "turn.completed"},
        ]
        return CompletedProcess(command, 0, "\n".join(map(json.dumps, events)), "")

    def delegate(prompt, *, task_name, pipeline_id, brain):
        return "updated", 12, metrics.record(STATS, task_name=task_name, pipeline_id=pipeline_id, brain=brain)

    monkeypatch.setattr(agents.subprocess, "run", codex)
    monkeypatch.setattr(gemini_runner, "run_gemini_with_usage", delegate)
    tester = Mock()
    tester.return_value.run.side_effect = [
        agents.AgentResult("tester", False, "", {"returncode": 1}),
        agents.AgentResult("tester", True, "", {"returncode": 0}),
    ]
    metrics.record(STATS, pipeline_id="claude-run", brain="claude")
    metrics.attach_brain_usage("claude-run", "claude", TokenUsage(5, 3))
    result = agents.SubagentOrchestrator(tester_cls=tester).run_pipeline("fix", dry_run=True)

    assert result.success
    assert result.brain == "codex"
    report = metrics.cost_report("all")
    assert report["by_brain"]["claude"]["delegation_ratio"] == pytest.approx(12 / 20)
    measured = report["by_brain"]["codex"]
    assert measured["gemini_tokens"] == 12
    assert measured["unmeasured_runs"] == int(not measurable)
    if measurable:
        assert result.brain_usage == TokenUsage(14, 6)
        assert measured["delegation_ratio"] == pytest.approx(12 / 32)
    else:
        assert result.brain_usage is None
        assert measured["delegation_ratio"] is None
        assert "Brain tokens: unavailable" in agents.pipeline_summary(result)
        codex_report = metrics.format_report(report).split("Brain: codex", 1)[1]
        assert "Delegation ratio: unavailable" in codex_report


def test_codex_requires_a_completed_answer(monkeypatch, tmp_path):
    monkeypatch.setattr(agents.subprocess, "run", Mock(return_value=CompletedProcess([], 0, "{}", "")))
    with pytest.raises(AgentError, match="no completed answer"):
        CodexBrain(tmp_path).review("Review")


def test_ratio_excludes_run_with_missing_gemini_snapshot():
    metrics.record(STATS, pipeline_id="paired", brain="codex")
    metrics.attach_brain_usage("paired", "codex", TokenUsage(8, 4))
    metrics.record(STATS, pipeline_id="unpaired", brain="codex")
    metrics.record({}, pipeline_id="unpaired", brain="codex")
    metrics.attach_brain_usage("unpaired", "codex", TokenUsage(20, 5))

    report = metrics.cost_report("all")
    codex = report["by_brain"]["codex"]
    assert codex["brain_tokens"] == 37
    assert codex["gemini_tokens"] == 24
    assert codex["paired_gemini_tokens"] == codex["paired_brain_tokens"] == 12
    assert codex["delegation_ratio"] == 0.5
    assert "Delegation ratio unavailable for 1 pipeline run(s)" in metrics.format_report(report)
