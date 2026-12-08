from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_locked_mcp_imports_project_server():
    from mcp_server.server import mcp

    assert mcp.name
    assert f"mcp=={version('mcp')}" in (ROOT / 'requirements.lock').read_text().splitlines()
    assert version('mcp') == '1.30.0'


def test_service_paths_use_documented_checkout_link():
    for unit in (ROOT / 'systemd').glob('*.service'):
        text = unit.read_text()
        assert 'WorkingDirectory=%h/.local/share/nazir' in text
        assert '/Documents/' not in text
        executable = text.split('ExecStart=')[1].split()[0]
        assert executable.endswith("/.venv/bin/python") or (ROOT / executable.removeprefix('%h/.local/share/nazir/')).exists()
