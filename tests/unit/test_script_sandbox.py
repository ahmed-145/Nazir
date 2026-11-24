from pathlib import Path
from unittest.mock import Mock

import pytest

from mcp_server.tools import code
from security import validate_path as paths


def test_missing_sandbox_refuses_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(code.shutil, "which", lambda *a, **k: None)
    execute = Mock()
    monkeypatch.setattr(code.subprocess, "run", execute)
    with pytest.raises(RuntimeError, match="Bubblewrap"):
        code.run_python(str(tmp_path / "script.py"))
    execute.assert_not_called()


def test_host_and_project_are_protected(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(paths, "PROJECT_ROOT", root)
    monkeypatch.setattr(code, "PROJECT_ROOT", root)
    script = root / "check.py"
    script.write_text(
        "from pathlib import Path\nimport sys\n"
        "for path in sys.argv[1:]:\n"
        "    try: Path(path).write_text('unexpected')\n"
        "    except OSError: pass\n"
        "    else: raise AssertionError(path)\n"
        "Path('/tmp/scratch').touch()\nprint('isolated')\n"
    )
    if not code.shutil.which("bwrap"):
        pytest.skip("Bubblewrap unavailable")
    external = tmp_path / "outside"
    output = code.run_python(str(script), [str(external), "/project/inside"])
    assert not external.exists() and not (root / "inside").exists()
    if output.startswith("bwrap:") and "permitted" in output.lower():
        pytest.skip(f"Host disallows namespaces: {output.strip()}")
    assert output.strip() == "isolated"
