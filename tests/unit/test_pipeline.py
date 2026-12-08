import shlex
import sys
from subprocess import CompletedProcess
from unittest.mock import Mock

import pytest

from orchestrator import agents
from orchestrator.brains.claude import ClaudeBrain


def test_failed_coder_cannot_pass_on_unchanged_tests(monkeypatch):
    def role(name, success):
        return Mock(return_value=Mock(run=Mock(return_value=agents.AgentResult(
            name, success, "", error="" if success else "coder unavailable"
        ))))
    tester = role("tester", True)
    tester.return_value.run.return_value = agents.AgentResult("tester", False, "", {"returncode": 1})
    reviewer = role("reviewer", True)
    pipeline = agents.SubagentOrchestrator(role("planner", True), role("coder", False),
                                          tester, reviewer)
    monkeypatch.setattr(agents, "_git_diff_head", lambda: "")
    result = pipeline.run_pipeline("change behavior", dry_run=True)
    assert not result.success, f"pipeline_success={result.success}"
    assert "coder" in result.failure_reason
    reviewer.assert_not_called()


@pytest.mark.parametrize("code,stdout,stderr", [
    (1, '{"steps":["implement"]}', ""),
    (0, "Not logged in · Please run /login", ""),
    (0, '{"steps":["implement"]}', "Invalid API key"),
])
def test_claude_errors_fail_closed(monkeypatch, code, stdout, stderr):
    monkeypatch.setattr(agents.subprocess, "run", lambda *a, **k: CompletedProcess([], code, stdout, stderr))
    with pytest.raises(agents.AgentError):
        ClaudeBrain(agents.PROJECT_ROOT).plan("plan")


@pytest.mark.parametrize("raw", ["nonsense", "{}", '{"steps":"wrong"}', '{"steps":[42]}',
                                  '{"steps":["x"],"files_to_modify":42}'])
def test_invalid_plan_fails(monkeypatch, raw):
    monkeypatch.setattr(ClaudeBrain, "plan", lambda *a, **k: raw)
    assert not agents.PlannerAgent().run("task").success


@pytest.fixture
def preflight_pipeline():
    planner = Mock(return_value=Mock(run=Mock(return_value=agents.AgentResult("planner", True, ""))))
    coder = Mock()
    reviewer = Mock()
    return planner, coder, reviewer


def test_passing_preflight_aborts_before_coder(preflight_pipeline):
    planner, coder, reviewer = preflight_pipeline
    pipeline = agents.SubagentOrchestrator(planner, coder, reviewer_cls=reviewer, test_command="exit 0")

    result = pipeline.run_pipeline("change behavior", dry_run=True)

    assert result.status == "spec_invalid"
    assert result.preflight.success
    assert "exit 0" in result.failure_reason
    assert "passed before coding" in agents.pipeline_summary(result)
    coder.assert_not_called()


def test_failing_preflight_supplies_stderr_to_first_coder_prompt(preflight_pipeline, monkeypatch):
    from orchestrator import gemini_runner

    planner, _, reviewer = preflight_pipeline
    delegate = Mock(return_value=("updated", 12, 0.0))
    monkeypatch.setattr(gemini_runner, "run_gemini_with_usage", delegate)
    pipeline = agents.SubagentOrchestrator(
        planner, reviewer_cls=reviewer, test_command="echo unique-baseline-failure >&2; exit 1",
    )

    result = pipeline.run_pipeline("change behavior", dry_run=True, max_iterations=1)

    assert len(result.iterations) == 1
    assert "unique-baseline-failure" in result.iterations[0][0].data["preflight_output"]
    assert "unique-baseline-failure" in delegate.call_args.args[0]
    assert not result.committed


@pytest.mark.parametrize("command", [
    "",
    "nazir-nonexistent-acceptance-command",
    shlex.join([sys.executable, "-m", "pytest", "nonexistent-acceptance-test.py"]),
])
def test_unavailable_preflight_aborts_before_coder(preflight_pipeline, command):
    planner, coder, reviewer = preflight_pipeline
    pipeline = agents.SubagentOrchestrator(planner, coder, reviewer_cls=reviewer, test_command=command)

    result = pipeline.run_pipeline("change behavior")

    assert result.status == "test_unavailable"
    assert "Cannot run acceptance command" in result.failure_reason
    coder.assert_not_called()
