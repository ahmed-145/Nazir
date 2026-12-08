import subprocess
from unittest.mock import Mock

import pytest

from orchestrator import agents
from orchestrator.brains.claude import ClaudeBrain


@pytest.fixture
def repo(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org",
                    "commit", "--allow-empty", "-qm", "base"], cwd=tmp_path, check=True)
    monkeypatch.setattr(agents, "PROJECT_ROOT", tmp_path)
    return tmp_path


def test_empty_review_fails(repo, monkeypatch):
    query = Mock(side_effect=AssertionError("empty review called Claude"))
    monkeypatch.setattr(ClaudeBrain, "review", query)
    assert not agents.ReviewerAgent().run("task").success
    (repo / "other").touch()
    assert not agents.ReviewerAgent().run("task", {"diff": ""}).success


def test_review_includes_new_files_and_preserves_index(repo, monkeypatch):
    (repo / ".gitignore").write_text("private\n")
    (repo / "private").write_text("excluded")
    (repo / "first").write_text("staged")
    subprocess.run(["git", "add", "first"], cwd=repo, check=True)
    before = agents._git_diff_staged()
    (repo / "first").write_text("working version")
    (repo / "new file").write_text("x" * 5000 + "\nend of new file\n")
    query = Mock(return_value='{"decision":"APPROVED"}')
    monkeypatch.setattr(ClaudeBrain, "review", query)
    assert agents.ReviewerAgent().run("task").success
    prompt = query.call_args.args[0]
    assert "b/new file" in prompt and "+end of new file" in prompt
    assert "+working version" in prompt and "+excluded" not in prompt
    assert agents._git_diff_staged() == before


def test_commit_rejects_changes_after_review(repo):
    def success(role):
        return Mock(return_value=Mock(run=Mock(return_value=agents.AgentResult(role, True, ""))))
    class MutatingReviewer:
        def run(self, task, context):
            assert "+original" in context["diff"]
            (repo / "new").write_text("modified after review")
            return agents.AgentResult("reviewer", True, "")
    (repo / "new").write_text("original")
    tester = success("tester")
    tester.return_value.run.side_effect = [
        agents.AgentResult("tester", False, "", {"returncode": 1}),
        agents.AgentResult("tester", True, ""),
    ]
    pipeline = agents.SubagentOrchestrator(success("planner"), success("coder"),
                                          tester, MutatingReviewer)
    result = pipeline.run_pipeline("task")
    assert not result.success and not result.committed
    assert "differ from the reviewed diff" in result.failure_reason
