from unittest.mock import Mock

import pytest

from mcp_server import server
from mcp_server.tools import shell


def test_mcp_shell_matches_documented_allowlist(monkeypatch, tmp_path):
    assert server.__doc__.splitlines()[-1] == (
        "The run_command tool allows echo with literal arguments, or pwd and ls without arguments."
    )
    monkeypatch.setattr(shell, "validate_path", Mock(return_value=tmp_path))
    execute = Mock()
    execute.return_value.stdout = "ok"
    execute.return_value.stderr = ""
    monkeypatch.setattr(shell.subprocess, "run", execute)

    for command, argv in [
        ('echo "hello world"', ["/usr/bin/echo", "hello world"]),
        ("pwd", ["/usr/bin/pwd"]),
        ("ls", ["/usr/bin/ls"]),
    ]:
        assert server.run_command(command) == "ok"
        assert execute.call_args.args[0] == argv
        assert not execute.call_args.kwargs.get("shell")

    execute.reset_mock()
    for command in ("pwd extra", "ls -a", "git status"):
        with pytest.raises(PermissionError):
            server.run_command(command, dry_run=True)
    execute.assert_not_called()
