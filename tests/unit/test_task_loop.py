import os
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("status,replacement,expected", [
    (1, "", "task"), (0, "", "DONE"), (0, "next", "next"),
])
def test_task_completion(tmp_path, status, replacement, expected):
    service = tmp_path / "systemd"
    service.mkdir()
    wrapper = service / "run-claude.sh"
    shutil.copy2(Path(__file__).resolve().parents[2] / "systemd" / wrapper.name, wrapper)
    memory = tmp_path / "memory"
    memory.mkdir()
    task = memory / "current_task.md"
    task.write_text("task")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in {
        "claude": 'if [ -n "$NEXT" ]; then echo "$NEXT" > memory/current_task.md; fi\nexit "$STATUS"',
        "touch": "exit 0",
        "sleep": 'kill -TERM "$PPID"',  # stop the wrapper after one complete iteration
    }.items():
        stub = bin_dir / name
        stub.write_text("#!/bin/sh\n" + body + "\n")
        stub.chmod(0o755)
    env = dict(os.environ, HOME=str(tmp_path), PATH=f"{bin_dir}:/usr/bin:/bin",
               NEXT=replacement, STATUS=str(status))
    subprocess.run([wrapper], env=env, timeout=10)
    assert f"Claude exited {status}." in (tmp_path / "logs/agent.log").read_text()
    assert task.read_text().strip() == expected
