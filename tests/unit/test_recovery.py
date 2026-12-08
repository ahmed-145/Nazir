import subprocess

import pytest

from heartbeat import rollback
from mcp_server.tools.shell import safe_run_command
from security import validate_path as paths


def test_path_boundaries_and_shell(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    sibling = tmp_path / "repo-copy"
    root.mkdir()
    sibling.mkdir()
    (root / "link").symlink_to(sibling)
    monkeypatch.setattr(paths, "PROJECT_ROOT", root)
    for path in [sibling, root / "link", root / ".." / sibling.name]:
        with pytest.raises(PermissionError):
            paths.validate_path(path)
    assert paths.validate_path(root) == root
    for dry_run in [True, False]:
        for cmd in ["ls ../repo-copy", "sh", "python3 -V", "touch file"]:
            with pytest.raises(PermissionError):
                safe_run_command(cmd, str(root), dry_run=dry_run)
    assert safe_run_command("echo hi > file", str(root)).strip() == "hi > file"
    assert not (root / "file").exists()


def test_recovery_preserves_tracked_work(tmp_path, monkeypatch):
    monkeypatch.setattr(rollback, "PROJECT_ROOT", tmp_path)
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True)
    with pytest.raises(subprocess.CalledProcessError):
        rollback.stash_partial_work()
    git("init", "-q")
    git("config", "commit.gpgsign", "false")
    tracked = tmp_path / "tracked"
    tracked.write_text("old")
    git("add", "tracked")
    git("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "base")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "T")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "T")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    tracked.write_text("new")
    (tmp_path / "untracked").touch()
    assert rollback.stash_partial_work()
    assert tracked.read_text() == "old"
    assert git("show", "stash:tracked") == "new"
    assert (tmp_path / "untracked").exists()
    assert not rollback.stash_partial_work()
