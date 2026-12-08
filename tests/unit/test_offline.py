import os
import shutil
import subprocess
import sys
from pathlib import Path

from orchestrator import metrics

ROOT = Path(__file__).resolve().parents[2]


def test_metrics_fixture_starts_empty(metrics_db):
    assert metrics.db_row_count() == 0
    metrics.record({}, task_name="fixture")
    assert metrics_db.exists()
    assert metrics.db_row_count() == 1


def test_offline_phase_checks(tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    files = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
    ).decode().split("\0")
    for name in filter(None, files):
        source = ROOT / name
        if source.is_file() and (not name.startswith("memory/") or name.endswith(".py")):
            target = checkout / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    shutil.copy2(ROOT / "CLAUDE.md.example", checkout / "CLAUDE.md")
    (checkout / ".nazir-test-fixture").touch()
    (checkout / "memory/gemini_sessions.json").write_text('{"fixture": "session-id"}')
    subprocess.run(["git", "init", "-q"], cwd=checkout, check=True)
    env = dict(os.environ, NAZIR_PROJECT_ROOT=str(checkout),
               PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
    result = subprocess.run([sys.executable, str(ROOT / "tests/offline_phases.py")],
                            cwd=checkout, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout[-2500:] + result.stderr
