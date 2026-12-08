import sys
from pathlib import Path

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent.parent.parent))

import shutil
import subprocess

from mcp_server.config import MAX_OUTPUT_BYTES, PROJECT_ROOT, TEST_COMMAND
from security.validate_path import validate_path


def run_python(script_path: str, args: list[str] | None = None) -> str:
    """Run system Python with a read-only project and private namespaces."""
    resolved = validate_path(script_path)
    sandbox = shutil.which("bwrap", path="/usr/bin:/bin")
    if sandbox is None:
        raise RuntimeError("run_script requires Bubblewrap (bwrap)")
    cmd = [sandbox, "--unshare-all", "--die-with-parent", "--new-session",
           "--cap-drop", "ALL", "--ro-bind", "/usr", "/usr"]
    for directory in ("/lib", "/lib64", "/bin"):
        if Path(directory).exists():
            cmd.extend(["--ro-bind", directory, directory])
    cmd.extend(["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                "--ro-bind", str(PROJECT_ROOT), "/project", "--chdir", "/project",
                "--", "/usr/bin/python3", "-E", "-B",
                str(Path("/project") / resolved.relative_to(PROJECT_ROOT)), *(args or [])])
    result = subprocess.run(
        cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin", "HOME": "/tmp"}, timeout=60,
    )
    output = result.stdout + result.stderr
    if len(output) > MAX_OUTPUT_BYTES:
        output = output[:MAX_OUTPUT_BYTES] + "\n[truncated]"
    return output or f"(exited {result.returncode} with no output)"


def run_tests(path: str = ".") -> str:
    """Run the test suite via pytest."""
    resolved = validate_path(path)
    result = subprocess.run(
        TEST_COMMAND.split() + [str(resolved), "-v", "--tb=short"],
        capture_output=True, text=True,
        cwd=str(PROJECT_ROOT), timeout=120,
    )
    output = result.stdout + result.stderr
    if len(output) > MAX_OUTPUT_BYTES:
        output = output[:MAX_OUTPUT_BYTES] + "\n[truncated]"
    return output or f"(pytest exited {result.returncode} with no output)"


def lint_file(path: str) -> str:
    """Run ruff (or pyflakes fallback) on a Python file."""
    resolved = validate_path(path)
    if not str(resolved).endswith(".py"):
        return "lint_file only supports .py files"

    if shutil.which("ruff"):
        cmd = ["ruff", "check", str(resolved)]
    elif shutil.which("pyflakes"):
        cmd = ["pyflakes", str(resolved)]
    else:
        return "No linter available (install ruff: pip install ruff)"

    result = subprocess.run(
        cmd, capture_output=True, text=True,
        cwd=str(PROJECT_ROOT), timeout=15,
    )
    output = (result.stdout + result.stderr).strip()
    return output or "No lint issues found"
