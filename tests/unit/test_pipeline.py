from subprocess import CompletedProcess
from unittest.mock import Mock

import pytest

from orchestrator import agents


def test_failed_coder_cannot_pass_on_unchanged_tests(monkeypatch):
    def role(name, success):
        return Mock(return_value=Mock(run=Mock(return_value=agents.AgentResult(
            name, success, "", error="" if success else "coder unavailable"
        ))))
    reviewer = role("reviewer", True)
    pipeline = agents.SubagentOrchestrator(role("planner", True), role("coder", False),
                                          role("tester", True), reviewer)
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
        agents._run_claude("plan")


@pytest.mark.parametrize("raw", ["nonsense", "{}", '{"steps":"wrong"}', '{"steps":[42]}',
                                  '{"steps":["x"],"files_to_modify":42}'])
def test_invalid_plan_fails(monkeypatch, raw):
    monkeypatch.setattr(agents, "_run_claude", lambda *a, **k: raw)
    assert not agents.PlannerAgent().run("task").success
