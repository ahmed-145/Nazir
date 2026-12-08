import shlex
import subprocess
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent.parent.parent))

from mcp_server.config import MAX_OUTPUT_BYTES, PROJECT_ROOT
from security.validate_path import validate_path


def safe_run_command(cmd: str, cwd: str | None = None, timeout: int = 30, dry_run: bool = False) -> str:
    """Run echo with literal arguments, or pwd/ls without arguments."""
    argv = shlex.split(cmd)
    if not argv or not (argv[0] == "echo" or argv in (["pwd"], ["ls"])):
        raise PermissionError("Allowed commands: echo TEXT, pwd, ls")
    resolved_cwd = validate_path(cwd or PROJECT_ROOT)
    if dry_run:
        return f"DRY_RUN: would execute: {cmd}"

    result = subprocess.run(
        [f"/usr/bin/{argv[0]}", *argv[1:]],
        capture_output=True, text=True, cwd=resolved_cwd, timeout=timeout,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
    )
    output = result.stdout + result.stderr
    if len(output) > MAX_OUTPUT_BYTES:
        output = output[:MAX_OUTPUT_BYTES] + f"\n[truncated — {len(output)} bytes total]"
    return output


def ping_heartbeat() -> str:
    """Touch the heartbeat file. Daemon kills agent if this goes stale >5 min."""
    import pathlib
    pathlib.Path("/tmp/nazir-heartbeat").touch()
    return "heartbeat ok"
